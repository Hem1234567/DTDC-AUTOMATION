from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from office.agents.formatter import Formatter
from office.config import load_config
from office.models import RunState
from office.stats import build_dashboard_stats, read_output_file
from office.utils import atomic_write_json


def _prepared_run(config, company, raw_workbook_all_found, tmp_path):
    result = Formatter(config).format(
        raw_workbook_all_found, company, tmp_path / "output", require_confirmation=False
    )
    company.status = "done"
    company.started_at = "2026-10-29T10:00:00+00:00"
    company.finished_at = "2026-10-29T10:01:00+00:00"
    company.inspection = {"passed": True}
    run = RunState(
        run_id="2026-10-29_100000",
        status="completed",
        started_at="2026-10-29T10:00:00+00:00",
        ended_at="2026-10-29T10:02:00+00:00",
        companies=[company],
        output_dir=str(tmp_path / "output"),
    )
    run.agents["manager"].state = "success"
    run.agents["manager"].tasks_completed = 3
    return run, result


def test_kpis_match_the_delivered_xlsx(config, company, raw_workbook_all_found, tmp_path):
    run, result = _prepared_run(config, company, raw_workbook_all_found, tmp_path)
    stats = build_dashboard_stats(run, config, tmp_path / "runs")
    k = stats["kpis"]
    assert k["companies"]["total"] == 1
    assert k["companies"]["done"] == 1
    assert k["dockets"]["total"] == 3
    assert k["found"]["count"] == 3
    assert k["found"]["missing"] == 0
    assert k["delivered"]["count"] == 3
    assert stats["charts"]["milestones"]["values"] == [3]
    assert stats["charts"]["cities"]["labels"][0] == "Mumbai"
    assert stats["files"][0]["name"] == "Acme Traders_tracked.xlsx"

    # Independently count the final workbook.
    wb = load_workbook(result.output_path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))[1:]
    assert len(rows) == stats["companies"][0]["rows"]
    assert sum(1 for row in rows if row[2] != "NOT FOUND IN DTDC OUTPUT") == k["found"]["count"]
    wb.close()


def test_read_output_file_is_cached_and_counts_milestones(config, company, raw_workbook_all_found, tmp_path):
    _run, result = _prepared_run(config, company, raw_workbook_all_found, tmp_path)
    first = read_output_file(result.output_path, config)
    second = read_output_file(result.output_path, config)
    assert first == second
    assert first["found"] == 3
    assert first["milestones"]["Delivered"] == 3


def test_overdue_edd_counts_non_delivered_only(config, tmp_path):
    raw = tmp_path / "raw.xlsx"
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["CnNo", "Last Milestone", "Destination City", "Destination Pincode", "Booking Date", "Weight", "No. of Pieces", "EDD Date"])
    ws.append(["D1234567890", "Delivered", "Mumbai", "400001", "01-01-2026", 1, 1, "01-01-2026"])
    ws.append(["D1234567891", "In Transit", "Pune", "411001", "01-01-2026", 1, 1, "01-01-2026"])
    ws.append(["D1234567892", "In Transit", "Pune", "411001", "01-01-2026", 1, 1, "not a date"])
    wb.save(raw)
    job = __import__("office.models", fromlist=["CompanyJob"]).CompanyJob(
        id="acme", name="Acme Traders", original_name="Acme Traders",
        dockets=["D1234567890", "D1234567891", "D1234567892"],
    )
    result = Formatter(config).format(raw, job, tmp_path / "out", require_confirmation=False)
    job.status = "done"
    job.found_count = result.found_count
    job.output_path = result.output_path
    job.output_name = result.output_name
    run = RunState(run_id="r", status="completed", started_at="2026-10-29T10:00:00+00:00", ended_at="2026-10-29T10:01:00+00:00", companies=[job])
    stats = build_dashboard_stats(run, config, tmp_path / "runs")
    assert stats["kpis"]["overdue_edd"]["count"] == 1
    assert stats["kpis"]["overdue_edd"]["available"] is True
    # Unparseable EDD is counted in No EDD, not overdue.
    edd = stats["charts"]["edd"]
    assert edd["labels"][-1] == "No EDD"
    assert edd["values"][-1] == 1


def test_history_and_trends(tmp_path, config):
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "2026-10-29_100000"
    run_dir.mkdir(parents=True)
    state = {
        "run_id": "2026-10-29_100000",
        "status": "completed",
        "started_at": "2026-10-29T10:00:00+00:00",
        "ended_at": "2026-10-29T10:02:00+00:00",
        "companies": [
            {"name": "A", "status": "done", "dockets": ["D1234567890", "D1234567891"], "found_count": 2},
            {"name": "B", "status": "done_with_warnings", "dockets": ["D1234567892"], "found_count": 0},
        ],
        "summary": {"duration_seconds": 120},
    }
    atomic_write_json(run_dir / "state.json", state)
    stats = build_dashboard_stats(None, config, runs_root)
    assert stats["status"] == "idle"
    assert len(stats["history"]) == 1
    row = stats["history"][0]
    assert row["companies"] == 2
    assert row["dockets"] == 3
    assert row["found"] == 2
    assert row["found_percent"] == 66.7
