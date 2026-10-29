"""Gatekeeper: opens the portal and waits for the human to authenticate."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from ..models import AGENT_BY_ID
from ..browser import BrowserClosed, BrowserSession, SessionExpired
from ..credentials import CredentialError, load_credentials
from ..utils import human_pause, now_iso


class LoginTimeout(Exception):
    pass


class Gatekeeper:
    id = "gatekeeper"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self) -> BrowserSession:
        return self.manager.session  # type: ignore[return-value]

    async def open_and_login(self) -> None:
        session = self.session
        await self.manager.set_step(
            4,
            "Open workspace",
            agent=self.id,
            plain_english="Opening the saved DTDC browser session.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="walking",
            task="Opening the Portal Gate",
            detail="Using the saved browser profile. No credentials are read unless you enabled automatic sign-in.",
            step=4,
            plain_english="The Gatekeeper is opening the DTDC workspace in the local browser.",
        )
        await session.navigate(self.manager.portal_url)
        await self.manager.checkpoint()
        await session.screenshot("step04_workspace_open", step=4, company="", tag="open")

        if await session.is_dashboard():
            await self._already_logged_in()
            return

        if not bool(self.manager.config.get("use_mock_site")):
            await self._real_login_flow()
            if await session.is_dashboard():
                await self._finish_login()
                return
            raise LoginTimeout("The Limitless dashboard was not reached.")

        # Limitless is normally the first app on the workspace home.
        try:
            await session.click_step(
                "open_limitless",
                text_candidates=["Limitless"],
                css_candidates=["a:has-text('Limitless')", "[title*='Limitless' i]"],
                timeout_ms=10000,
            )
            await human_pause(250, 500)
            await session.screenshot("step04_limitless", step=4, company="", tag="limitless")
        except Exception:
            # Some sessions land straight on the DTDC login page.
            if not await session.is_dashboard():
                if not await self._has_access_button(session):
                    raise
        await self.manager.checkpoint()
        if await session.is_dashboard():
            await self._already_logged_in()
            return

        await self.manager.set_step(
            5,
            "Sign in",
            agent=self.id,
            plain_english="Access DTDC and start the ADFS sign-in.",
        )
        await session.click_step(
            "click_access_dtdc",
            text_candidates=["Access DTDC", "Access dtdc"],
            css_candidates=["button:has-text('Access DTDC')", "a:has-text('Access DTDC')"],
            timeout_ms=10000,
        )
        await human_pause(200, 450)
        await session.screenshot("step05_access_dtdc", step=5, company="", tag="access")
        if await session.is_dashboard():
            await self._already_logged_in()
            return

        await session.click_step(
            "click_login_with_adfs",
            text_candidates=["Login with ADFS", "Login with Adfs", "ADFS"],
            css_candidates=["button:has-text('ADFS')", "a:has-text('ADFS')"],
            timeout_ms=10000,
        )
        await human_pause(250, 550)

        mock_auto = bool(
            self.manager.config.get("use_mock_site")
            and self.manager.config.get("mock_auto_login")
        )
        if mock_auto:
            await self._mock_auto_sign_in()
        else:
            await self._wait_for_human_login()
        await self._finish_login()

    async def _real_login_flow(self) -> None:
        """Navigate the real HySecure/OneAccess/Limitless sign-in chain.

        Saved credentials are used only when the user opted in. MFA is always
        left to the human. No credential value is ever emitted or logged.
        """
        session = self.session
        await self.manager.set_step(
            5,
            "Sign in",
            agent=self.id,
            plain_english="Navigating the DTDC Workspace, OneAccess, ADFS and Limitless sign-in.",
        )
        try:
            creds = load_credentials()
        except CredentialError:
            creds = None
        auto_login = bool(creds and creds.auto_login)
        if auto_login:
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="working",
                task="Using saved DTDC sign-in",
                detail="Saved credentials are decrypted locally only for the sign-in fields; MFA is never automated.",
                step=5,
                plain_english="The Gatekeeper is using the credentials you saved. MFA remains yours.",
            )
        oneaccess_attempted = False
        adfs_attempted = False
        human_rounds = 0
        session_resets = 0
        for _ in range(18):
            await self.manager.checkpoint()
            if await session.has_session_expired():
                session_resets += 1
                await session.screenshot("step05_session_expired", step=5, company="", tag="expired")
                await self.manager.emit(
                    type="warning",
                    agent=self.id,
                    state="working",
                    task="The HySecure session had expired",
                    detail="DTDC reported that the session expired or the account is open in another client. Reopening the workspace.",
                    step=5,
                    plain_english="The old DTDC session was no longer valid. The Gatekeeper is opening the workspace again.",
                )
                await session.dismiss_session_expired()
                if session_resets > 2:
                    raise LoginTimeout(
                        "The DTDC account session is still active in another browser/client. "
                        "Close the other DTDC session, then retry."
                    )
                await session.navigate(self.manager.portal_url)
                oneaccess_attempted = False
                adfs_attempted = False
                continue
            if await session.is_dashboard():
                return
            if await session.is_limitless_login():
                await session.screenshot("step05_limitless_login", step=5, company="", tag="limitless")
                await session.enable_flutter_semantics()
                try:
                    await session.click_step(
                        "click_limitless_adfs",
                        ["Login with ADFS", "Login with Adfs"],
                        ["button:has-text('ADFS')"],
                        timeout_ms=12000,
                    )
                except Exception:
                    pass
                await human_pause(600, 1000)
                continue
            if await session.is_webapps_page():
                await session.screenshot("step05_webapps", step=5, company="", tag="apps")
                await self._open_limitless()
                continue
            if await session.is_hysecure_signin():
                if auto_login and not oneaccess_attempted:
                    oneaccess_attempted = True
                    await self.manager.emit(
                        type="agent_state",
                        agent=self.id,
                        state="working",
                        task="Opening OneAccessDTDC",
                        step=5,
                        plain_english="The Gatekeeper is opening the corporate OneAccess sign-in.",
                    )
                    if await self._click_oneaccess(creds):
                        await human_pause(800, 1200)
                        continue
                await self._wait_for_human(
                    "Complete the DTDC Workspace sign-in in the browser. "
                    "The office continues automatically when Web Applications appears."
                )
                human_rounds += 1
                continue
            if await session.is_adfs_login():
                if auto_login and not adfs_attempted:
                    adfs_attempted = True
                    await self.manager.emit(
                        type="agent_state",
                        agent=self.id,
                        state="working",
                        task="Filling the ADFS sign-in",
                        step=5,
                        plain_english="The Gatekeeper is filling your saved ADFS sign-in. Complete MFA yourself if asked.",
                    )
                    if await self._fill_adfs(creds):
                        await human_pause(800, 1200)
                        continue
                await self._wait_for_human(
                    "Complete ADFS/MFA in the browser window. The office never reads or stores MFA codes."
                )
                human_rounds += 1
                continue
            if await session.is_limitless_root():
                # Flutter loads after the URL changes. Never fall through to a
                # public Tracking page while the real dashboard is still loading.
                await session.page.wait_for_timeout(900)
                continue
            # Unknown intermediate page (SSO spinner, error, MFA page, etc.).
            await self._wait_for_human(
                "Finish the sign-in step in the browser. The office will pick up the Limitless dashboard automatically."
            )
            human_rounds += 1
            if human_rounds > 3:
                break
        if not await session.is_dashboard():
            await session.screenshot("step05_login_failed", step=5, company="", tag="failed")
            raise LoginTimeout("The Limitless dashboard was not reached during sign-in.")

    async def _click_oneaccess(self, creds) -> bool:
        try:
            await self.session.click_step(
                "open_oneaccess",
                ["OneAccessDTDC", "One Access DTDC", "OneAccess"],
                ["[id='idpbutton 0']", "button:has-text('OneAccessDTDC')"],
                timeout_ms=12000,
            )
            await self.session.settle(1500)
            return True
        except Exception:
            return False

    async def _fill_adfs(self, creds) -> bool:
        if not creds:
            return False
        session = self.session
        try:
            page = session.page
            user = page.locator("#userNameInput")
            password = page.locator("#passwordInput")
            submit = page.locator("#submitButton")
            if not await user.count() or not await user.is_visible():
                return False
            await user.fill(creds.username)
            await password.fill(creds.password)
            await submit.click()
            await session.settle(1800)
            return True
        except Exception:
            return False

    async def _open_limitless(self) -> bool:
        session = self.session
        try:
            await session.click_step(
                "open_limitless",
                ["Limitless"],
                ["a:has-text('Limitless')", "[title*='Limitless' i]"],
                timeout_ms=12000,
            )
            await session.settle(2000)
            await session.page.wait_for_timeout(1000)
            session._active_page = session._latest_page()
            await session.enable_flutter_semantics()
            return True
        except Exception:
            return False

    async def _wait_for_human(self, message: str) -> str:
        session = self.session
        timeout = float(self.manager.config.get("timeouts_seconds", {}).get("manual_login", 600))
        request = {
            "kind": "login",
            "title": "Your turn to sign in",
            "message": message,
            "started_at": now_iso(),
            "timeout_seconds": timeout,
            "agent": self.id,
        }
        await self.manager.begin_human_wait(request)
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="waiting_human",
            task="Waiting for you to finish signing in",
            detail=message,
            step=5,
            plain_english=message,
        )
        await session.screenshot("step05_waiting_for_human", step=5, company="", tag="human")
        started = time.monotonic()
        try:
            while time.monotonic() - started < timeout:
                await self.manager.checkpoint()
                if await session.is_dashboard():
                    return "dashboard"
                if await session.is_webapps_page():
                    return "webapps"
                if await session.is_limitless_login():
                    return "limitless"
                if self.manager.human_continue_event.is_set():
                    self.manager.human_continue_event.clear()
                    await asyncio.sleep(0.8)
                if not session.is_open:
                    raise BrowserClosed("The browser window was closed during sign-in.")
                await asyncio.sleep(1.0)
            raise LoginTimeout(
                "The DTDC sign-in was not completed in time. Finish it in the browser, then click "
                "'I finished logging in' or restart the run."
            )
        finally:
            await self.manager.end_human_wait()

    async def _has_access_button(self, session: BrowserSession) -> bool:
        try:
            loc, _ = await session.find(
                "click_access_dtdc",
                ["Access DTDC", "Access dtdc"],
                ["button:has-text('Access DTDC')", "a:has-text('Access DTDC')"],
                timeout_ms=1000,
            )
            return await loc.is_visible()
        except Exception:
            return False

    async def _already_logged_in(self) -> None:
        if not bool(self.manager.config.get("use_mock_site")):
            await self.session.wait_for_dashboard_ready(30.0)
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            task="Saved DTDC session is still valid",
            detail="Login and MFA skipped.",
            step=5,
            plain_english="The saved session is still valid, so there is no login step this time.",
        )
        await self.session.screenshot("step05_session_valid", step=5, company="", tag="valid")

    async def _mock_auto_sign_in(self) -> None:
        """Test-only convenience for the bundled mock; never used on DTDC."""
        session = self.session
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            task="Completing the local mock sign-in",
            detail="Test hook: mock_auto_login is enabled for the bundled local site only.",
            step=5,
            plain_english="This is the local demo login. On the real DTDC site, you would sign in yourself.",
        )
        try:
            await session.page.fill("#email", str(self.manager.config.get("mock_adfs_email", "demo@example.test")))
            # The local mock accepts this fixed demo value; no real credential is stored.
            await session.page.fill("#password", "demo-only")
            await session.page.fill("#mfa", "123456")
            await session.page.click("button[type='submit']")
            await session.settle(1500)
        except Exception:
            # Fall back to the human wait if the mock layout changed.
            await self._wait_for_human_login()

    async def _wait_for_human_login(self) -> None:
        session = self.session
        timeout = float(self.manager.config.get("timeouts_seconds", {}).get("manual_login", 600))
        request = {
            "kind": "login",
            "title": "Your turn to log in",
            "message": "Please log in with ADFS and complete MFA in the browser window.",
            "started_at": now_iso(),
            "timeout_seconds": timeout,
            "agent": self.id,
        }
        await self.manager.begin_human_wait(request)
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="waiting_human",
            task="Waiting for you to finish logging in",
            detail="ADFS and MFA are never automated. The office resumes when the dashboard appears.",
            step=5,
            plain_english="Gatekeeper is waiting for you to finish logging in. The office will continue automatically.",
        )
        await session.screenshot("step05_waiting_for_human", step=5, company="", tag="human")
        started = time.monotonic()
        try:
            while time.monotonic() - started < timeout:
                await self.manager.checkpoint()
                if await session.is_dashboard():
                    return
                if self.manager.human_continue_event.is_set():
                    self.manager.human_continue_event.clear()
                    await asyncio.sleep(0.8)
                    if await session.is_dashboard():
                        return
                if not session.is_open:
                    raise BrowserClosed("The browser window was closed while waiting for login.")
                await asyncio.sleep(1.0)
            raise LoginTimeout(
                f"The dashboard was not detected within {int(timeout)} seconds. "
                "Finish ADFS and MFA in the browser, then click 'I finished logging in'."
            )
        finally:
            await self.manager.end_human_wait()

    async def _finish_login(self) -> None:
        try:
            if not await self.session.wait_for_dashboard_ready(30.0):
                raise LoginTimeout("The dashboard loaded but its Tracking menu did not become ready.")
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="success",
                task="DTDC session is ready",
                detail="Dashboard detected.",
                step=5,
                plain_english="Login is complete. The office can now open Bulk Tracking.",
            )
            await self.session.screenshot("step05_dashboard_ready", step=5, company="", tag="ready")
            await self.manager.emit(
                type="handoff",
                from_agent=self.id,
                to_agent="desk_assistant",
                state="walking",
                task="Handing the logged-in session to the Desk Assistant",
                payload={},
                step=5,
                plain_english="The Gatekeeper is passing the open session to the Front Office.",
            )
        except BrowserClosed:
            raise
