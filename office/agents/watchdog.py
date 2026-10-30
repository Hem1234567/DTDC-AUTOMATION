"""Watchdog: turns failures into clear, screenshot-backed events."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..browser import BrowserClosed, DownloadTimeout, SessionExpired, SelectorNotFound
from ..models import AGENT_BY_ID


class Watchdog:
    id = "watchdog"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    async def report(
        self,
        error: BaseException,
        agent: str,
        company: Optional[str],
        step: int,
        context: str = "",
    ) -> Dict[str, Any]:
        kind, plain, retryable = self.classify(error)
        screenshot = None
        session = getattr(self.manager, "session", None)
        if session:
            try:
                screenshot = await session.screenshot(
                    f"step{step:02d}_watchdog_error",
                    step=step,
                    company=company or "",
                    tag=kind,
                )
            except Exception:
                screenshot = None
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="warning" if retryable else "error",
            company=company,
            task="Watching a problem" if retryable else "A problem needs attention",
            detail=str(error),
            payload={
                "kind": kind,
                "original_agent": agent,
                "retryable": retryable,
                "screenshot": screenshot,
                "context": context,
            },
            step=step,
            plain_english=plain,
        )
        await self.manager.emit(
            type="error",
            agent=agent,
            company=company,
            state="error",
            task=f"Step {step} failed",
            detail=str(error),
            payload={
                "kind": kind,
                "retryable": retryable,
                "screenshot": screenshot,
                "step": step,
            },
            step=step,
            plain_english=plain,
        )
        return {"kind": kind, "retryable": retryable, "plain": plain, "screenshot": screenshot}

    async def retry_notice(self, attempt: int, max_attempts: int, error: BaseException, step: int, company: Optional[str]) -> None:
        kind, plain, _ = self.classify(error)
        reason = str(error).strip().replace("\n", " ")
        if len(reason) > 240:
            reason = reason[:237] + "…"
        await self.manager.emit(
            type="warning",
            agent=self.id,
            company=company,
            state="thinking",
            task=f"Retrying step {step} ({attempt} of {max_attempts})",
            detail=str(error),
            payload={"kind": kind, "attempt": attempt, "max_attempts": max_attempts},
            step=step,
            plain_english=(
                f"Step {step} failed: {reason or plain} "
                f"The Watchdog is trying again ({attempt} of {max_attempts})."
            ),
        )

    @staticmethod
    def classify(error: BaseException) -> tuple[str, str, bool]:
        if isinstance(error, SessionExpired):
            return (
                "session_expired",
                "The DTDC session expired. The office will pause and ask you to sign in again.",
                False,
            )
        if isinstance(error, BrowserClosed):
            return (
                "browser_closed",
                "The browser window was closed. Reopen it and continue the run.",
                False,
            )
        if isinstance(error, DownloadTimeout):
            return (
                "download_timeout",
                "DTDC did not produce the report in time. This company can be retried.",
                True,
            )
        if isinstance(error, SelectorNotFound):
            return (
                "selector_not_found",
                "The page layout changed or a control was not found. The site may need to be taught this step again.",
                True,
            )
        text = str(error).lower()
        if "limit" in text and ("upload" in text or "file" in text or "rows" in text):
            return (
                "upload_limit",
                "The site rejected the file size. This company can be split into smaller batches.",
                True,
            )
        if "could not be saved" in text or ("download" in text and "save" in text):
            return (
                "download_save",
                "The report downloaded but could not be saved in the Download Bay. "
                "The Watchdog will retry and recover the completed file if it is still in the browser folder.",
                True,
            )
        if "permission" in text or "access is denied" in text:
            return (
                "permission",
                "Windows denied access to a file or folder. Check the path in the run report.",
                False,
            )
        return ("unexpected", "Something unexpected happened. The details and a screenshot are saved.", True)
