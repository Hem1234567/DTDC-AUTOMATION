"""Courier: waits for the DTDC download, saves it untouched and validates it."""
from __future__ import annotations

import asyncio
import csv
import time
from pathlib import Path
from typing import Any, Dict

from openpyxl import load_workbook

from ..browser import BrowserClosed, BrowserSession, DownloadTimeout, SessionExpired
from ..errors import RunCancelled
from ..models import AGENT_BY_ID, CompanyJob
from ..utils import ensure_dir, sanitize_filename


class Courier:
    id = "courier"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self) -> BrowserSession:
        return self.manager.session  # type: ignore[return-value]

    async def capture(self, job: CompanyJob, raw_dir: str | Path) -> Path:
        session = self.session
        await self.manager.set_step(
            10,
            "Wait for the download",
            agent=self.id,
            company=job.name,
            plain_english=f"Waiting for DTDC to finish the report for {job.name}.",
        )
        last_state = {"value": ""}

        async def on_wait(state: str) -> None:
            if state == last_state["value"]:
                return
            last_state["value"] = state
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="thinking",
                company=job.name,
                task=(
                    "DTDC is processing the report"
                    if state == "processing"
                    else f"Waiting for the {job.name} download"
                ),
                detail="The office will continue automatically when the file arrives.",
                progress=None,
                step=10,
                plain_english=(
                    "DTDC is still preparing the report. The Download Bay is watching for the file."
                ),
            )

        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task=f"Watching the conveyor for {job.name}",
            step=10,
            plain_english="The Courier is watching the Download Bay for the raw DTDC file.",
        )
        try:
            wait_task = asyncio.create_task(
                session.wait_for_download(
                    timeout_s=self.manager.config.get("timeouts_seconds", {}).get("download", 180),
                    on_wait=on_wait,
                )
            )
            cancel_task = asyncio.create_task(self.manager.cancel_event.wait())
            done, pending = await asyncio.wait(
                {wait_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if cancel_task in done and not wait_task.done():
                wait_task.cancel()
                try:
                    await wait_task
                except (asyncio.CancelledError, Exception):
                    pass
                raise RunCancelled()
            if not cancel_task.done():
                cancel_task.cancel()
            download = wait_task.result()
        except RunCancelled:
            raise
        except DownloadTimeout:
            await session.screenshot("step10_download_timeout", step=10, company=job.name, tag="timeout")
            await self.manager.emit(
                type="error",
                agent=self.id,
                company=job.name,
                state="error",
                task="The DTDC download did not arrive",
                detail=(
                    f"No file event or completed file arrived in the Download Bay "
                    f"({Path(raw_dir).resolve()}) before the download timeout."
                ),
                step=10,
                plain_english=(
                    "The report did not arrive in time. Check whether DTDC is still preparing "
                    "it; this company will be marked for a retry."
                ),
            )
            raise
        except (SessionExpired, BrowserClosed):
            raise

        ensure_dir(raw_dir)
        watched_dir = Path(raw_dir).resolve()
        base = watched_dir / sanitize_filename(job.name, suffix="_raw")
        try:
            raw_path = Path(await session.save_download(download, base)).resolve()
        except Exception as exc:
            await session.screenshot("step10_save_failed", step=10, company=job.name, tag="error")
            raise RuntimeError(
                f"The download arrived but could not be saved in the Download Bay "
                f"({watched_dir}): {exc}"
            ) from exc
        if raw_path.parent != watched_dir:
            # Keep the Courier's watched path and the reported path identical.
            try:
                ensure_dir(watched_dir)
                destination = watched_dir / raw_path.name
                if destination.exists() and destination != raw_path:
                    destination.unlink()
                raw_path.replace(destination)
                raw_path = destination
            except Exception as exc:
                raise RuntimeError(
                    f"The download saved outside the Download Bay: {raw_path} "
                    f"(watching {watched_dir}): {exc}"
                ) from exc
        if not raw_path.exists() or raw_path.stat().st_size == 0:
            await session.screenshot("step10_empty_download", step=10, company=job.name, tag="empty")
            raise RuntimeError(f"The downloaded file is empty: {raw_path}")

        self._validate_raw(raw_path)
        job.raw_path = str(raw_path)
        await session.screenshot("step10_downloaded", step=10, company=job.name, tag="download")
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            company=job.name,
            task=f"Raw file saved for {job.name}",
            detail=f"{raw_path.name} · {raw_path.stat().st_size:,} bytes. The raw file is never edited.",
            payload={
                "raw_path": str(raw_path),
                "raw_name": raw_path.name,
                "bytes": raw_path.stat().st_size,
            },
            step=10,
            plain_english=f"The raw DTDC download for {job.name} is safely in the Download Bay.",
        )
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="formatter",
            company=job.name,
            state="walking",
            task=f"Box for {job.name} is moving to the Finishing Studio",
            payload={"raw_path": str(raw_path)},
            step=10,
            plain_english="The raw download is riding the conveyor to the Finishing Studio.",
        )
        return raw_path

    @staticmethod
    def _validate_raw(path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix in (".xlsx", ".xlsm", ".xltx"):
            try:
                wb = load_workbook(path, read_only=True, data_only=True)
                has_rows = any(ws.max_row > 1 for ws in wb.worksheets)
                wb.close()
            except Exception as exc:
                raise RuntimeError(f"The downloaded workbook could not be read: {exc}") from exc
            if not has_rows:
                raise RuntimeError("The downloaded workbook has no data rows.")
            return
        if suffix in (".csv", ".txt", ".tsv"):
            try:
                with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
                    rows = list(csv.reader(handle))
                if len(rows) < 2:
                    raise RuntimeError("The downloaded CSV has no data rows.")
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError(f"The downloaded CSV could not be read: {exc}") from exc
            return
        raise RuntimeError(f"The site downloaded an unsupported file type: {suffix or 'no extension'}")
