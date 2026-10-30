"""Workbook creation for DTDC Bulk Tracking uploads."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .models import CompanyJob
from .parser import parse_submission
from .utils import clean_line, ensure_dir, is_docket_token, sanitize_filename, split_docket_tokens

DEFAULT_HEADER = "consg_number"
DOCKET_HEADER_ALIASES = (
    "consignment no",
    "consignment number",
    "docket no",
    "docket number",
    "consg_number",
    "consg number",
    "awb no",
    "cn no",
    "cnno",
)


def read_company_sheets(data: bytes) -> Dict[str, Any]:
    """Read a multi-sheet workbook where each sheet is one company.

    Sheet names become company names. The densest docket column is used (the
    Bulk Tracking source is a one-column sheet); empty/broken sheets are
    skipped with a warning instead of aborting the whole import.
    """
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError) as exc:
        raise ValueError(
            "That Excel file could not be read. Use a valid .xlsx or .xlsm workbook "
            "with one sheet per company."
        ) from exc
    except Exception as exc:
        raise ValueError(f"That Excel file could not be read: {exc}") from exc

    warnings: List[str] = []
    parsed_sheets: List[Dict[str, Any]] = []
    text_lines: List[str] = []
    resolutions: Dict[str, str] = {}
    line_no = 1
    try:
        for worksheet in workbook.worksheets:
            name = clean_line(worksheet.title) or f"Sheet{len(parsed_sheets) + 1}"
            dockets: List[str] = []
            columns: Dict[int, List[str]] = {}
            try:
                for row in worksheet.iter_rows(values_only=True):
                    for column_index, value in enumerate(row, start=1):
                        if value is None:
                            continue
                        if isinstance(value, float) and value.is_integer():
                            value = int(value)
                        if not isinstance(value, (str, int)):
                            continue
                        raw = str(value).strip()
                        if not raw:
                            continue
                        for token in split_docket_tokens(raw):
                            if is_docket_token(token):
                                columns.setdefault(column_index, []).append(token)
                if columns:
                    best_column = max(columns, key=lambda key: (len(columns[key]), -key))
                    seen: set[str] = set()
                    for token in columns[best_column]:
                        key = token.casefold()
                        if key in seen:
                            continue
                        seen.add(key)
                        dockets.append(token)
            except Exception as exc:
                warnings.append(f"Skipped sheet '{name}': it could not be read ({exc}).")
                parsed_sheets.append({"name": name, "dockets": [], "skipped": True})
                continue
            if not dockets:
                warnings.append(f"Skipped sheet '{name}': no docket numbers were found.")
                parsed_sheets.append({"name": name, "dockets": [], "skipped": True})
                continue
            parsed_sheets.append({"name": name, "dockets": dockets, "skipped": False})
            text_lines.append(name)
            resolutions[str(line_no)] = "company"
            line_no += 1
            # Keep upload text readable and deterministic. The parser accepts
            # any number of dockets on one line; chunk only for very large sheets.
            for start in range(0, len(dockets), 250):
                text_lines.append(",".join(dockets[start:start + 250]))
                line_no += 1
    finally:
        workbook.close()

    if not parsed_sheets:
        raise ValueError("The workbook has no readable sheets.")
    if not text_lines:
        raise ValueError("No docket numbers were found in any sheet.")

    text = "\n".join(text_lines)
    preview = parse_submission(text, resolutions)
    if warnings:
        preview.warnings = warnings + preview.warnings
    return {
        "text": text,
        "resolutions": resolutions,
        "preview": preview.to_dict(),
        "sheets": parsed_sheets,
    }


def _find_template_layout(template_path: Path) -> Tuple[List[str], int, int]:
    wb = load_workbook(template_path, data_only=False)
    ws = wb.active
    header_row = 1
    headers: List[str] = []
    docket_col = 1
    for row in ws.iter_rows(min_row=1, max_row=min(20, ws.max_row), max_col=ws.max_column):
        values = [str(cell.value or "").strip() for cell in row]
        if not any(values):
            continue
        lowered = [v.lower() for v in values]
        matches = [i for i, v in enumerate(lowered) if any(a in v for a in DOCKET_HEADER_ALIASES)]
        if matches:
            header_row = row[0].row
            headers = values
            docket_col = matches[0] + 1
            break
    wb.close()
    if not headers:
        return [DEFAULT_HEADER], 1, 1
    return headers, header_row, docket_col


def create_input_sheet(
    job: CompanyJob,
    input_dir: str | Path,
    template_path: Optional[str | Path] = None,
    chunk: Optional[List[str]] = None,
    suffix: str = "_input.xlsx",
) -> Path:
    target_dir = ensure_dir(input_dir)
    dockets = list(chunk if chunk is not None else job.dockets)
    safe = sanitize_filename(job.name, suffix=suffix)
    path = target_dir / safe
    if path.exists():
        i = 2
        while (target_dir / f"{Path(safe).stem}_{i}.xlsx").exists():
            i += 1
        path = target_dir / f"{Path(safe).stem}_{i}.xlsx"

    if template_path and Path(template_path).exists():
        try:
            headers, header_row, docket_col = _find_template_layout(Path(template_path))
        except Exception:
            headers, header_row, docket_col = [DEFAULT_HEADER], 1, 1
    else:
        headers, header_row, docket_col = [DEFAULT_HEADER], 1, 1

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for col_idx, header in enumerate(headers, start=1):
        if not header:
            continue
        cell = ws.cell(row=header_row, column=col_idx, value=header)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(vertical="center")

    for offset, docket in enumerate(dockets):
        cell = ws.cell(row=header_row + 1 + offset, column=docket_col)
        cell.value = str(docket)
        cell.number_format = "@"

    longest = max((len(str(d)) for d in dockets), default=18)
    ws.column_dimensions[get_column_letter(docket_col)].width = max(18, min(40, longest + 2))
    wb.save(path)
    wb.close()
    job.input_path = str(path)
    return path


def create_chunk_files(
    job: CompanyJob,
    input_dir: str | Path,
    chunk_size: int,
    template_path: Optional[str | Path] = None,
) -> List[Path]:
    ensure_dir(input_dir)
    size = max(1, int(chunk_size or 100))
    chunks = [job.dockets[i : i + size] for i in range(0, len(job.dockets), size)]
    if len(chunks) <= 1:
        return [create_input_sheet(job, input_dir, template_path)]
    return [
        create_input_sheet(
            job,
            input_dir,
            template_path,
            chunk=chunk,
            suffix=f"_part{index}_input.xlsx",
        )
        for index, chunk in enumerate(chunks, start=1)
    ]


def create_all_input_sheets(
    jobs: List[CompanyJob],
    input_dir: str | Path,
    template_path: Optional[str | Path] = None,
) -> Dict[str, str]:
    ensure_dir(input_dir)
    return {
        job.id: str(create_input_sheet(job, input_dir, template_path))
        for job in jobs
    }
