"""Desk Assistant: optional modal plus the Tracking → Bulk Tracking route."""
from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from ..browser import BrowserSession, SessionExpired, SelectorNotFound
from ..models import AGENT_BY_ID
from ..utils import human_pause


class DeskAssistant:
    id = "desk_assistant"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self) -> BrowserSession:
        return self.manager.session  # type: ignore[return-value]

    async def open_bulk_tracking(self) -> None:
        session = self.session
        host = (urlparse(session.page.url).hostname or "").lower()
        if host.endswith("dtdc.com") and not host.startswith("limitless."):
            await session.screenshot("step06_wrong_app", step=6, company="", tag="error")
            raise SessionExpired(
                "The browser is on the DTDC Workspace/Web Applications page, not Limitless. "
                "The Desk Assistant will not open the public tracking page. "
                "Finish sign-in until Limitless → Login with ADFS reaches the dashboard."
            )
        await session.wait_for_dashboard_ready(20.0)
        await self.manager.set_step(
            6,
            "Navigate to Bulk Tracking",
            agent=self.id,
            plain_english="Opening Tracking, then Bulk Tracking, in the DTDC sidebar.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="walking",
            task="Walking to the Tracking Room",
            step=6,
            plain_english="The Desk Assistant is heading to Tracking → Bulk Tracking.",
        )

        modal = await session.click_optional_modal(timeout_s=6.0)
        await self.manager.emit(
            type="agent_message",
            agent=self.id,
            state="working",
            task="Optional announcement dismissed" if modal else "No announcement modal today",
            detail="The modal is optional; the run continues either way.",
            payload={"modal_present": modal},
            step=6,
            plain_english=(
                "An optional announcement was dismissed." if modal
                else "There was no announcement modal, so the run continues normally."
            ),
        )

        if await session.is_login_page():
            raise SessionExpired("The session expired before Bulk Tracking opened.")

        already = await self._bulk_page_ready(session)
        if not already:
            await session.click_step(
                "open_tracking_menu",
                text_candidates=["Tracking"],
                css_candidates=[
                    "nav >> text=Tracking",
                    "aside >> text=Tracking",
                    "[role='navigation'] >> text=Tracking",
                ],
                timeout_ms=10000,
            )
            await human_pause(250, 500)
            await session.screenshot("step06_tracking_menu", step=6, company="", tag="tracking")
            modal = await session.click_optional_modal(timeout_s=3.0)
            if modal:
                await self.manager.emit(
                    type="agent_message",
                    agent=self.id,
                    task="A second optional modal was dismissed",
                    payload={"modal_present": True},
                    step=6,
                    plain_english="A second optional message appeared after opening Tracking and was dismissed.",
                )

            if bool(session.config.get("use_mock_site")):
                await session.page.locator("#bulk-tracking-link").click(timeout=5000)
                await session.settle(500)
            else:
                await session.click_step(
                    "click_bulk_tracking",
                    text_candidates=["Bulk Tracking"],
                    css_candidates=["a:has-text('Bulk Tracking')", "button:has-text('Bulk Tracking')"],
                    timeout_ms=10000,
                )
        await human_pause(250, 500)
        if not await self._bulk_page_ready(session, timeout_s=12.0):
            await session.screenshot("step06_bulk_not_ready", step=6, company="", tag="error")
            raise SelectorNotFound(
                "click_bulk_tracking",
                "Bulk Tracking did not become ready (no file upload or format controls were found).",
            )

        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            task="Bulk Tracking is open",
            detail="Format options and file upload are visible.",
            step=6,
            plain_english="The Bulk Tracking page is open and ready for the Tracker.",
        )
        await session.screenshot("step06_bulk_ready", step=6, company="", tag="ready")
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="tracker",
            state="walking",
            task="Handing the page to the Tracker",
            step=6,
            plain_english="The Tracker can now choose Detailed Format and upload the sheet.",
        )

    async def _bulk_page_ready(self, session: BrowserSession, timeout_s: float = 1.0) -> bool:
        deadline = asyncio.get_event_loop().time() + timeout_s
        while asyncio.get_event_loop().time() < deadline:
            url = (session.page.url or "").lower()
            if "/bulktracking" in url:
                return True
            for frame in session.page.frames:
                try:
                    # Real DTDC Flutter Bulk page uses consg_number file input
                    for selector in (
                        "input[name='consg_number']",
                        "input[name='consignment']",
                        "input[type='file']",
                    ):
                        if await frame.locator(selector).count():
                            return True
                    body = await frame.locator("body").inner_text(timeout=600)
                    if "bulk consignment tracking" in body.lower() and (
                        "choose file" in body.lower() or "download report" in body.lower()
                    ):
                        return True
                except Exception:
                    continue
            await session.enable_flutter_semantics()
            try:
                for text in ("Choose File", "Download Report"):
                    if await session.page.get_by_text(text, exact=True).count():
                        return True
            except Exception:
                pass
            await asyncio.sleep(0.3)
        return False

