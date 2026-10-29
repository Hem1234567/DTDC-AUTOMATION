"""Formatter: normalize a raw DTDC download into the exact 11-column workbook."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..models import BLANK_COLUMNS, REQUIRED_COLUMNS, CompanyJob, FormatterResult
from ..utils import (
    clean_text,
    ensure_dir,
    excel_value_to_text,
    normalize_header,
    parse_date_text,
    sanitize_filename,
)

COMPUTED_COLUMNS = {"S.No", "NEW WEIGHT", "AMOUNT"}
SOURCE_COLUMNS = [c for c in REQUIRED_COLUMNS if c not in COMPUTED_COLUMNS]
NOT_FOUND_MARKER = "NOT FOUND IN DTDC OUTPUT"


class FormatterError(Exception):
    pass


class RawFormatError(FormatterError):
    pass


@dataclass
class MappingRequestData:
    raw_headers: List[str]
    proposed: Dict[str, str]
    missing: List[str]
    ambiguous: List[Dict[str, Any]]
    header_row: int
    source_sheet: str
    preview_rows: List[List[str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_headers": self.raw_headers,
            "proposed": self.proposed,
            "missing": self.missing,
            "ambiguous": self.ambiguous,
            "header_row": self.header_row,
            "source_sheet": self.source_sheet,
            "preview_rows": self.preview_rows,
            "required": SOURCE_COLUMNS,
            "output_columns": REQUIRED_COLUMNS,
        }


class MappingRequired(FormatterError):
    def __init__(self, data: MappingRequestData):
        super().__init__("Column mapping confirmation is required.")
        self.data = data


def _file_rows(path: Path) -> Tuple[List[str], List[List[str]], int, str]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xltx", ".xltm"):
        wb = load_workbook(path, data_only=True, read_only=False)
        best: Optional[Tuple[str, List[str], List[List[str]], int]] = None
        for ws in wb.worksheets:
            rows: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                rows.append([excel_value_to_text(v) for v in row])
            if not rows:
                continue
            header_index, headers = _best_header(rows)
            score = _header_score(headers)
            if best is None or score > _header_score(best[1]):
                best = (ws.title, headers, rows, header_index)
        wb.close()
        if best is None:
            raise RawFormatError("The downloaded workbook has no readable rows.")
        sheet, headers, rows, header_index = best
        if header_index < 0 or not headers:
            raise RawFormatError("Could not find the header row in the downloaded workbook.")
        return headers, rows, header_index, sheet

    if suffix in (".csv", ".txt", ".tsv"):
        raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
        sample = raw_text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        except csv.Error:
            dialect = csv.excel
        rows = [[excel_value_to_text(v) for v in row] for row in csv.reader(raw_text.splitlines(), dialect)]
        header_index, headers = _best_header(rows)
        if header_index < 0:
            raise RawFormatError("Could not find the header row in the downloaded file.")
        return headers, rows, header_index, "CSV"

    raise RawFormatError(
        f"Unsupported raw download format '{path.suffix}'. Expected .xlsx, .xlsm, .csv or .txt."
    )


def _normalize_aliases(config: Dict[str, Any]) -> Dict[str, str]:
    alias_to_target: Dict[str, str] = {}
    for target in SOURCE_COLUMNS:
        alias_to_target[normalize_header(target)] = target
    configured = config.get("column_aliases") or {}
    for target, aliases in configured.items():
        if target not in SOURCE_COLUMNS:
            continue
        alias_to_target[normalize_header(target)] = target
        for alias in aliases or []:
            key = normalize_header(alias)
            if key:
                # Keep the first target for a colliding generic alias.
                alias_to_target.setdefault(key, target)
    return alias_to_target


def _match_targets(header: str, alias_to_target: Dict[str, str]) -> List[str]:
    key = normalize_header(header)
    if not key:
        return []
    exact = alias_to_target.get(key)
    if exact:
        return [exact]
    return sorted({target for alias, target in alias_to_target.items() if alias and (alias in key or key in alias)})


def _best_header(rows: List[List[str]]) -> Tuple[int, List[str]]:
    best_index, best_headers, best_score = -1, [], 0
    for index, row in enumerate(rows[:30]):
        headers = [clean_text(str(v or "")).strip() for v in row]
        score = _header_score(headers)
        if score > best_score:
            best_index, best_headers, best_score = index, headers, score
    return best_index, best_headers


def _header_score(headers: Sequence[str]) -> int:
    # This is intentionally independent of user config so a title block never
    # wins over a real header row.
    generic = {
        "cnno", "cnno", "consignmentno", "consignmentnumber", "docketno",
        "docketnumber", "lastmilestone", "currentstatus", "status",
        "destinationcity", "destinationpincode", "pincode", "bookingdate",
        "weight", "chargedweight", "actualweight", "noofpieces", "pieces",
        "edd", "edddate", "expecteddeliverydate",
    }
    count = sum(1 for h in headers if normalize_header(h).replace(" ", "") in generic)
    return count


def _build_mapping(
    raw_headers: Sequence[str],
    config: Dict[str, Any],
    require_confirmation: bool,
    preview_rows: Optional[List[List[str]]] = None,
    header_row: int = 1,
    source_sheet: str = "",
) -> Dict[str, str]:
    alias_to_target = _normalize_aliases(config)
    confirmed_map: Dict[str, str] = dict(config.get("source_mapping") or {})
    proposed: Dict[str, str] = {}
    ambiguous: List[Dict[str, Any]] = []
    used_by_target: Dict[str, List[str]] = {}

    for header in raw_headers:
        header = clean_text(header).strip()
        if not header:
            continue
        if header in confirmed_map and confirmed_map[header] in REQUIRED_COLUMNS:
            target = confirmed_map[header]
            proposed[header] = target
            used_by_target.setdefault(target, []).append(header)
            continue
        candidates = _match_targets(header, alias_to_target)
        if len(candidates) == 1:
            proposed[header] = candidates[0]
            used_by_target.setdefault(candidates[0], []).append(header)
        elif len(candidates) > 1:
            ambiguous.append(
                {
                    "raw_header": header,
                    "candidates": candidates,
                    "reason": "This header could mean more than one output column.",
                }
            )
        else:
            proposed[header] = ""

    for target, headers in used_by_target.items():
        if len(headers) > 1:
            ambiguous.append(
                {
                    "raw_header": ", ".join(headers),
                    "candidates": headers,
                    "target": target,
                    "reason": (
                        f"These source columns all look like '{target}'. "
                        "Choose which one should fill the output column."
                    ),
                }
            )

    mapped_targets = set(proposed.values())
    missing = [c for c in SOURCE_COLUMNS if c not in mapped_targets]
    needs_confirmation = require_confirmation and not bool(config.get("mapping_confirmed"))
    if missing or ambiguous or needs_confirmation:
        # A confirmed mapping still needs a prompt if a new required column is
        # absent, because producing a wrong workbook silently is not acceptable.
        data = MappingRequestData(
            raw_headers=list(raw_headers),
            proposed=proposed,
            missing=missing,
            ambiguous=ambiguous,
            header_row=header_row,
            source_sheet=source_sheet,
            preview_rows=preview_rows or [],
        )
        raise MappingRequired(data)

    # Ensure exactly one raw header feeds each required target.
    for target in SOURCE_COLUMNS:
        candidates = [h for h, t in proposed.items() if t == target]
        if len(candidates) != 1:
            raise MappingRequired(
                MappingRequestData(
                    raw_headers=list(raw_headers),
                    proposed=proposed,
                    missing=[target],
                    ambiguous=[
                        {
                            "raw_header": h,
                            "target": target,
                            "candidates": candidates,
                            "reason": f"Choose exactly one source for '{target}'.",
                        }
                        for h in candidates
                    ],
                    header_row=header_row,
                    source_sheet=source_sheet,
                    preview_rows=preview_rows or [],
                )
            )
    return {h: t for h, t in proposed.items() if t}


def _resolve_mapping(
    raw_headers: Sequence[str],
    config: Dict[str, Any],
    mapping_override: Optional[Dict[str, str]],
) -> Dict[str, str]:
    if mapping_override is not None:
        clean: Dict[str, str] = {}
        for header, target in mapping_override.items():
            if target in REQUIRED_COLUMNS:
                clean[header] = target
        return clean
    return _build_mapping(raw_headers, config, require_confirmation=False)


def _numeric_or_text(value: str) -> Any:
    text = clean_text(value).strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"[-+]?\d+", text):
            return int(text)
        if re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+)", text):
            return float(text)
    except ValueError:
        pass
    return text


def _order_rows(rows: List[Dict[str, Any]], job: CompanyJob, order_like_input: bool) -> List[Dict[str, Any]]:
    if not order_like_input:
        return rows
    order = {str(d).casefold(): i for i, d in enumerate(job.dockets)}
    return sorted(rows, key=lambda row: order.get(str(row.get("CnNo", "")).casefold(), len(order) + 1))


def _resolve_output_path(output_dir: Path, filename: str) -> Path:
    ensure_dir(output_dir)
    direct = output_dir / filename
    if not direct.exists():
        return direct
    dated = output_dir / datetime.now().strftime("%Y-%m-%d_%H%M")
    ensure_dir(dated)
    candidate = dated / filename
    if not candidate.exists():
        return candidate
    for i in range(2, 1000):
        sub = output_dir / f"{datetime.now().strftime('%Y-%m-%d_%H%M')}_{i}"
        ensure_dir(sub)
        candidate = sub / filename
        if not candidate.exists():
            return candidate
    raise FormatterError("Could not create a collision-free dated output folder.")


def _style_workbook(ws, columns: Sequence[str], row_count: int, widths: Dict[str, int]) -> None:
    header_fill = PatternFill("solid", fgColor="EDE9DE")
    blank_fill = PatternFill("solid", fgColor="FFF8E7")
    thin = Side(style="thin", color="D9D4C7")
    for col_idx, name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = Font(bold=True, color="1F1E1D")
        cell.fill = header_fill
        cell.border = Border(bottom=thin)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        width = widths.get(name, 16)
        ws.column_dimensions[get_column_letter(col_idx)].width = max(10, min(40, width))
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(1, row_count + 1)}"
    if row_count:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{row_count + 1}"
    for name in BLANK_COLUMNS:
        if name not in columns:
            continue
        col_idx = columns.index(name) + 1
        for row in range(2, row_count + 2):
            ws.cell(row=row, column=col_idx).fill = blank_fill
    for name in ("CnNo", "Destination Pincode"):
        if name not in columns:
            continue
        col_idx = columns.index(name) + 1
        for row in range(2, row_count + 2):
            ws.cell(row=row, column=col_idx).number_format = "@"
    ws.sheet_view.showGridLines = True


class Formatter:
    def __init__(self, config: Dict[str, Any]):
        self.config = config

    def prepare_mapping(
        self,
        raw_path: str | Path,
        require_confirmation: bool = True,
    ) -> MappingRequestData:
        """Inspect the raw file and return the mapping modal data.

        Raises MappingRequired when confirmation is needed. A fully mapped,
        already-confirmed file returns a MappingRequestData with no missing or
        ambiguous entries (the manager can use it directly).
        """
        path = Path(raw_path)
        headers, rows, header_index, sheet = _file_rows(path)
        preview = rows[header_index + 1 : header_index + 6]
        try:
            proposed = _build_mapping(
                headers,
                self.config,
                require_confirmation=require_confirmation,
                preview_rows=preview,
                header_row=header_index + 1,
                source_sheet=sheet,
            )
            data = MappingRequestData(headers, proposed, [], [], header_index + 1, sheet, preview)
            return data
        except MappingRequired as exc:
            raise exc

    def format(
        self,
        raw_path: str | Path,
        job: CompanyJob,
        output_dir: str | Path,
        mapping_override: Optional[Dict[str, str]] = None,
        require_confirmation: bool = True,
    ) -> FormatterResult:
        path = Path(raw_path)
        if not path.exists() or path.stat().st_size == 0:
            raise FormatterError(f"Raw download is missing or empty: {path}")
        headers, rows, header_index, sheet = _file_rows(path)
        preview = rows[header_index + 1 : header_index + 6]
        mapping = _build_mapping(
            headers,
            self.config,
            require_confirmation=require_confirmation,
            preview_rows=preview,
            header_row=header_index + 1,
            source_sheet=sheet,
        ) if mapping_override is None else _resolve_mapping(headers, self.config, mapping_override)

        # Reject a mapping that doesn't actually supply all required columns.
        mapped_targets = set(mapping.values())
        missing_targets = [c for c in SOURCE_COLUMNS if c not in mapped_targets]
        if missing_targets:
            raise MappingRequired(
                MappingRequestData(
                    headers,
                    mapping,
                    missing_targets,
                    [],
                    header_index + 1,
                    sheet,
                    preview,
                )
            )

        # Normalize the raw rows into output dictionaries.
        source_rows: List[Dict[str, Any]] = []
        duplicates_in_raw: List[str] = []
        seen = set()
        for values in rows[header_index + 1 :]:
            if not any(clean_text(v).strip() for v in values):
                continue
            record: Dict[str, Any] = {}
            for src_idx, header in enumerate(headers):
                target = mapping.get(header)
                if not target:
                    continue
                value = values[src_idx] if src_idx < len(values) else ""
                record[target] = clean_text(value).strip()
            cn = str(record.get("CnNo", "")).strip()
            if not cn:
                continue
            key = cn.casefold()
            if key in seen:
                duplicates_in_raw.append(cn)
                continue
            seen.add(key)
            source_rows.append(record)

        source_rows = _order_rows(source_rows, job, bool(self.config.get("order_like_input")))
        input_keys = {str(d).casefold(): str(d) for d in job.dockets}
        found_keys = {str(r.get("CnNo", "")).casefold() for r in source_rows}
        missing = [str(d) for d in job.dockets if str(d).casefold() not in found_keys]

        missing_policy = str(self.config.get("missing_row_policy", "append_row"))
        missing_rows: List[Dict[str, Any]] = []
        if missing_policy == "append_row":
            for docket in missing:
                missing_rows.append(
                    {
                        "CnNo": docket,
                        "Last Milestone": NOT_FOUND_MARKER,
                        "_not_found": True,
                    }
                )

        all_rows = source_rows + missing_rows
        columns = list(REQUIRED_COLUMNS)
        widths = {c: max(12, len(c) + 4) for c in columns}
        width_caps = {
            "CnNo": 20,
            "Last Milestone": 30,
            "Destination City": 24,
            "Destination Pincode": 18,
            "Booking Date": 16,
            "Weight": 12,
            "No. of Pieces": 14,
            "EDD Date": 16,
        }
        for name in columns:
            widths[name] = min(width_caps.get(name, 20), widths.get(name, 14))

        wb = Workbook()
        ws = wb.active
        ws.title = "Tracking"
        for col_idx, name in enumerate(columns, start=1):
            ws.cell(row=1, column=col_idx, value=name)
        ws.freeze_panes = "A2"

        for row_idx, record in enumerate(all_rows, start=2):
            values: Dict[str, Any] = {
                "S.No": row_idx - 1,
                "CnNo": str(record.get("CnNo", "")),
                "Last Milestone": record.get("Last Milestone", ""),
                "Destination City": record.get("Destination City", ""),
                "Destination Pincode": str(record.get("Destination Pincode", "")),
                "Booking Date": record.get("Booking Date", ""),
                "Weight": record.get("Weight", ""),
                "NEW WEIGHT": None,
                "AMOUNT": None,
                "No. of Pieces": record.get("No. of Pieces", ""),
                "EDD Date": record.get("EDD Date", ""),
            }
            for col_idx, name in enumerate(columns, start=1):
                value = values.get(name)
                if name == "Weight":
                    value = _numeric_or_text(str(value if value is not None else ""))
                elif name == "No. of Pieces":
                    value = _numeric_or_text(str(value if value is not None else ""))
                elif name in ("CnNo", "Destination Pincode"):
                    value = clean_text(str(value if value is not None else "")).strip()
                elif value is not None:
                    value = clean_text(str(value)).strip()
                cell = ws.cell(row=row_idx, column=col_idx, value=value)
                if name in ("CnNo", "Destination Pincode"):
                    cell.number_format = "@"
                if name in BLANK_COLUMNS:
                    cell.value = None
            # A little extra width for long milestone text.
            milestone = clean_text(str(record.get("Last Milestone", "")))
            widths["Last Milestone"] = max(widths["Last Milestone"], min(30, len(milestone) + 2))
            city = clean_text(str(record.get("Destination City", "")))
            widths["Destination City"] = max(widths["Destination City"], min(24, len(city) + 2))

        _style_workbook(ws, columns, len(all_rows), widths)

        filename = sanitize_filename(job.name, suffix="_tracked.xlsx")
        out_path = _resolve_output_path(Path(output_dir), filename)
        wb.save(out_path)
        wb.close()

        milestones: Dict[str, int] = {}
        cities: Dict[str, int] = {}
        edd_dates: List[str] = []
        for record in source_rows:
            milestone = clean_text(str(record.get("Last Milestone", ""))).strip() or "Other"
            milestones[milestone] = milestones.get(milestone, 0) + 1
            city = clean_text(str(record.get("Destination City", ""))).strip() or "Unknown"
            cities[city] = cities.get(city, 0) + 1
            edd = clean_text(str(record.get("EDD Date", ""))).strip()
            if edd:
                edd_dates.append(edd)
        if missing_rows:
            milestones[NOT_FOUND_MARKER] = len(missing_rows)

        warnings: List[str] = []
        if duplicates_in_raw:
            warnings.append(
                f"Removed {len(duplicates_in_raw)} duplicate row(s) from the DTDC download."
            )
        if missing:
            if missing_policy == "append_row":
                warnings.append(
                    f"{len(missing)} input docket(s) were not found in the DTDC output and were appended as '{NOT_FOUND_MARKER}'."
                )
            else:
                warnings.append(f"{len(missing)} input docket(s) were missing from the DTDC output.")

        job.output_path = str(out_path)
        job.output_name = out_path.name
        job.row_count = len(all_rows)
        job.found_count = len(source_rows)
        job.missing_dockets = missing
        job.milestones = milestones
        job.cities = cities
        job.edd_dates = edd_dates

        return FormatterResult(
            output_path=str(out_path),
            output_name=out_path.name,
            row_count=len(all_rows),
            found_count=len(source_rows),
            missing_dockets=missing,
            milestones=milestones,
            cities=cities,
            edd_dates=edd_dates,
            warnings=warnings,
            mapping=mapping,
            source_headers=list(headers),
        )


class FormatterAgent:
    """Agent wrapper around the deterministic Formatter."""

    id = "formatter"

    def __init__(self, manager):
        self.manager = manager
        from ..models import AGENT_BY_ID

        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self):
        return getattr(self.manager, "session", None)

    async def process(
        self,
        job: CompanyJob,
        output_dir: str | Path,
        mapping_override: Optional[Dict[str, str]] = None,
        require_confirmation: bool = True,
    ) -> FormatterResult:
        if not job.raw_path:
            raise FormatterError(f"No raw download is available for {job.name}.")
        await self.manager.set_step(
            11,
            "Format the workbook",
            agent=self.id,
            company=job.name,
            plain_english=f"Cleaning {job.name} into the exact 11-column workbook.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task=f"Snapping {job.name} into 11 columns",
            detail="Deleting extra columns, regenerating S.No, and blanking NEW WEIGHT and AMOUNT.",
            step=11,
            plain_english="The Formatter is keeping the eight data fields and adding the three required columns.",
        )
        formatter = Formatter(self.manager.config)
        try:
            result = formatter.format(
                job.raw_path,
                job,
                output_dir,
                mapping_override=mapping_override,
                require_confirmation=require_confirmation,
            )
        except MappingRequired:
            raise
        except Exception as exc:
            if self.session:
                await self.session.screenshot("step11_format_failed", step=11, company=job.name, tag="error")
            raise
        job.output_path = result.output_path
        job.output_name = result.output_name
        job.row_count = result.row_count
        job.found_count = result.found_count
        job.missing_dockets = result.missing_dockets
        job.milestones = result.milestones
        job.cities = result.cities
        job.edd_dates = result.edd_dates
        for warning in result.warnings:
            await self.manager.emit(
                type="warning",
                agent=self.id,
                company=job.name,
                task="Formatting note",
                detail=warning,
                step=11,
                plain_english=warning,
            )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            company=job.name,
            task=f"{job.name}_tracked.xlsx is ready",
            detail=f"{result.row_count} rows · {result.found_count} found · {len(result.missing_dockets)} missing",
            payload={
                "output_path": result.output_path,
                "output_name": result.output_name,
                "row_count": result.row_count,
                "found_count": result.found_count,
                "missing": result.missing_dockets,
            },
            step=11,
            plain_english=f"The clean workbook for {job.name} is assembled and ready for quality control.",
        )
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="inspector",
            company=job.name,
            state="walking",
            task=f"Carrying {job.name}_tracked.xlsx to QA",
            payload={"output_name": result.output_name},
            step=11,
            plain_english="The finished workbook is on its way to the QA Desk.",
        )
        return result
