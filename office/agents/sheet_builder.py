"""Sheet Builder agent wrapper."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ..models import AGENT_BY_ID, CompanyJob
from ..sheets import create_input_sheet


class SheetBuilder:
    id = "sheet_builder"

    def __init__(self, manager=None):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    async def build(self, job: CompanyJob, input_dir: str | Path, template_path: Optional[str | Path]) -> Path:
        if self.manager:
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="working",
                company=job.name,
                task=f"Building {job.name}_input.xlsx",
                detail=f"{len(job.dockets)} docket(s), one per row, all text.",
                step=3,
                plain_english=f"Creating a clean upload sheet for {job.name}.",
            )
        path = create_input_sheet(job, input_dir, template_path)
        if self.manager:
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="success",
                company=job.name,
                task=f"Input sheet ready for {job.name}",
                payload={"input_path": str(path), "rows": len(job.dockets)},
                step=3,
                plain_english=f"The upload sheet for {job.name} is ready on the Records Desk.",
            )
            await self.manager.emit(
                type="handoff",
                from_agent=self.id,
                to_agent="tracker",
                company=job.name,
                state="walking",
                task=f"Carrying the {job.name} sheet to Tracking",
                payload={"file": path.name, "company": job.name},
                step=3,
                plain_english=f"The sheet is being carried to the Tracking Room for {job.name}.",
            )
        return path
