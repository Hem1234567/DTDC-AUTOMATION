"""Workbook creation for DTDC Bulk Tracking uploads."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .models import CompanyJob
from .utils import ensure_dir, sanitize_filename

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
