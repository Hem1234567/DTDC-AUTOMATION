"""Office Manager: the only component that sequences agents and owns state."""
from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .agents.courier import Courier
from .agents.desk_assistant import DeskAssistant
from .agents.dispatcher import Dispatcher
from .agents.formatter import FormatterAgent, MappingRequired, SOURCE_COLUMNS
from .agents.gatekeeper import Gatekeeper, LoginTimeout
from .agents.inspector import InspectorAgent
from .agents.intake_clerk import IntakeClerk
from .agents.sheet_builder import SheetBuilder
from .agents.tracker import Tracker
from .agents.watchdog import Watchdog
from .browser import BrowserClosed, BrowserError, BrowserSession, SessionExpired
from .config import save_config
from .errors import RunBusy, RunCancelled, RunNotFound
from .event_bus import EventBus
from .models import (
    AGENT_BY_ID,
    WORKFLOW_STEPS,
    AgentState,
    CompanyJob,
    Event,
    RejectedToken,
    RunState,
)
from .parser import parse_submission
from .preview import LivePreviewer
from .report import generate_report, generate_summary_xlsx, make_outputs_zip
from .stats import build_dashboard_stats
from .utils import (
    PROJECT_ROOT,
    atomic_write_json,
    clean_line,
    elapsed_between,
    ensure_dir,
    format_duration,
    new_run_id,
    now_iso,
    read_json,
    sanitize_filename,
)

TERMINAL_STATUSES = {"completed", "completed_with_warnings", "failed", "cancelled"}
ACTIVE_AGENT_STATES = {"walking", "working", "thinking", "waiting_human"}
TERMINAL_AGENT_STATES = {"success", "warning", "error"}


def _manager_idle_state() -> Dict[str, Any]:
    run = RunState(run_id="", status="idle")
    return {
        "run_id": None,
        "status": "idle",
        "step": 0,
        "step_name": "Idle",
        "step_total": 16,
        "companies": [],
        "agents": {k: v.to_dict() for k, v in run.agents.items()},
        "current_company": None,
        "current_company_index": 0,
        "company_count": 0,
        "docket_count": 0,
        "warnings": [],
        "errors": [],
        "summary": {},
        "paused": False,
        "awaiting_human": None,
        "mapping_request": None,
        "elapsed_seconds": 0,
        "preview": {},
        "timeline": [],
        "has_unfinished": False,
        "outputs_zip": None,
        "output_dir": None,
    }


class OfficeManager:
    def __init__(self, config: Dict[str, Any], bus: EventBus, runs_root: str | Path = PROJECT_ROOT / "runs"):
        self.config = config
        self.bus = bus
        self.runs_root = ensure_dir(runs_root)
        self.run: Optional[RunState] = None
        self.session: Optional[BrowserSession] = None
        self.previewer: Optional[LivePreviewer] = None
        self.task: Optional[asyncio.Task] = None
        self.cancel_requested = False
        self.cancel_event = asyncio.Event()
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.human_continue_event = asyncio.Event()
        self._status_before_pause: Optional[str] = None
        self._status_before_human: Optional[str] = None
        self._start_lock = asyncio.Lock()
        self._mapping_future: Optional[asyncio.Future] = None
        self._open_segment: Optional[Dict[str, Any]] = None
        self._all_screenshots: List[str] = []
        self._resuming = False
        self._run_dir: Optional[Path] = None
        self._last_company_durations: List[float] = []
        self.runtime_base_url = str(config.get("runtime_base_url") or "").rstrip("/")

        self.intake = IntakeClerk(self)
        self.sheet_builder = SheetBuilder(self)
        self.gatekeeper = Gatekeeper(self)
        self.desk = DeskAssistant(self)
        self.tracker = Tracker(self)
        self.courier = Courier(self)
        self.formatter = FormatterAgent(self)
        self.inspector = InspectorAgent(self)
        self.dispatcher = Dispatcher(self)
        self.watchdog = Watchdog(self)

    @property
    def portal_url(self) -> str:
        if self.config.get("use_mock_site") and self.runtime_base_url:
            url = f"{self.runtime_base_url}/mock/workspace.html"
            if self.config.get("mock_force_modal"):
                url += "?modal=1"
            return url
        return str(self.config.get("portal_url") or "https://workspace.dtdc.com")

    @property
    def active(self) -> bool:
        return bool(self.task and not self.task.done())

    @property
    def run_dir(self) -> Path:
        if self._run_dir:
            return self._run_dir
        if self.run:
            return self.runs_root / self.run.run_id
        return self.runs_root

    def idle_public(self) -> Dict[str, Any]:
        return _manager_idle_state()

    def public(self) -> Dict[str, Any]:
        if not self.run:
            return self.idle_public()
        data = self.run.public()
        data["preview"] = self.previewer.latest if self.previewer else self.run.preview
        data["run_dir"] = str(self.run_dir)
        data["screenshots"] = self.screenshot_paths()
        data["active"] = self.active
        return data

    def screenshot_paths(self) -> List[str]:
        paths = list(self._all_screenshots)
        if self.session:
            for path in self.session.screenshots:
                if path not in paths:
                    paths.append(path)
        return paths

    async def start(
        self,
        text: str,
        companies: Optional[List[Dict[str, Any]]] = None,
        resolutions: Optional[Dict[str, str]] = None,
        resume_run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        async with self._start_lock:
            if self.active:
                raise RunBusy("A run is already active.")
            if resume_run_id:
                return await self._start_resume(resume_run_id)
            preview = parse_submission(text or "", resolutions)
            if preview.errors:
                raise ValueError(" ".join(preview.errors))
            if not preview.companies:
                raise ValueError("No valid company with dockets was found.")
            if companies:
                incoming = {str(c.get("id")): c for c in companies if isinstance(c, dict)}
                for job in preview.companies:
                    raw = incoming.get(job.id)
                    if not raw:
                        continue
                    new_name = clean_line(str(raw.get("name") or ""))
                    if new_name:
                        job.name = new_name
            # If two renamed cards now share a name, keep both but warn: the
            # output collision policy prevents overwrites.
            seen_names: Dict[str, int] = {}
            for job in preview.companies:
                seen_names[job.name.casefold()] = seen_names.get(job.name.casefold(), 0) + 1
            duplicate_names = [n for n, count in seen_names.items() if count > 1]
            run_id = new_run_id()
            run_dir = ensure_dir(self.runs_root / run_id)
            run = RunState(
                run_id=run_id,
                status="parsing",
                started_at=now_iso(),
                companies=preview.companies,
                source_text=text or "",
                demo_min_state_ms=int((self.config.get("ui") or {}).get("demo_state_min_ms", 0))
                if (self.config.get("ui") or {}).get("demo_mode")
                else 0,
            )
            run.input_dir = str(ensure_dir(run_dir / "input"))
            run.raw_dir = str(ensure_dir(run_dir / "raw"))
            run.output_dir = str(ensure_dir(run_dir / "output"))
            run.screenshot_dir = str(ensure_dir(run_dir / "screenshots"))
            ensure_dir(run_dir / "preview")
            run.events_file = str(run_dir / "events.jsonl")
            for i, job in enumerate(run.companies, start=1):
                job.order_index = i
                job.status = "queued"
            for warning in preview.warnings:
                if warning not in run.warnings:
                    run.warnings.append(warning)
            if duplicate_names:
                run.warnings.append(
                    "Two companies have the same display name after renaming. Files will use the dated collision folder."
                )
            self.run = run
            self._run_dir = run_dir
            self._resuming = False
            self._reset_runtime_flags()
            self.bus.set_run(run_id, run_dir)
            await self._persist()
            await self._emit_preview_start(preview.to_dict())
            self.task = asyncio.create_task(self._run_guarded(resuming=False), name=f"office-run-{run_id}")
            return self.public()

    async def _start_resume(self, run_id: str) -> Dict[str, Any]:
        state = self._load_state(run_id)
        if not state:
            raise RunNotFound(f"Run {run_id} was not found.")
        if state.get("status") in TERMINAL_STATUSES:
            raise RunBusy("That run is already complete.")
        run = self._run_from_state(state)
        run_dir = self.runs_root / run_id
        # A crash may have left a live segment open. Close it before resuming so
        # the Gantt chart does not show an eternal current step.
        for segment in run.timeline:
            if not segment.get("ended_at"):
                segment["ended_at"] = now_iso()
                segment["seconds"] = round(
                    elapsed_between(segment.get("started_at"), segment["ended_at"]), 3
                )
        self.run = run
        self._run_dir = run_dir
        self._resuming = True
        self._reset_runtime_flags()
        self.bus.set_run(run_id, run_dir)
        run.status = "preparing_sheets"
        for job in run.companies:
            if job.status not in ("done", "done_with_warnings"):
                job.status = "queued"
                job.error = None
        for agent in run.agents.values():
            agent.state = "idle"
            agent.task = "Waiting for the resumed run"
            agent.progress = None
            agent.active_since = None
        await self._persist()
        await self.emit(
            type="run_state",
            agent="manager",
            state="working",
            task="Resuming the previous run",
            detail=f"Continuing {run.run_id} from the last completed company.",
            step=2,
            plain_english="The office is reopening a paused run and continuing from the last completed company.",
        )
        self.task = asyncio.create_task(self._run_guarded(resuming=True), name=f"office-resume-{run_id}")
        return self.public()

    def _reset_runtime_flags(self) -> None:
        self.cancel_requested = False
        self.cancel_event = asyncio.Event()
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.human_continue_event = asyncio.Event()
        self._status_before_pause = None
        self._status_before_human = None
        self._mapping_future = None
        self._open_segment = None
        self._all_screenshots = []
        self._last_company_durations = []

    async def _emit_preview_start(self, preview: Dict[str, Any]) -> None:
        await self.emit(
            type="preview_updated",
            agent="intake_clerk",
            state="success",
            task="Consignments parsed",
            payload=preview,
            step=1,
            plain_english="The Intake Clerk has grouped the dockets and checked every token.",
        )
        await self.emit(
            type="agent_state",
            agent="intake_clerk",
            state="success",
            task=f"{len(preview.get('companies', []))} companies ready",
            detail=f"{preview.get('unique_docket_count', 0)} unique dockets.",
            step=1,
            plain_english="The preview is confirmed. The office is waking up.",
        )

    async def _run_guarded(self, resuming: bool) -> None:
        cancelled = False
        top_error: Optional[BaseException] = None
        try:
            await self._execute_body(resuming=resuming)
        except RunCancelled:
            cancelled = True
        except asyncio.CancelledError:
            cancelled = True
        except Exception as exc:
            top_error = exc
            try:
                await self.watchdog.report(
                    exc,
                    agent="manager",
                    company=self.run.current_company if self.run else None,
                    step=self.run.step if self.run else 1,
                    context="run-level failure",
                )
            except Exception:
                pass
            if self.run and str(exc) not in self.run.errors:
                self.run.errors.append(str(exc))
        finally:
            await self._finish(cancelled=cancelled, top_error=top_error)

    async def _execute_body(self, resuming: bool = False) -> None:
        assert self.run is not None
        run = self.run
        if not resuming:
            await self.set_step(
                1,
                "Read consignments",
                agent="intake_clerk",
                plain_english="The Intake Clerk is validating the companies and dockets you pasted.",
            )
            await self.set_run_status(
                "parsing",
                task="Parsing the pasted consignments",
                plain_english="The office is checking for duplicates and invalid tokens.",
            )
            await self._emit_preview_start(
                {
                    "companies": [job.to_dict() for job in run.companies],
                    "unique_docket_count": run.docket_count,
                    "company_count": len(run.companies),
                    "warnings": run.warnings,
                }
            )
        else:
            await self.set_step(
                2,
                "Resume run",
                agent="manager",
                plain_english="The Manager is reopening the last saved point in this run.",
            )

        await self.set_step(
            2,
            "Create the run",
            agent="manager",
            plain_english="Creating the run folders and waking the office.",
        )
        await self.emit_queue()
        await self.set_run_status(
            "preparing_sheets",
            task="Building one upload sheet per company",
            plain_english="The Sheet Builder is preparing one input workbook per company.",
        )

        for job in run.companies:
            if job.status in ("done", "done_with_warnings"):
                continue
            if job.input_path and Path(job.input_path).exists():
                job.status = "sheet_ready"
                continue
            await self.set_step(
                3,
                "Build input sheets",
                agent="sheet_builder",
                company=job.name,
                plain_english=f"Building the upload sheet for {job.name}.",
            )
            try:
                await self.sheet_builder.build(job, run.input_dir or "", self._template_path())
                job.status = "sheet_ready"
                job.progress = 0.05
            except Exception as exc:
                job.status = "failed"
                job.error = f"Could not build the input sheet: {exc}"
                await self.emit(
                    type="error",
                    agent="sheet_builder",
                    company=job.name,
                    state="error",
                    task="Input sheet failed",
                    detail=str(exc),
                    step=3,
                    plain_english=f"The input sheet for {job.name} could not be created, so that company will be skipped.",
                )
            await self.update_company(job)

        runnable = [j for j in run.companies if j.status not in ("done", "done_with_warnings", "failed")]
        if not runnable:
            await self.set_step(15, "Finish the run", agent="manager", plain_english="There are no remaining companies to process.")
            return

        run.current_company = None
        run.current_company_index = 0
        await self.set_step(
            4,
            "Open the workspace",
            agent="gatekeeper",
            plain_english="Opening the local browser with the saved DTDC profile.",
        )
        await self.set_run_status(
            "launching_browser",
            task="Launching the local browser",
            plain_english="The Gatekeeper is opening the browser. Your saved session will be reused if it is still valid.",
        )
        run_dir = self.run_dir
        self.session = BrowserSession(self.config, run_dir, run.screenshot_dir or (run_dir / "screenshots"))
        await self.session.start()
        if (self.config.get("ui") or {}).get("live_browser_preview", True):
            self.previewer = LivePreviewer(
                self,
                self.session,
                run_dir / "preview",
                int((self.config.get("ui") or {}).get("browser_preview_interval_ms", 2000)),
            )
            self.previewer.start()
        await self.checkpoint()

        await self.gatekeeper.open_and_login()
        await self.checkpoint()
        await self.set_run_status(
            "navigating",
            task="Opening Tracking → Bulk Tracking",
            plain_english="The Desk Assistant is opening Bulk Tracking in the DTDC sidebar.",
        )
        await self.desk.open_bulk_tracking()
        await self.set_run_status(
            "processing_company",
            task="Processing the company queue",
            plain_english="The office is processing companies one at a time.",
        )
        await self.checkpoint()

        first = True
        for index, job in enumerate(run.companies, start=1):
            if job.status in ("done", "done_with_warnings", "failed"):
                continue
            if not first:
                await self._reset_bulk_page(job)
            first = False
            await self._process_company(job, index)

        await self.set_step(
            15,
            "Finish the run",
            agent="manager",
            plain_english="All companies are processed. The Manager is assembling the final summary.",
        )
        await self.set_run_status(
            "finalizing",
            task="Assembling the run summary",
            plain_english="The Manager is closing the browser and preparing your results and report.",
        )

    def _template_path(self) -> Optional[Path]:
        path = PROJECT_ROOT / "templates" / "dtdc_bulk_template.xlsx"
        return path if path.exists() else path

    async def _reset_bulk_page(self, next_job: CompanyJob) -> None:
        assert self.run and self.session
        await self.set_run_status(
            "processing_company",
            task=f"Preparing {next_job.name}",
            plain_english=f"Resetting Bulk Tracking for the next company, {next_job.name}.",
        )
        await self.set_step(
            14,
            "Prepare the next company",
            agent="manager",
            company=next_job.name,
            plain_english=f"Returning Bulk Tracking to a clean state for {next_job.name}.",
        )
        await self.emit(
            type="agent_state",
            agent="manager",
            state="working",
            company=next_job.name,
            task=f"Resetting the page for {next_job.name}",
            step=14,
            plain_english="The Manager is resetting Bulk Tracking so the next company starts clean.",
        )
        self.session.drain_downloads()
        # Do not let a completed file from the previous company be mistaken
        # for this company's report by the disk-recovery fallback.
        self.session.clean_downloads()
        try:
            page = self.session.page
            if "bulk" in (page.url or "").lower():
                await page.reload(wait_until="domcontentloaded", timeout=30000)
                await self.session.settle(3000)
            else:
                await self.desk.open_bulk_tracking()
            await self.session.click_optional_modal(timeout_s=3.0)
            ready = await self.desk._bulk_page_ready(self.session, timeout_s=10.0)
            if not ready:
                await self.desk.open_bulk_tracking()
        except RunCancelled:
            raise
        except Exception as exc:
            await self.emit(
                type="warning",
                agent="manager",
                company=next_job.name,
                task="Could not fully reset Bulk Tracking",
                detail=str(exc),
                step=14,
                plain_english="The page could not be reset cleanly. The Desk Assistant will try again for the next company.",
            )
        await self.emit(
            type="agent_state",
            agent="manager",
            state="success",
            company=next_job.name,
            task=f"Bulk Tracking is clean for {next_job.name}",
            step=14,
            plain_english=f"The next company, {next_job.name}, can start with a clean page.",
        )
        await self.emit_queue()
        await self._persist()

    async def _process_company(self, job: CompanyJob, index: int) -> None:
        assert self.run
        run = self.run
        if run.status != "processing_company":
            await self.set_run_status(
                "processing_company",
                task=f"Processing {job.name}",
                plain_english=f"The office is now working on {job.name}.",
            )
        run.current_company = job.name
        run.current_company_index = index
        job.started_at = job.started_at or now_iso()
        job.current_step = 7
        job.status = "uploading"
        job.progress = 0.1
        await self.update_company(job)
        await self.emit_queue()
        per_company_retries = int((self.config.get("retries") or {}).get("per_company", 1))
        attempt = 0
        while True:
            try:
                await self._process_company_once(job)
                job.status = "done_with_warnings" if self._company_has_warning(job) else "done"
                job.progress = 1.0
                job.finished_at = job.finished_at or now_iso()
                job.error = None
                await self.update_company(job)
                self._last_company_durations.append(elapsed_between(job.started_at, job.finished_at))
                break
            except RunCancelled:
                raise
            except SessionExpired as exc:
                await self.watchdog.report(exc, agent="manager", company=job.name, step=run.step)
                await self._recover_session(job)
                attempt += 1
                if attempt > per_company_retries + 1:
                    await self._fail_company(job, exc)
                    break
                continue
            except BrowserClosed as exc:
                await self.watchdog.report(exc, agent="manager", company=job.name, step=run.step)
                await self._recover_browser(job)
                attempt += 1
                if attempt > per_company_retries + 1:
                    await self._fail_company(job, exc)
                    break
                continue
            except Exception as exc:
                if attempt < per_company_retries:
                    await self.watchdog.retry_notice(
                        attempt + 1, per_company_retries, exc, run.step, job.name
                    )
                    attempt += 1
                    await self.emit(
                        type="warning",
                        agent="watchdog",
                        company=job.name,
                        task="Retrying this company",
                        detail=str(exc),
                        step=run.step,
                        plain_english=f"{job.name} hit a problem. The office is retrying the company once.",
                    )
                    await asyncio.sleep(1.5)
                    try:
                        await self._reset_bulk_page(job)
                    except RunCancelled:
                        raise
                    except Exception:
                        pass
                    continue
                await self._fail_company(job, exc)
                break
        job.finished_at = job.finished_at or now_iso()
        job.progress = 1.0
        await self.update_company(job)
        await self.emit_queue()
        await self.emit_eta()
        await self._persist()

    def _company_has_warning(self, job: CompanyJob) -> bool:
        return bool(
            job.missing_dockets
            or job.rejected_tokens
            or job.error
            or (job.inspection and not job.inspection.get("passed"))
        )

    async def _process_company_once(self, job: CompanyJob) -> None:
        assert self.run
        await self.checkpoint()
        await self.tracker.process(job, self._template_path())
        await self.checkpoint()
        job.status = "downloading"
        job.progress = 0.45
        await self.update_company(job)
        await self.courier.capture(job, self.run.raw_dir or "")
        await self.checkpoint()
        job.status = "formatting"
        job.progress = 0.62
        await self.update_company(job)
        await self._format_with_mapping(job)
        await self.checkpoint()
        job.status = "inspecting"
        job.progress = 0.85
        await self.update_company(job)
        report = await self.inspector.inspect(job)
        job.inspection = report.to_dict()
        await self.checkpoint()
        await self.dispatcher.deliver(job)

    async def _format_with_mapping(self, job: CompanyJob):
        try:
            return await self.formatter.process(
                job,
                self.run.output_dir or "",
                mapping_override=None,
                require_confirmation=True,
            )
        except MappingRequired as exc:
            mapping = await self._request_mapping(exc.data.to_dict(), job)
            return await self.formatter.process(
                job,
                self.run.output_dir or "",
                mapping_override=mapping,
                require_confirmation=False,
            )

    async def _request_mapping(self, request: Dict[str, Any], job: CompanyJob) -> Dict[str, str]:
        assert self.run
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._mapping_future = future
        self.run.mapping_request = request
        self._status_before_human = self.run.status
        self.run.status = "awaiting_confirmation"
        self.run.awaiting_human = {
            "kind": "mapping",
            "title": "Confirm the DTDC columns",
            "message": "Match each output column to the downloaded file once. The answer is remembered.",
            "started_at": now_iso(),
            "agent": "formatter",
            "company": job.name,
        }
        await self.emit(
            type="human_required",
            agent="formatter",
            company=job.name,
            state="waiting_human",
            task="Waiting for column mapping confirmation",
            detail="The first real download needs a one-time column match.",
            payload={"kind": "mapping", **request},
            step=11,
            plain_english="The downloaded file has new column names. Confirm the mapping once so the output is right.",
        )
        await self.emit(
            type="agent_state",
            agent="formatter",
            company=job.name,
            state="waiting_human",
            task="Waiting for you to confirm columns",
            step=11,
            plain_english="The Formatter is holding the workbook until you confirm the column mapping.",
        )
        await self._persist()
        cancel_task = asyncio.create_task(self.cancel_event.wait())
        try:
            done, pending = await asyncio.wait(
                {future, cancel_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if cancel_task in done and not future.done():
                future.cancel()
                raise RunCancelled()
            mapping = future.result()
        finally:
            for task in (cancel_task,):
                if not task.done():
                    task.cancel()
            self._mapping_future = None
            self.run.mapping_request = None
            self.run.awaiting_human = None
            self.run.status = self._status_before_human or "processing_company"
            self._status_before_human = None
        await self.emit(
            type="human_resolved",
            agent="formatter",
            company=job.name,
            state="working",
            task="Column mapping confirmed",
            payload={"mapping": mapping},
            step=11,
            plain_english="The column mapping is confirmed and remembered for future downloads.",
        )
        return mapping

    async def confirm_mapping(self, mapping: Dict[str, str]) -> Dict[str, Any]:
        if not self.run or not self.run.mapping_request:
            raise ValueError("There is no column mapping request waiting.")
        clean: Dict[str, str] = {}
        for raw, target in (mapping or {}).items():
            target = str(target or "").strip()
            if target:
                clean[str(raw)] = target
        used: Dict[str, int] = {}
        for target in clean.values():
            used[target] = used.get(target, 0) + 1
        missing = [target for target in SOURCE_COLUMNS if target not in used]
        duplicate_targets = [target for target, count in used.items() if count > 1]
        if missing or duplicate_targets:
            parts = []
            if missing:
                parts.append("Missing: " + ", ".join(missing))
            if duplicate_targets:
                parts.append("More than one source for: " + ", ".join(duplicate_targets))
            raise ValueError("; ".join(parts))
        if not self._mapping_future or self._mapping_future.done():
            raise ValueError("The mapping request is no longer active.")
        merged = dict(self.config.get("source_mapping") or {})
        merged.update(clean)
        self.config["source_mapping"] = merged
        self.config["mapping_confirmed"] = True
        save_config(self.config)
        self._mapping_future.set_result(clean)
        await self._persist()
        return {"ok": True, "mapping": clean}

    async def _fail_company(self, job: CompanyJob, error: BaseException) -> None:
        job.status = "failed"
        job.error = str(error)
        job.error_details = self._friendly_error(error)
        job.finished_at = job.finished_at or now_iso()
        job.progress = 1.0
        await self.update_company(job)
        try:
            await self.watchdog.report(error, agent="manager", company=job.name, step=self.run.step if self.run else 7)
        except Exception:
            pass
        if self.run and job.error not in self.run.errors:
            self.run.errors.append(job.error)
        await self.emit(
            type="warning",
            agent="manager",
            company=job.name,
            state="warning",
            task=f"{job.name} will be skipped",
            detail="The other companies will continue.",
            step=self.run.step if self.run else 7,
            plain_english=f"{job.name} could not be completed. The office is keeping the other companies moving.",
        )

    @staticmethod
    def _friendly_error(error: BaseException) -> str:
        if isinstance(error, LoginTimeout):
            return "The dashboard was not detected. Finish ADFS/MFA in the browser, then use 'I finished logging in'."
        return str(error)

    async def _recover_session(self, job: CompanyJob) -> None:
        assert self.session
        await self.emit(
            type="warning",
            agent="watchdog",
            company=job.name,
            state="waiting_human",
            task="Session expired, asking you to sign in",
            step=self.run.step if self.run else 5,
            plain_english="The DTDC session expired. Please sign in again in the browser; the run will resume at this step.",
        )
        await self.gatekeeper.open_and_login()
        await self.desk.open_bulk_tracking()

    async def _recover_browser(self, job: CompanyJob) -> None:
        assert self.run
        request = {
            "kind": "browser_closed",
            "title": "The browser was closed",
            "message": "Click below and the office will relaunch the browser and resume this company.",
            "started_at": now_iso(),
            "timeout_seconds": float((self.config.get("timeouts_seconds") or {}).get("manual_login", 600)),
            "agent": "watchdog",
            "company": job.name,
        }
        await self.begin_human_wait(request)
        await self.emit(
            type="human_required",
            agent="watchdog",
            company=job.name,
            state="waiting_human",
            task="Waiting for you to relaunch the browser",
            step=self.run.step,
            plain_english="The browser was closed. Click Continue and the office will reopen it.",
        )
        timeout = float(request["timeout_seconds"])
        start = asyncio.get_running_loop().time()
        try:
            while asyncio.get_running_loop().time() - start < timeout:
                await self.checkpoint()
                if self.human_continue_event.is_set():
                    self.human_continue_event.clear()
                    break
                if self.cancel_requested:
                    raise RunCancelled()
                await asyncio.sleep(0.5)
            else:
                raise BrowserClosed("The browser was not relaunched in time.")
        finally:
            await self.end_human_wait()
        if self.previewer:
            await self.previewer.stop()
        if self.session:
            for shot in self.session.screenshots:
                if shot not in self._all_screenshots:
                    self._all_screenshots.append(shot)
            await self.session.close()
        self.session = BrowserSession(self.config, self.run_dir, self.run.screenshot_dir or (self.run_dir / "screenshots"))
        await self.session.start()
        if (self.config.get("ui") or {}).get("live_browser_preview", True):
            self.previewer = LivePreviewer(
                self,
                self.session,
                self.run_dir / "preview",
                int((self.config.get("ui") or {}).get("browser_preview_interval_ms", 2000)),
            )
            self.previewer.start()
        await self.gatekeeper.open_and_login()
        await self.desk.open_bulk_tracking()

    async def begin_human_wait(self, request: Dict[str, Any]) -> None:
        if not self.run:
            return
        self._status_before_human = self.run.status
        self.run.awaiting_human = request
        kind = request.get("kind", "login")
        if kind == "login":
            self.run.status = "awaiting_human_login"
        else:
            self.run.status = "paused"
        await self.emit(
            type="human_required",
            agent=request.get("agent") or "gatekeeper",
            state="waiting_human",
            task=request.get("title") or "Waiting for you",
            detail=request.get("message") or "",
            payload={"kind": kind, **request},
            step=self.run.step,
            plain_english=request.get("message") or "The office needs you to do something in the browser.",
        )
        await self._persist()

    async def end_human_wait(self) -> None:
        if not self.run:
            return
        self.run.awaiting_human = None
        if self.run.status in ("awaiting_human_login", "paused", "awaiting_confirmation"):
            self.run.status = self._status_before_human or "processing_company"
        self._status_before_human = None
        await self.emit(
            type="human_resolved",
            agent="gatekeeper",
            state="working",
            task="Human step finished",
            step=self.run.step,
            plain_english="Thanks. The office is continuing where it paused.",
        )
        await self._persist()

    def request_human_continue(self) -> None:
        self.human_continue_event.set()

    async def pause(self) -> Dict[str, Any]:
        if not self.run or self.run.status in TERMINAL_STATUSES:
            return self.public()
        if self.run.paused:
            return self.public()
        self._status_before_pause = self.run.status
        self.run.paused = True
        self.run.status = "paused"
        self.pause_event.clear()
        await self.emit(
            type="run_state",
            agent="manager",
            state="waiting_human",
            task="Run paused",
            payload={"status": "paused"},
            step=self.run.step,
            plain_english="The run is paused. The current browser page is left safely open.",
        )
        await self._persist()
        return self.public()

    async def resume(self) -> Dict[str, Any]:
        if not self.run:
            return self.public()
        if self.run.status in TERMINAL_STATUSES:
            return self.public()
        self.run.paused = False
        self.pause_event.set()
        if self.run.awaiting_human:
            self.run.status = self._status_before_human or "awaiting_human_login"
        else:
            self.run.status = self._status_before_pause or "processing_company"
        await self.emit(
            type="run_state",
            agent="manager",
            state="working",
            task="Run resumed",
            payload={"status": self.run.status},
            step=self.run.step,
            plain_english="The run is continuing from where it paused.",
        )
        await self._persist()
        return self.public()

    async def cancel(self) -> Dict[str, Any]:
        if not self.run:
            return self.public()
        if self.run.status in TERMINAL_STATUSES and not self.active:
            return self.public()
        self.cancel_requested = True
        self.cancel_event.set()
        self.pause_event.set()
        if self._mapping_future and not self._mapping_future.done():
            self._mapping_future.cancel()
        await self.emit(
            type="warning",
            agent="manager",
            state="warning",
            task="Cancelling the run",
            step=self.run.step,
            plain_english="The Manager is stopping safely. Files already delivered will stay in the output folder.",
        )
        return self.public()

    async def checkpoint(self) -> None:
        if self.cancel_requested:
            raise RunCancelled()
        if self.run and self.run.paused:
            await self.pause_event.wait()
        if self.cancel_requested:
            raise RunCancelled()

    async def set_run_status(
        self,
        status: str,
        task: Optional[str] = None,
        plain_english: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        if not self.run:
            return
        self.run.status = status
        state = "working"
        if status in ("completed",):
            state = "success"
        elif status in ("completed_with_warnings", "paused", "cancelled", "awaiting_human_login", "awaiting_confirmation"):
            state = "warning" if status != "awaiting_human_login" else "waiting_human"
        elif status == "failed":
            state = "error"
        await self.emit(
            type="run_state",
            agent="manager",
            state=state,
            task=task or status.replace("_", " ").title(),
            detail=detail or "",
            payload={"status": status},
            step=self.run.step,
            plain_english=plain_english or task or f"The run is now {status.replace('_', ' ')}.",
        )
        await self._persist()

    async def set_step(
        self,
        step: int,
        name: Optional[str] = None,
        agent: Optional[str] = None,
        company: Optional[str] = None,
        plain_english: Optional[str] = None,
    ) -> None:
        if not self.run:
            return
        self._close_open_segment()
        step_name = name or WORKFLOW_STEPS.get(step, f"Step {step}")
        if company:
            self.run.current_company = company
            for i, job in enumerate(self.run.companies, start=1):
                if job.name == company:
                    self.run.current_company_index = i
                    break
        self.run.step = step
        self.run.step_name = step_name
        started = now_iso()
        segment = {
            "company": company or self.run.current_company or "Setup",
            "step": step,
            "step_name": step_name,
            "started_at": started,
            "ended_at": None,
            "seconds": None,
        }
        self.run.timeline.append(segment)
        self._open_segment = segment
        await self.emit(
            type="step_changed",
            agent=agent or "manager",
            company=company or self.run.current_company,
            state="working",
            task=step_name,
            payload={"step": step, "step_name": step_name, "segment": segment},
            step=step,
            plain_english=plain_english or f"Step {step}: {step_name}.",
        )
        await self._persist()

    def _close_open_segment(self) -> None:
        if not self._open_segment or not self.run:
            return
        segment = self._open_segment
        if segment.get("ended_at"):
            self._open_segment = None
            return
        ended = now_iso()
        segment["ended_at"] = ended
        segment["seconds"] = round(elapsed_between(segment.get("started_at"), ended), 3)
        company = segment.get("company")
        if company and company != "Setup":
            for job in self.run.companies:
                if job.name == company:
                    key = str(segment.get("step_name") or segment.get("step"))
                    job.timings[key] = round(job.timings.get(key, 0.0) + float(segment["seconds"]), 3)
                    break
        self._open_segment = None

    async def emit(self, type: str, **kwargs: Any) -> Dict[str, Any]:
        if not self.run:
            return {}
        step = kwargs.get("step") or self.run.step
        company = kwargs.get("company")
        company_index = None
        if company:
            for i, job in enumerate(self.run.companies, start=1):
                if job.name == company:
                    company_index = i
                    break
        event = Event(
            type=type,
            run_id=self.run.run_id,
            agent=kwargs.get("agent"),
            company=company,
            state=kwargs.get("state"),
            task=kwargs.get("task"),
            detail=kwargs.get("detail"),
            progress=kwargs.get("progress"),
            from_agent=kwargs.get("from_agent"),
            to_agent=kwargs.get("to_agent"),
            payload=kwargs.get("payload") or {},
            step=step,
            step_name=kwargs.get("step_name") or WORKFLOW_STEPS.get(step, self.run.step_name),
            company_index=company_index or kwargs.get("company_index"),
            company_total=len(self.run.companies),
            plain_english=kwargs.get("plain_english") or kwargs.get("task"),
        )
        self._apply_event_to_state(event)
        await self.bus.publish(event)
        if type == "preview_updated":
            self.run.preview = event.payload
        return event.to_dict()

    def _apply_event_to_state(self, event: Event) -> None:
        if not self.run:
            return
        now = event.ts
        if event.type in ("warning",) and event.detail and event.detail not in self.run.warnings:
            self.run.warnings.append(event.detail)
        if event.type == "error" and event.detail and event.detail not in self.run.errors:
            self.run.errors.append(event.detail)
        if event.agent and event.agent in self.run.agents and event.state:
            agent = self.run.agents[event.agent]
            previous = agent.state
            if previous in ACTIVE_AGENT_STATES and event.state in TERMINAL_AGENT_STATES and agent.active_since:
                agent.total_task_seconds += elapsed_between(agent.active_since, now)
                agent.active_since = None
            if event.state in ACTIVE_AGENT_STATES and previous not in ACTIVE_AGENT_STATES:
                agent.active_since = now
            if event.state == "success" and previous != "success":
                agent.tasks_completed += 1
            agent.state = event.state
            if event.task:
                agent.task = event.task
                agent.last_message = event.task
            if event.detail is not None:
                agent.detail = event.detail
            agent.progress = event.progress
            agent.last_event_at = now
        if event.type == "handoff" and event.to_agent in self.run.agents:
            target = self.run.agents[event.to_agent]
            target.state = "walking"
            target.task = event.task or f"Receiving work for {event.company or 'the run'}"
            target.last_event_at = now
        if event.type == "file_ready":
            pass

    async def set_agent_state(
        self,
        agent: str,
        state: str,
        task: str,
        company: Optional[str] = None,
        progress: Optional[float] = None,
        detail: Optional[str] = None,
        step: Optional[int] = None,
        plain_english: Optional[str] = None,
    ) -> None:
        await self.emit(
            type="agent_state",
            agent=agent,
            state=state,
            task=task,
            company=company,
            progress=progress,
            detail=detail,
            step=step,
            plain_english=plain_english,
        )

    async def update_company(self, job: CompanyJob) -> None:
        if not self.run:
            return
        await self.emit(
            type="company_progress",
            agent="manager",
            company=job.name,
            state=self._job_ui_state(job),
            task=self._job_task(job),
            detail=job.error or "",
            progress=job.progress,
            payload={
                "company": job.to_dict(),
                "status": job.status,
                "found": job.found_count,
                "missing": len(job.missing_dockets),
                "inspection_passed": (job.inspection or {}).get("passed"),
            },
            step=job.current_step or self.run.step,
            plain_english=self._job_plain(job),
        )
        await self._persist()

    @staticmethod
    def _job_ui_state(job: CompanyJob) -> str:
        if job.status in ("done", "done_with_warnings"):
            return "success" if job.status == "done" else "warning"
        if job.status == "failed":
            return "error"
        if job.status in ("queued", "sheet_ready"):
            return "idle"
        return "working"

    @staticmethod
    def _job_task(job: CompanyJob) -> str:
        mapping = {
            "queued": "Waiting in the queue",
            "sheet_ready": "Input sheet ready",
            "uploading": "Uploading to DTDC",
            "tracking": "Tracking submitted",
            "downloading": "Waiting for the download",
            "formatting": "Formatting the workbook",
            "inspecting": "Inspecting the workbook",
            "done": "Delivered",
            "done_with_warnings": "Delivered with warnings",
            "failed": "Failed",
            "skipped": "Skipped",
        }
        return mapping.get(job.status, job.status.replace("_", " ").title())

    @staticmethod
    def _job_plain(job: CompanyJob) -> str:
        mapping = {
            "queued": f"{job.name} is waiting for its turn.",
            "sheet_ready": f"The input sheet for {job.name} is ready.",
            "uploading": f"{job.name} is being uploaded to DTDC.",
            "downloading": f"Waiting for the DTDC report for {job.name}.",
            "formatting": f"Cleaning {job.name} into the required 11 columns.",
            "inspecting": f"Checking the final file for {job.name}.",
            "done": f"{job.name} is finished and delivered.",
            "done_with_warnings": f"{job.name} is delivered with warnings to review.",
            "failed": f"{job.name} failed. The other companies will continue.",
        }
        return mapping.get(job.status, f"{job.name}: {job.status}.")

    async def emit_queue(self) -> None:
        if not self.run:
            return
        await self.emit(
            type="queue_update",
            agent="manager",
            state="working",
            task="Company queue updated",
            payload={
                "companies": [
                    {
                        "name": job.name,
                        "status": job.status,
                        "progress": job.progress,
                        "found": job.found_count,
                        "missing": len(job.missing_dockets),
                        "inspection_passed": (job.inspection or {}).get("passed"),
                    }
                    for job in self.run.companies
                ]
            },
            step=self.run.step,
            plain_english="The company queue has been updated.",
        )

    async def emit_eta(self) -> None:
        if not self.run:
            return
        remaining = sum(
            1 for j in self.run.companies if j.status not in ("done", "done_with_warnings", "failed", "skipped")
        )
        avg = (
            sum(self._last_company_durations) / len(self._last_company_durations)
            if self._last_company_durations else None
        )
        eta = round(avg * remaining, 1) if avg and remaining else None
        await self.emit(
            type="eta_update",
            agent="manager",
            state="working",
            task="Time estimate updated",
            payload={"eta_seconds": eta, "remaining": remaining, "label": self._eta_label(eta)},
            step=self.run.step,
            plain_english=f"The office estimates {self._eta_label(eta)}.",
        )

    @staticmethod
    def _eta_label(seconds: Optional[float]) -> str:
        if seconds is None:
            return "calculating the remaining time"
        if seconds < 60:
            return "less than a minute left"
        return f"about {max(1, round(seconds / 60))} min left"

    async def _persist(self) -> None:
        if not self.run:
            return
        try:
            data = self.run.public()
            data["source_text"] = self.run.source_text
            data["events_file"] = str(self.run.events_file or "")
            for key in ("input_dir", "raw_dir", "screenshot_dir"):
                data[key] = getattr(self.run, key)
            atomic_write_json(self.run_dir / "state.json", data)
        except Exception:
            # Persistence must never crash a live run. The current in-memory
            # state and event log remain available.
            pass

    async def _finish(self, cancelled: bool, top_error: Optional[BaseException]) -> None:
        if not self.run:
            return
        run = self.run
        try:
            await self.set_step(15, "Finish the run", agent="manager", plain_english="The office is closing out the run and preparing your files.")
        except Exception:
            pass
        if self.previewer:
            try:
                await self.previewer.stop()
            except Exception:
                pass
            self.previewer = None
        if self.session:
            for shot in self.session.screenshots:
                if shot not in self._all_screenshots:
                    self._all_screenshots.append(shot)
            try:
                await self.session.close()
            except Exception:
                pass
        self._close_open_segment()
        if cancelled or top_error:
            for job in run.companies:
                if job.status in ("queued", "sheet_ready", "uploading", "tracking", "downloading", "formatting", "inspecting"):
                    job.status = "skipped"
                    job.error = "Cancelled before this company finished." if cancelled else "The run stopped before this company finished."
                    job.finished_at = job.finished_at or now_iso()
        run.current_company = None
        run.ended_at = now_iso()
        stats = build_dashboard_stats(run, self.config, self.runs_root)
        warnings_present = bool(
            run.warnings
            or run.errors
            or top_error
            or any(j.status in ("done_with_warnings", "failed") for j in run.companies)
        )
        done_count = sum(1 for j in run.companies if j.status in ("done", "done_with_warnings"))
        if cancelled:
            final_status = "cancelled"
        elif done_count == 0:
            final_status = "failed"
        elif warnings_present:
            final_status = "completed_with_warnings"
        else:
            final_status = "completed"
        run.status = final_status
        try:
            if self.config.get("zip_outputs", True):
                zip_path = make_outputs_zip(run, self.run_dir)
                if zip_path:
                    run.outputs_zip = str(zip_path)
            report_path = generate_report(run, stats, self.run_dir, self.screenshot_paths())
            summary_path = generate_summary_xlsx(run, stats, self.run_dir / "summary.xlsx")
            run.summary = {
                "run_id": run.run_id,
                "status": final_status,
                "companies_total": len(run.companies),
                "companies_done": done_count,
                "companies_failed": sum(1 for j in run.companies if j.status == "failed"),
                "companies_skipped": sum(1 for j in run.companies if j.status == "skipped"),
                "dockets": run.docket_count,
                "found": stats["kpis"]["found"]["count"],
                "missing": stats["kpis"]["found"]["missing"],
                "warnings": len(run.warnings),
                "errors": len(run.errors),
                "duration_seconds": round(run.elapsed_seconds(), 1),
                "duration": format_duration(run.elapsed_seconds()),
                "output_dir": run.output_dir,
                "zip": run.outputs_zip,
                "report": str(report_path),
                "summary_xlsx": str(summary_path),
                "files": [
                    {
                        "name": job.output_name,
                        "company": job.name,
                        "path": job.output_path,
                    }
                    for job in run.companies
                    if job.output_name
                ],
            }
        except Exception as exc:
            run.errors.append(f"Could not build the final report: {exc}")
            if final_status == "completed":
                final_status = "completed_with_warnings"
                run.status = final_status
            run.summary = {
                "run_id": run.run_id,
                "status": final_status,
                "companies_done": done_count,
                "companies_total": len(run.companies),
                "duration": format_duration(run.elapsed_seconds()),
            }
        await self.set_step(16, "Results ready", agent="dispatcher", plain_english="The results are ready in the dashboard.")
        await self.emit(
            type="run_state",
            agent="manager",
            state="success" if final_status == "completed" else ("error" if final_status == "failed" else "warning"),
            task={
                "completed": "Run completed",
                "completed_with_warnings": "Run completed with warnings",
                "failed": "Run failed",
                "cancelled": "Run cancelled",
            }.get(final_status, final_status),
            detail=f"{done_count} of {len(run.companies)} companies delivered.",
            payload={"status": final_status, "summary": run.summary},
            step=16,
            plain_english={
                "completed": "All done. Every company was delivered successfully.",
                "completed_with_warnings": "The run is complete. A few things need your attention in the dashboard.",
                "failed": "The run could not finish. The report has the exact reason and screenshots.",
                "cancelled": "The run was cancelled. Any files already delivered are still in the output folder.",
            }.get(final_status, "The run has ended."),
        )
        await self.emit(
            type="summary",
            agent="manager",
            state="warning" if final_status != "completed" else "success",
            task="Run summary ready",
            payload=run.summary,
            step=16,
            plain_english="The final summary and download links are ready.",
        )
        await self.emit_queue()
        self.task = None
        await self._persist()

    def _load_state(self, run_id: str) -> Optional[Dict[str, Any]]:
        path = self.runs_root / run_id / "state.json"
        data = read_json(path, None)
        return data if isinstance(data, dict) else None

    def _run_from_state(self, data: Dict[str, Any]) -> RunState:
        run_fields = {f.name for f in dataclasses.fields(RunState)}
        kwargs: Dict[str, Any] = {}
        for key in run_fields:
            if key == "companies" or key == "agents":
                continue
            if key in data:
                kwargs[key] = data[key]
        run = RunState(**kwargs)
        run.companies = []
        for raw in data.get("companies") or []:
            job_fields = {f.name for f in dataclasses.fields(CompanyJob)}
            job_data = {k: v for k, v in raw.items() if k in job_fields and k != "rejected_tokens"}
            rejected = [RejectedToken(**r) for r in raw.get("rejected_tokens") or []]
            run.companies.append(CompanyJob(**job_data, rejected_tokens=rejected))
        agents: Dict[str, AgentState] = {}
        agent_fields = {f.name for f in dataclasses.fields(AgentState)}
        for agent_id, raw in (data.get("agents") or {}).items():
            agent_data = {k: v for k, v in raw.items() if k in agent_fields}
            agents[agent_id] = AgentState(**agent_data)
        if agents:
            run.agents = agents
        run.source_text = data.get("source_text") or ""
        run.events_file = str(self.runs_root / run.run_id / "events.jsonl")
        return run

    def get_run(self, run_id: str) -> Dict[str, Any]:
        if self.run and self.run.run_id == run_id:
            return self.public()
        data = self._load_state(run_id)
        if not data:
            raise RunNotFound(run_id)
        data["screenshots"] = [str(p) for p in (self.runs_root / run_id / "screenshots").glob("*.png")]
        data["run_dir"] = str(self.runs_root / run_id)
        return data

    def unfinished_runs(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for state_path in self.runs_root.glob("*/state.json"):
            data = read_json(state_path, None)
            if not isinstance(data, dict):
                continue
            if data.get("status") in TERMINAL_STATUSES:
                continue
            if self.run and data.get("run_id") == self.run.run_id:
                continue
            rows.append(
                {
                    "run_id": data.get("run_id") or state_path.parent.name,
                    "status": data.get("status"),
                    "started_at": data.get("started_at"),
                    "company_count": len(data.get("companies") or []),
                    "docket_count": sum(len(c.get("dockets") or []) for c in data.get("companies") or []),
                }
            )
        rows.sort(key=lambda x: x.get("started_at") or "", reverse=True)
        return rows

    def events_for(self, run_id: str) -> List[Dict[str, Any]]:
        from .event_bus import EventBusReader

        return EventBusReader.read_run(self.runs_root / run_id)

    async def shutdown(self) -> None:
        self.cancel_requested = True
        self.cancel_event.set()
        self.pause_event.set()
        if self.previewer:
            try:
                await self.previewer.stop()
            except Exception:
                pass
        if self.session:
            try:
                await self.session.close()
            except Exception:
                pass
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except Exception:
                pass
