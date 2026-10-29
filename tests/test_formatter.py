from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from office.agents.formatter import Formatter, MappingRequired
from office.agents.inspector import Inspector
from office.models import REQUIRED_COLUMNS

SOURCE_COLUMNS = [
    "CnNo", "Last Milestone", "Destination City", "Destination Pincode",
    "Booking Date", "Weight", "No. of Pieces", "EDD Date",
]


def test_formatter_creates_exact_eleven_columns(config, company, raw_workbook, tmp_path):
    original_hash = hashlib.sha256(raw_workbook.read_bytes()).hexdigest()
    result = Formatter(config).format(raw_workbook, company, tmp_path / "output", require_confirmation=False)
    assert Path(result.output_path).name == "Acme Traders_tracked.xlsx"
    assert result.row_count == 3
    assert result.found_count == 2
    assert result.missing_dockets == ["D9999999999"]
    assert hashlib.sha256(raw_workbook.read_bytes()).hexdigest() == original_hash
    wb = load_workbook(result.output_path, data_only=True)
    ws = wb.active
    assert ws.title == "Tracking"
    assert [ws.cell(1, i).value for i in range(1, 12)] == REQUIRED_COLUMNS
    assert ws.max_column == 11
    # New weight and amount are present and blank
    assert ws.cell(2, REQUIRED_COLUMNS.index("NEW WEIGHT") + 1).value is None
    assert ws.cell(2, REQUIRED_COLUMNS.index("AMOUNT") + 1).value is None
    # Text identifiers and leading zero-capable values
    assert ws.cell(2, 2).value == "D1234567890"
    assert ws.cell(2, 2).number_format == "@"
    assert ws.cell(2, 5).value == "400001"
    assert ws.cell(2, 5).number_format == "@"
    # Missing row marker
    last = ws.max_row
    assert ws.cell(last, 2).value == "D9999999999"
    assert ws.cell(last, 3).value == "NOT FOUND IN DTDC OUTPUT"
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:K4"
    wb.close()


def test_formatter_detects_header_below_title(config, company, raw_workbook, tmp_path):
    result = Formatter(config).format(raw_workbook, company, tmp_path, require_confirmation=False)
    assert result.source_headers[0] == "S.No"
    assert "Origin City" not in result.mapping
    assert result.mapping["CnNo"] == "CnNo"


def test_formatter_requires_confirmation_on_first_run(company, raw_workbook_all_found, tmp_path):
    from office.config import load_config
    cfg = load_config()
    cfg["mapping_confirmed"] = False
    with pytest.raises(MappingRequired) as raised:
        Formatter(cfg).format(raw_workbook_all_found, company, tmp_path, require_confirmation=True)
    data = raised.value.data
    assert data.raw_headers
    assert set(data.proposed.values()) >= set(SOURCE_COLUMNS)
    assert data.missing == []


def test_formatter_mapping_override_is_respected(config, company, raw_workbook_all_found, tmp_path):
    mapping = {
        "CnNo": "CnNo",
        "Last Milestone": "Last Milestone",
        "Destination City": "Destination City",
        "Destination Pincode": "Destination Pincode",
        "Booking Date": "Booking Date",
        "Weight": "Weight",
        "No. of Pieces": "No. of Pieces",
        "EDD Date": "EDD Date",
    }
    result = Formatter(config).format(
        raw_workbook_all_found, company, tmp_path, mapping_override=mapping, require_confirmation=False
    )
    assert result.output_path
    assert result.missing_dockets == []


def test_formatter_missing_required_column_raises(config, company, tmp_path):
    raw = tmp_path / "missing.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["CnNo", "Last Milestone", "Destination City", "Destination Pincode", "Booking Date", "Weight", "No. of Pieces"])
    ws.append(["D1234567890", "Delivered", "Mumbai", "400001", "01-10-2026", 1, 1])
    wb.save(raw)
    with pytest.raises(MappingRequired) as raised:
        Formatter(config).format(raw, company, tmp_path / "out", require_confirmation=False)
    assert "EDD Date" in raised.value.data.missing


def test_formatter_detects_ambiguous_weight_columns(config, company, tmp_path):
    raw = tmp_path / "ambiguous.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append([
        "CnNo", "Last Milestone", "Destination City", "Destination Pincode",
        "Booking Date", "Actual Weight", "Charged Weight", "No. of Pieces", "EDD Date",
    ])
    ws.append(["D1234567890", "Delivered", "Mumbai", "400001", "01-10-2026", 1, 2, 1, "05-10-2026"])
    wb.save(raw)
    with pytest.raises(MappingRequired) as raised:
        Formatter(config).format(raw, company, tmp_path / "out", require_confirmation=False)
    assert raised.value.data.ambiguous


def test_missing_policy_skip_does_not_append(config, company, raw_workbook, tmp_path):
    cfg = dict(config)
    cfg["missing_row_policy"] = "skip"
    result = Formatter(cfg).format(raw_workbook, company, tmp_path, require_confirmation=False)
    assert result.row_count == 2
    assert result.missing_dockets == ["D9999999999"]
    wb = load_workbook(result.output_path)
    ws = wb.active
    assert ws.max_row == 3
    wb.close()


def test_order_like_input_sorts_rows(config, raw_workbook, tmp_path, make_company):
    job = make_company(dockets=["7000012345", "D1234567890"])
    cfg = dict(config)
    cfg["order_like_input"] = True
    result = Formatter(cfg).format(raw_workbook, job, tmp_path, require_confirmation=False)
    wb = load_workbook(result.output_path)
    ws = wb.active
    assert ws.cell(2, 2).value == "7000012345"
    assert ws.cell(3, 2).value == "D1234567890"
    wb.close()


def test_inspector_passes_on_clean_file(config, company, raw_workbook_all_found, tmp_path):
    result = Formatter(config).format(raw_workbook_all_found, company, tmp_path / "output", require_confirmation=False)
    report = Inspector().inspect(result.output_path, company)
    assert report.passed is True
    assert report.issues == []
    assert len(report.checks) >= 12


def test_inspector_flags_missing_docket(config, raw_workbook, tmp_path):
    job = __import__("office.models", fromlist=["CompanyJob"]).CompanyJob(
        id="acme", name="Acme Traders", original_name="Acme Traders",
        dockets=["D1234567890", "7000012345", "D9999999999"],
    )
    cfg = dict(config)
    cfg["missing_row_policy"] = "skip"
    result = Formatter(cfg).format(raw_workbook, job, tmp_path, require_confirmation=False)
    report = Inspector().inspect(result.output_path, job)
    assert report.passed is False
    assert any(issue["id"] == "every_docket_once" for issue in report.issues)


def test_output_collision_uses_dated_subfolder(config, company, raw_workbook_all_found, tmp_path):
    formatter = Formatter(config)
    first = formatter.format(raw_workbook_all_found, company, tmp_path / "out", require_confirmation=False)
    second = formatter.format(raw_workbook_all_found, company, tmp_path / "out", require_confirmation=False)
    assert Path(first.output_path).parent == tmp_path / "out"
    assert Path(second.output_path).name == Path(first.output_path).name
    assert Path(second.output_path).parent != Path(first.output_path).parent
    assert Path(second.output_path).exists()
