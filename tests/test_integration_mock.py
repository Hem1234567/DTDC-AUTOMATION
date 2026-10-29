from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from openpyxl import load_workbook

from app import create_app
from office.config import load_config
from office.models import REQUIRED_COLUMNS
from office.stats import build_dashboard_stats

pytestmark = pytest.mark.integration

SAMPLE = """ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346
Northwind Logistics
D9876543210,D9876543211,D9876543212"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def wait_for_run(manager, timeout_s: float = 120):
    started = time.monotonic()
    while time.monotonic() - started < timeout_s:
        if not manager.active and manager.run and manager.run.status in (
            "completed", "completed_with_warnings", "failed", "cancelled"
        ):
            return
        await __import__("asyncio").sleep(0.3)
    raise AssertionError(f"run did not finish: {manager.run.status if manager.run else 'none'}")


@pytest.mark.asyncio
async def test_full_mock_run_with_modal_and_saved_session_then_without_modal(tmp_path):
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    config = load_config()
    config.update(
        {
            "use_mock_site": True,
            "mock_auto_login": True,
            "headless": True,
            "mapping_confirmed": True,
            "open_browser": False,
            "mock_force_modal": True,
            "browser_profile_dir": str(tmp_path / "browser_profile"),
            "zip_outputs": True,
            "runtime_base_url": base,
        }
    )
    config["ui"]["live_browser_preview"] = False
    config["timeouts_seconds"]["download"] = 45
    app = create_app(config=config, runs_root=tmp_path / "runs", runtime_base_url=base)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        await __import__("asyncio").sleep(0.1)
    assert server.started
    manager = app.state.manager
    try:
        # First run: fresh login + the optional announcement modal.
        await manager.start(SAMPLE)
        await wait_for_run(manager, timeout_s=120)
        first = manager.run
        assert first is not None
        assert first.status in ("completed", "completed_with_warnings"), first.errors
        assert [c.status for c in first.companies] == ["done", "done", "done"]
        assert all((c.inspection or {}).get("passed") for c in first.companies)
        events = manager.events_for(first.run_id)
        assert any(event.get("task") == "Optional announcement dismissed" for event in events)
        assert not any("demo-only" in str(event) for event in events)
        assert not any("password" in str(event).lower() for event in events)
        # Raw files are kept and final files have the exact headers.
        for job in first.companies:
            assert Path(job.raw_path).exists()
            assert Path(job.output_path).name == f"{job.name}_tracked.xlsx"
            wb = load_workbook(job.output_path, read_only=True)
            headers = [cell.value for cell in next(wb.active.iter_rows(min_row=1, max_row=1))]
            wb.close()
            assert headers == REQUIRED_COLUMNS
        stats = build_dashboard_stats(first, config, tmp_path / "runs")
        assert stats["kpis"]["found"]["count"] == 8
        assert stats["kpis"]["found"]["missing"] == 0
        assert len(stats["files"]) == 3
        assert first.summary["report"]
        assert Path(first.summary["report"]).exists()
        assert Path(first.summary["summary_xlsx"]).exists()
        assert first.outputs_zip and Path(first.outputs_zip).exists()

        # Second run: saved session is reused; no modal this time.
        manager.config["mock_force_modal"] = False
        await manager.start("ABC Traders\nD1234567890,D1234567891")
        await wait_for_run(manager, timeout_s=90)
        second = manager.run
        assert second.status in ("completed", "completed_with_warnings"), second.errors
        second_events = manager.events_for(second.run_id)
        assert any(event.get("task") == "No announcement modal today" for event in second_events)
        assert any("Saved DTDC session is still valid" in str(event.get("task", "")) for event in second_events)
        assert (second.companies[0].inspection or {}).get("passed") is True

        # A company-level failure is recorded and the next company still runs.
        await manager.start("Bad Co\nFAIL123456\nGood Co\nD1234567890")
        await wait_for_run(manager, timeout_s=120)
        third = manager.run
        assert third.status == "completed_with_warnings"
        by_name = {c.name: c for c in third.companies}
        assert by_name["Bad Co"].status == "failed"
        assert by_name["Good Co"].status == "done"
        assert (by_name["Good Co"].inspection or {}).get("passed") is True
        assert Path(by_name["Good Co"].output_path).exists()
    finally:
        await manager.shutdown()
        server.should_exit = True
        thread.join(timeout=5)
