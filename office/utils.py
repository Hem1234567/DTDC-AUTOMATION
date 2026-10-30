"""Small, well-tested helpers used across the office."""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import tempfile
import time
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, List, Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RUNS_ROOT = PROJECT_ROOT / "runs"
TMP_ROOT = PROJECT_ROOT / "tmp"
TEMPLATES_ROOT = PROJECT_ROOT / "templates"

ILLEGAL_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
WHITESPACE_RE = re.compile(r"\s+")
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
TOKEN_RE = re.compile(r"^[A-Za-z0-9]{6,20}$")
TOKEN_SPLIT_RE = re.compile(r"[,;\s]+")
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def local_stamp() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d_%H%M%S")


def new_run_id() -> str:
    run_id = local_stamp()
    base = RUNS_ROOT / run_id
    counter = 2
    while base.exists():
        run_id = f"{local_stamp()}_{counter}"
        base = RUNS_ROOT / run_id
        counter += 1
    return run_id


def ensure_dir(path: str | os.PathLike[str]) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def clean_text(value: str) -> str:
    """Normalize unicode debris without destroying the user's language."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def clean_line(value: str) -> str:
    return WHITESPACE_RE.sub(" ", clean_text(value)).strip()


def clean_token(value: str) -> str:
    """Strip presentation characters that commonly arrive from chat/email."""
    token = clean_line(value)
    presentation = (
        " \t\r\n'\"`"
        "\u2018\u2019\u201c\u201d"   # curly single/double quotes
        "\u00ab\u00bb\u2039\u203a"   # guillemets
        "\u300c\u300d\u300e\u300f"   # CJK corner brackets
        "[](){}<>,;.:"
    )
    token = token.strip(presentation)
    token = token.rstrip(".")
    return token


def split_docket_tokens(line: str) -> List[str]:
    raw = [t for t in TOKEN_SPLIT_RE.split(clean_line(line)) if t]
    return [clean_token(t) for t in raw]


def is_docket_token(token: str) -> bool:
    """A consignment token contains at least one digit.

    Plain alphabetic lines are company names ("Axiogen", "Nuventyra"), never
    dockets. Docket numbers in the live portal are a letter plus digits, and
    the mock/legacy format uses all digits; both pass this rule.
    """
    if not TOKEN_RE.fullmatch(token):
        return False
    return any(char.isdigit() for char in token)


def sanitize_filename(name: str, suffix: str = "_tracked.xlsx") -> str:
    """Keep the user's capitalization but make a safe, bounded filename."""
    cleaned = clean_line(name)
    cleaned = ILLEGAL_FILENAME_RE.sub("-", cleaned)
    cleaned = cleaned.replace("\u0000", "-")
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" .-")
    if not cleaned:
        cleaned = "company"
    max_base = max(1, 120 - len(suffix))
    if len(cleaned) > max_base:
        cleaned = cleaned[:max_base].rstrip(" .-") or "company"
    if cleaned.upper() in WINDOWS_RESERVED:
        cleaned = f"{cleaned}_company"
    return f"{cleaned}{suffix}"


def unique_filename(path: Path) -> Path:
    """Return a non-colliding sibling. The caller decides about dated folders."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(2, 10_000):
        candidate = path.with_name(f"{stem} ({i}){suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not find a free filename near {path}")


def normalize_header(value: Any) -> str:
    text = clean_text(str(value or "")).lower().strip()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return WHITESPACE_RE.sub(" ", text).strip()


def header_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", clean_text(str(value or "")).lower())


def excel_value_to_text(value: Any, date_format: str = "") -> str:
    """Read a cell as text without turning identifiers into floats."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.strftime(date_format or "%d-%m-%Y")
    if isinstance(value, date):
        return value.strftime(date_format or "%d-%m-%Y")
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    if isinstance(value, int):
        return str(value)
    text = clean_text(str(value))
    return text.strip()


def parse_date_text(value: str) -> Optional[date]:
    """Parse common DTDC date displays; unparseable text stays unknown."""
    text = clean_line(value)
    if not text:
        return None
    text = re.sub(r"\s+", " ", text)
    formats = [
        "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y",
        "%Y-%m-%d", "%Y/%m/%d",
        "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y",
        "%d-%b-%y", "%d %b %y",
        "%b %d, %Y", "%B %d, %Y", "%d %b, %Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    # ISO date-time from a spreadsheet or API.
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def human_eta(seconds: Optional[float]) -> str:
    if seconds is None:
        return "calculating"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "less than a minute left"
    minutes = max(1, round(seconds / 60))
    if minutes == 1:
        return "about 1 min left"
    return f"about {minutes} min left"


def atomic_write_json(path: str | os.PathLike[str], data: Any) -> None:
    p = Path(path)
    ensure_dir(p.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, p)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def read_json(path: str | os.PathLike[str], default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def jsonl_append(path: str | os.PathLike[str], data: Any) -> None:
    p = Path(path)
    ensure_dir(p.parent)
    with open(p, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        handle.write("\n")
        handle.flush()


def jsonl_read(path: str | os.PathLike[str]) -> List[Any]:
    rows: List[Any] = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return rows


async def human_pause(min_ms: int = 250, max_ms: int = 600) -> None:
    await asyncio.sleep(random.randint(min_ms, max_ms) / 1000.0)


async def retry_async(
    operation: Callable[[], Awaitable[Any]],
    retries: int = 2,
    backoff: Sequence[float] = (2, 5),
    on_retry: Optional[Callable[[int, BaseException], Awaitable[None]]] = None,
) -> Any:
    last_error: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            return await operation()
        except asyncio.CancelledError:
            raise
        except BaseException as exc:  # keep each failure's type and message
            last_error = exc
            if attempt >= retries:
                break
            if on_retry:
                await on_retry(attempt + 1, exc)
            delay = backoff[min(attempt, len(backoff) - 1)] if backoff else 1
            await asyncio.sleep(float(delay))
    assert last_error is not None
    raise last_error


def dedupe_preserve(items: Iterable[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def tail_text(text: str, limit: int = 500) -> str:
    text = clean_text(text or "")
    return text if len(text) <= limit else "…" + text[-limit:]


def elapsed_between(start: Optional[str], end: Optional[str] = None) -> float:
    if not start:
        return 0.0
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end) if end else datetime.now(timezone.utc)
        return max(0.0, (b - a).total_seconds())
    except (ValueError, TypeError):
        return 0.0


def safe_join(base: Path, name: str) -> Path:
    """Resolve a user-facing filename inside base, rejecting traversal."""
    candidate = (base / Path(name).name).resolve()
    base_resolved = base.resolve()
    if base_resolved != candidate and base_resolved not in candidate.parents:
        raise ValueError("Path escapes the run folder")
    return candidate


def timestamp_for_screenshot(step: int, company: str, tag: str = "") -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", company or "run")[:60]
    extra = re.sub(r"[^A-Za-z0-9._-]+", "-", tag)[:40]
    parts = [f"step{step:02d}", safe]
    if extra:
        parts.append(extra)
    parts.append(time.strftime("%H%M%S"))
    return "_".join(parts) + ".png"
