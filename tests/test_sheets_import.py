from __future__ import annotations

import io
from pathlib import Path

from openpyxl import Workbook, load_workbook

from office.models import CompanyJob
from office.sheets import DEFAULT_HEADER, create_input_sheet, read_company_sheets


def build_multisheet_workbook() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Axiogen"
    ws.append(["Docket Number"])
    ws.append(["C5001149110"])
    ws.append([None])
    ws.append(["D1017241230, D1017241241"])

    nuventyra = wb.create_sheet("Nuventyra")
    nuventyra.append(["V3501965655 "])
    nuventyra.append(["V3502093027"])

    wb.create_sheet("Empty Sheet")
    stream = io.BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()


def test_multisheet_import_uses_sheet_names_and_skips_empty():
    result = read_company_sheets(build_multisheet_workbook())
    companies = {c["name"]: c["dockets"] for c in result["preview"]["companies"]}
    assert companies == {
        "Axiogen": ["C5001149110", "D1017241230", "D1017241241"],
        "Nuventyra": ["V3501965655", "V3502093027"],
    }
    assert any("Empty Sheet" in warning for warning in result["preview"]["warnings"])
    assert result["resolutions"]


def test_bulk_input_is_one_column_with_continuous_dockets(tmp_path):
    job = CompanyJob(id="axiogen-1", name="Axiogen", original_name="Axiogen", dockets=["C5001149110", "D1017241230", "D1017241241"])
    path = create_input_sheet(job, tmp_path, template_path=Path("templates/dtdc_bulk_template.xlsx"))
    wb = load_workbook(path, read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    max_column = ws.max_column
    wb.close()
    assert max_column == 1 or all(not any(cell is not None for cell in row[1:]) for row in rows)
    assert rows[0][0] == DEFAULT_HEADER
    assert [row[0] for row in rows[1:]] == job.dockets
    assert all(row[0] is not None for row in rows[1:])
