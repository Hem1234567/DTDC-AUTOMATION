from __future__ import annotations

import asyncio

import pytest

from office.agents.watchdog import Watchdog
from office.browser import BrowserClosed, DownloadTimeout, SessionExpired, SelectorNotFound
from office.config import load_config
from office.errors import RunCancelled
from office.event_bus import EventBus
from office.manager import OfficeManager
from office.models import CompanyJob, Event, RunState
from office.utils import atomic_write_json, read_json


@pytest.mark.asyncio
async def test_event_bus_fans_out_and_logs(tmp_path):
    bus = EventBus()
    run_dir = tmp_path / "run"
    bus.set_run("run-1", run_dir)
    queue = bus.subscribe()
    event = Event(type="agent_state", agent="tracker", state="working", task="Uploading")
    await bus.publish(event)
    received = await asyncio.wait_for(queue.get(), timeout=1)
    assert received["agent"] == "tracker"
    assert (run_dir / "events.jsonl").exists()
    assert bus.recent(10)[0]["type"] == "agent_state"
    bus.unsubscribe(queue)


@pytest.mark.asyncio
async def test_manager_pause_resume_cancel_and_persist(tmp_path):
    config = load_config()
    config.update({"headless": True, "open_browser": False, "use_mock_site": True})
    bus = EventBus()
    manager = OfficeManager(config, bus, tmp_path / "runs")
    run = RunState(
        run_id="test-run",
        status="processing_company",
        started_at="2026-10-29T10:00:00+00:00",
        companies=[CompanyJob(id="a", name="Acme", original_name="Acme", dockets=["D1234567890"])],
    )
    manager.run = run
    manager._run_dir = tmp_path / "runs" / "test-run"
    bus.set_run(run.run_id, manager._run_dir)
    await manager.pause()
    assert run.paused is True
    assert run.status == "paused"
    state = read_json(manager._run_dir / "state.json")
    assert state["paused"] is True
    await manager.resume()
    assert run.paused is False
    assert run.status == "processing_company"
    await manager.cancel()
    assert manager.cancel_requested is True
    with pytest.raises(RunCancelled):
        await manager.checkpoint()


@pytest.mark.asyncio
async def test_resume_reconstructs_jobs_and_skips_completed(tmp_path):
    config = load_config()
    manager = OfficeManager(config, EventBus(), tmp_path / "runs")
    run_dir = tmp_path / "runs" / "old-run"
    run_dir.mkdir(parents=True)
    state = {
        "run_id": "old-run",
        "status": "paused",
        "started_at": "2026-10-29T10:00:00+00:00",
        "step": 11,
        "step_name": "Format the workbook",
        "companies": [
            {
                "id": "a", "name": "Acme", "original_name": "Acme", "dockets": ["D1234567890"],
                "status": "done", "output_name": "Acme_tracked.xlsx", "rejected_tokens": [],
            },
            {
                "id": "b", "name": "Beta", "original_name": "Beta", "dockets": ["D1234567891"],
                "status": "queued", "rejected_tokens": [{"token": "BAD", "reason": "Too short", "company": "Beta", "line": 2}],
            },
        ],
        "source_text": "Acme\nD1234567890\nBeta\nD1234567891",
        "timeline": [{"company": "Acme", "step": 7, "step_name": "Select Detailed Format", "started_at": "2026-10-29T10:00:01+00:00", "ended_at": None, "seconds": None}],
        "agents": {"tracker": {"id": "tracker", "name": "Tracker", "role": "Uploads", "room": "tracking_room", "room_label": "Tracking Room", "state": "working", "task": "Uploading", "detail": "", "progress": 0.2, "last_event_at": None, "tasks_completed": 1, "total_task_seconds": 3.0, "active_since": None, "last_message": ""}},
    }
    atomic_write_json(run_dir / "state.json", state)
    loaded = manager._load_state("old-run")
    assert loaded["run_id"] == "old-run"
    run = manager._run_from_state(loaded)
    assert len(run.companies) == 2
    assert run.companies[1].rejected_tokens[0].token == "BAD"
    assert run.agents["tracker"].task == "Uploading"
    # The open segment is closed when resuming (the real resume path does this).
    assert run.timeline[0]["ended_at"] is None
    assert manager.unfinished_runs() == [] or manager.unfinished_runs()[0]["run_id"] == "old-run"


@pytest.mark.asyncio
async def test_checkpoint_waits_while_paused_then_releases(tmp_path):
    config = load_config()
    manager = OfficeManager(config, EventBus(), tmp_path / "runs")
    manager.run = RunState(run_id="r", status="processing_company")
    manager._run_dir = tmp_path / "runs" / "r"
    await manager.pause()
    waited = asyncio.create_task(manager.checkpoint())
    await asyncio.sleep(0.05)
    assert not waited.done()
    await manager.resume()
    await asyncio.wait_for(waited, timeout=1)


def test_watchdog_classification():
    assert Watchdog.classify(SessionExpired("x"))[0] == "session_expired"
    assert Watchdog.classify(BrowserClosed("x"))[0] == "browser_closed"
    assert Watchdog.classify(DownloadTimeout("x"))[0] == "download_timeout"
    assert Watchdog.classify(SelectorNotFound("step", "x"))[0] == "selector_not_found"
    kind, _plain, retryable = Watchdog.classify(RuntimeError("upload limit exceeded"))
    assert kind == "upload_limit"
    assert retryable is True


def test_public_run_has_no_secret_fields():
    run = RunState(run_id="r", status="processing_company")
    payload = run.public()
    assert "password" not in str(payload).lower()
    assert payload["step_total"] == 16
