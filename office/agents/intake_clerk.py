"""Intake Clerk: reads the pasted consignments and prepares the preview."""
from __future__ import annotations

from typing import Dict, Optional

from ..models import AGENT_BY_ID
from ..parser import ParsePreview, parse_submission


class IntakeClerk:
    id = "intake_clerk"

    def __init__(self, manager=None):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    def parse(self, text: str, resolutions: Optional[Dict[str, str]] = None) -> ParsePreview:
        return parse_submission(text, resolutions)

    async def present(self, preview: ParsePreview) -> None:
        if not self.manager:
            return
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            task="Reading your pasted consignments",
            detail=f"{len(preview.companies)} companies · {preview.unique_docket_count} unique dockets",
            step=1,
            plain_english="The Intake Clerk is grouping your dockets by company and checking each token.",
        )
        await self.manager.emit(
            type="preview_updated",
            agent=self.id,
            state="success",
            task="Consignment preview is ready",
            payload=preview.to_dict(),
            step=1,
            plain_english="The preview is ready. Rename a company or fix a warning before starting.",
        )
