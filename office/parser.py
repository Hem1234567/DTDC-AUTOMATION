"""Intake Clerk parsing rules.

The parser is deliberately deterministic. Ambiguous single-token lines are
surfaced to the user instead of being silently guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .models import CompanyJob, RejectedToken
from .utils import (
    clean_line,
    clean_text,
    dedupe_preserve,
    is_docket_token,
    split_docket_tokens,
)


@dataclass
class Ambiguity:
    line: int
    text: str
    default_role: str
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "line": self.line,
            "text": self.text,
            "default_role": self.default_role,
            "reason": self.reason,
            "choices": ["company", "dockets"],
        }


@dataclass
class ParsePreview:
    companies: List[CompanyJob] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    ambiguities: List[Ambiguity] = field(default_factory=list)
    total_duplicates_removed: int = 0
    total_rejected: int = 0
    unnamed_present: bool = False

    @property
    def unique_docket_count(self) -> int:
        return sum(len(c.dockets) for c in self.companies)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "companies": [c.to_dict() for c in self.companies],
            "warnings": self.warnings,
            "errors": self.errors,
            "ambiguities": [a.to_dict() for a in self.ambiguities],
            "total_duplicates_removed": self.total_duplicates_removed,
            "total_rejected": self.total_rejected,
            "unique_docket_count": self.unique_docket_count,
            "company_count": len(self.companies),
            "unnamed_present": self.unnamed_present,
        }


def _looks_like_docket_line(line: str, tokens: List[str]) -> bool:
    if not tokens or not all(is_docket_token(t) for t in tokens):
        return False
    # A multi-word, all-alphabetic line is overwhelmingly a company name
    # ("Northwind Logistics"). Real docket rows contain at least one number or
    # an explicit separator. This keeps the documented token rule useful in
    # practice without silently swallowing company names as consignments.
    if len(tokens) > 1 and not re.search(r"[,;]", line) and all(t.isalpha() for t in tokens):
        return False
    return True


def _mixed_docket_line(line: str, tokens: List[str], has_company: bool) -> Tuple[bool, List[str], List[str]]:
    """Return (is_docket, valid, invalid) for a line containing bad tokens.

    A strict reading of the format makes any line with one bad token a company
    line. That would silently ingest malformed docket rows as companies. We keep
    the strict rule for prose, but treat an obviously docket-shaped line (comma
    separated, or mostly valid tokens) as a docket line and report rejected
    tokens, which is what the specification asks the user to see.
    """
    valid = [t for t in tokens if is_docket_token(t)]
    invalid = [t for t in tokens if not is_docket_token(t)]
    # If every token is valid, the strict all-docket check has already decided.
    # Do not let the mixed-line recovery turn a multi-word company name into a
    # docket row merely because all words happen to be 6–20 letters.
    if not invalid:
        return False, valid, invalid
    if not has_company or not valid:
        return False, valid, invalid
    separators = bool(re.search(r"[,;]", line))
    mostly_valid = len(valid) >= 2 and len(valid) / max(1, len(tokens)) >= 0.6
    has_identifier_digit = any(any(ch.isdigit() for ch in token) for token in valid)
    strong_identifier = any(
        len(t) >= 6 and any(ch.isdigit() for ch in t) and not all(ch.isalpha() for ch in t)
        for t in valid
    )
    # A line made only of ordinary words is prose / a company name, even when
    # one word happens to be 6+ letters. Mixed-line recovery only applies when
    # there is a real identifier-shaped token.
    if not has_identifier_digit:
        return False, valid, invalid
    if separators and len(tokens) > 1:
        return True, valid, invalid
    if mostly_valid:
        return True, valid, invalid
    if len(tokens) >= 2 and strong_identifier and len(invalid) <= len(valid):
        return True, valid, invalid
    return False, valid, invalid


def _slug(name: str, index: int) -> str:
    base = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower() or "company"
    return f"{base}-{index}"


def parse_submission(
    text: str,
    resolutions: Optional[Dict[str, str]] = None,
) -> ParsePreview:
    """Parse pasted text into company jobs using the documented rules."""
    resolutions = resolutions or {}
    preview = ParsePreview()
    raw = clean_text(text or "")
    lines = raw.split("\n")
    nonempty: List[Tuple[int, str]] = [
        (i + 1, clean_line(line)) for i, line in enumerate(lines) if clean_line(line)
    ]
    if not nonempty:
        preview.errors.append("Paste at least one company and one docket number.")
        return preview

    # First pass: determine a tentative role for each non-empty line.
    roles: List[Dict[str, Any]] = []
    first_seen = True
    has_company_guess = False
    for idx, (line_no, line) in enumerate(nonempty):
        tokens = split_docket_tokens(line)
        forced = resolutions.get(str(line_no)) or resolutions.get(line_no)  # type: ignore[arg-type]
        all_dockets = _looks_like_docket_line(line, tokens)
        mixed, valid_tokens, invalid_tokens = _mixed_docket_line(
            line, tokens, has_company=has_company_guess
        )
        role = "docket" if (all_dockets or mixed) else "company"

        if forced == "company":
            role = "company"
        elif forced == "dockets":
            role = "docket"

        # A single docket-looking first line can be either a company name or a
        # bare docket. Show a confirmation instead of guessing. The heuristic
        # default is company, matching the "company first" format.
        ambiguity: Optional[Ambiguity] = None
        if forced is None and first_seen and all_dockets and len(tokens) == 1:
            ambiguity = Ambiguity(
                line=line_no,
                text=line,
                default_role="company",
                reason=(
                    "The first line is a single token that is also a valid docket. "
                    "Is it a company name or a docket without a company?"
                ),
            )
            role = "company"
            preview.ambiguities.append(ambiguity)
        elif forced is None and role == "company" and len(tokens) == 1 and is_docket_token(tokens[0]):
            ambiguity = Ambiguity(
                line=line_no,
                text=line,
                default_role="company",
                reason="This company name looks exactly like a docket number.",
            )
            preview.ambiguities.append(ambiguity)

        if role == "company" and not has_company_guess:
            has_company_guess = True
        roles.append(
            {
                "line_no": line_no,
                "line": line,
                "tokens": tokens,
                "valid": valid_tokens if mixed else [t for t in tokens if is_docket_token(t)],
                "invalid": invalid_tokens if mixed else [],
                "role": role,
                "is_mixed": mixed,
                "ambiguity": ambiguity,
            }
        )
        first_seen = False

    # Second pass: build companies, attaching dockets to the most recent company.
    current: Optional[CompanyJob] = None
    by_name: Dict[str, CompanyJob] = {}
    unnamed: Optional[CompanyJob] = None
    company_counter = 0

    def ensure_unnamed() -> CompanyJob:
        nonlocal unnamed, company_counter
        if unnamed is not None:
            return unnamed
        company_counter += 1
        unnamed = CompanyJob(
            id="unnamed",
            name="UNNAMED",
            original_name="UNNAMED",
            dockets=[],
            warnings=["These dockets appeared before any company name. Rename UNNAMED in the preview."],
        )
        preview.unnamed_present = True
        preview.warnings.append("Dockets before the first company were placed under UNNAMED.")
        preview.companies.append(unnamed)
        by_name["unnamed"] = unnamed
        return unnamed

    def ensure_company(line_no: int, name: str, ambiguous: bool = False) -> CompanyJob:
        nonlocal current, company_counter
        display = clean_line(name) or "UNNAMED"
        key = display.casefold()
        if key in by_name:
            existing = by_name[key]
            note = (
                f"Merged duplicate company '{display}' into '{existing.name}' "
                "(case-insensitive match). Its dockets were combined."
            )
            if note not in preview.warnings:
                preview.warnings.append(note)
            current = existing
            return existing
        company_counter += 1
        job = CompanyJob(
            id=_slug(display, company_counter),
            name=display,
            original_name=display,
            dockets=[],
            ambiguous=ambiguous,
            source_lines=[line_no],
            order_index=company_counter,
        )
        preview.companies.append(job)
        by_name[key] = job
        current = job
        return job

    rejected_by_company: Dict[str, List[RejectedToken]] = {}
    duplicate_counts: Dict[str, int] = {}
    docket_keys: Dict[str, set] = {}

    for item in roles:
        line_no = item["line_no"]
        line = item["line"]
        tokens = item["tokens"]
        if item["role"] == "company":
            if not tokens:
                continue
            if current is None and by_name:
                pass
            ensure_company(line_no, line, ambiguous=bool(item.get("ambiguity")))
            continue

        # Docket row. Ensure there is an owner.
        if current is None:
            owner = ensure_unnamed()
        else:
            owner = current
        if current is None:
            current = owner
        valid = item["valid"]
        invalid = item["invalid"]
        if not item["is_mixed"]:
            invalid = [t for t in tokens if not is_docket_token(t)]

        # A line of standalone valid tokens is the normal case. Mixed lines get
        # their invalid tokens reported rather than invented as dockets.
        seen = docket_keys.setdefault(owner.id, set())
        for token in valid:
            key = token.casefold()
            if key not in seen:
                seen.add(key)
                owner.dockets.append(token)
            else:
                duplicate_counts[owner.id] = duplicate_counts.get(owner.id, 0) + 1
        for token in invalid:
            if not token:
                continue
            reason = (
                "Too short" if len(token) < 6
                else "Too long" if len(token) > 20
                else "Use only letters and numbers (6 to 20 characters)"
            )
            rejected = RejectedToken(
                token=token,
                reason=reason,
                company=owner.name,
                line=line_no,
            )
            owner.rejected_tokens.append(rejected)
            rejected_by_company.setdefault(owner.id, []).append(rejected)

    # Count duplicates that were silently collapsed within a single docket list.
    for job in preview.companies:
        job.duplicates_removed = duplicate_counts.get(job.id, 0)
        if job.rejected_tokens:
            preview.total_rejected += len(job.rejected_tokens)
            preview.warnings.append(
                f"{job.name}: {len(job.rejected_tokens)} token(s) were rejected and will not be sent."
            )
    preview.total_duplicates_removed = sum(c.duplicates_removed for c in preview.companies)

    if preview.total_duplicates_removed:
        preview.warnings.append(
            f"Removed {preview.total_duplicates_removed} duplicate docket number(s)."
        )

    # Drop zero-docket companies, but tell the user.
    empty = [c for c in preview.companies if not c.dockets]
    for job in empty:
        preview.warnings.append(f"Skipped '{job.name}': it has no valid dockets.")
    preview.companies = [c for c in preview.companies if c.dockets]
    if not preview.companies:
        preview.errors.append(
            "No company with valid dockets was found. Check the format: a company name "
            "on its own line, then comma-separated docket numbers."
        )

    if preview.ambiguities and preview.companies:
        preview.warnings.append(
            "Some lines can be read two ways. Confirm them in the preview before starting."
        )
    if preview.unnamed_present:
        for job in preview.companies:
            if job.id == "unnamed":
                job.status = "queued"
    return preview


def rename_jobs(jobs: List[CompanyJob], names: Dict[str, str]) -> None:
    """Apply preview renames without losing IDs or dockets."""
    for job in jobs:
        new_name = clean_line(names.get(job.id, names.get(job.original_name, "")))
        if new_name:
            job.name = new_name
