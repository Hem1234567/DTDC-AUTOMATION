"""Dispatcher: publishes the finished workbook and its result card."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from ..models import AGENT_BY_ID, CompanyJob
from ..utils import ensure_dir


class Dispatcher:
    id = "dispatcher"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    async def deliver(self, job: CompanyJob) -> Dict[str, Any]:
        if not job.output_path or not Path(job.output_path).exists():
            raise FileNotFoundError(f"The final file for {job.name} is missing.")
        passed = bool((job.inspection or {}).get("passed"))
        warning = bool(job.missing_dockets) or not passed or bool(job.rejected_tokens)
        job.status = "done_with_warnings" if warning else "done"
        job.current_step = 13
        job.progress = 1.0

        await self.manager.set_step(
            13,
            "Deliver the file",
            agent=self.id,
            company=job.name,
            plain_english=f"Placing {job.output_name} in the Outbox and showing its result card.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task=f"Delivering {job.output_name}",
            step=13,
            plain_english="The Dispatcher is checking the file into the Outbox.",
        )

        copied_to: Optional[str] = None
        destination = str(self.manager.config.get("output_folder") or "").strip()
        if destination:
            try:
                copied_to = self._copy_to_user_folder(Path(job.output_path), Path(destination))
                await self.manager.emit(
                    type="agent_message",
                    agent=self.id,
                    company=job.name,
                    task="Copied to your chosen output folder",
                    detail=copied_to,
                    payload={"copied_to": copied_to},
                    step=13,
                    plain_english="A copy was placed in your chosen output folder.",
                )
            except Exception as exc:
                await self.manager.emit(
                    type="warning",
                    agent=self.id,
                    company=job.name,
                    task="Could not copy to the chosen output folder",
                    detail=f"{destination}: {exc}. The file is still safe in the run output folder.",
                    step=13,
                    plain_english="The copy to your chosen folder failed, but the run output file is still safe.",
                )

        await self.manager.emit(
            type="file_ready",
            agent=self.id,
            company=job.name,
            state="success",
            task=f"{job.output_name} is ready",
            detail=f"{job.row_count} rows · {job.found_count} found · {len(job.missing_dockets)} missing",
            payload={
                "run_id": self.manager.run.run_id,
                "filename": job.output_name,
                "path": job.output_path,
                "row_count": job.row_count,
                "found_count": job.found_count,
                "missing": job.missing_dockets,
                "inspection_passed": passed,
                "warning": warning,
                "copied_to": copied_to,
            },
            step=13,
            plain_english=(
                f"{job.output_name} is ready with {job.row_count} rows."
                + (" It has a few warnings to review." if warning else " All checks passed.")
            ),
        )
        if getattr(self.manager, "session", None):
            await self.manager.session.screenshot(
                "step13_delivered", step=13, company=job.name, tag="delivered"
            )
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="manager",
            company=job.name,
            state="walking",
            task=f"{job.name} is in the Outbox",
            payload={"output_name": job.output_name},
            step=13,
            plain_english="The Dispatcher has delivered the file and is telling the Manager.",
        )
        return {
            "company": job.name,
            "output_name": job.output_name,
            "output_path": job.output_path,
            "row_count": job.row_count,
            "warning": warning,
        }

    @staticmethod
    def _copy_to_user_folder(source: Path, destination: Path) -> str:
        ensure_dir(destination)
        direct = destination / source.name
        if direct.exists():
            dated = destination / datetime.now().strftime("%Y-%m-%d_%H%M")
            ensure_dir(dated)
            direct = dated / source.name
            if direct.exists():
                # Never overwrite a user's existing workbook.
                i = 2
                while True:
                    candidate = dated / f"{source.stem}_{i}{source.suffix}"
                    if not candidate.exists():
                        direct = candidate
                        break
                    i += 1
        shutil.copy2(source, direct)
        return str(direct)
