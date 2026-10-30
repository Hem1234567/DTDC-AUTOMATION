"""Playwright session, privacy-safe screenshots and selector discovery."""
from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from playwright.async_api import BrowserContext, Locator, Page, Playwright, TimeoutError as PWTimeoutError, async_playwright

from .config import load_selectors, learn_selector
from .utils import ensure_dir, sanitize_filename, timestamp_for_screenshot


class BrowserError(Exception):
    pass


class BrowserClosed(BrowserError):
    pass


class SessionExpired(BrowserError):
    pass


class SelectorNotFound(BrowserError):
    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step = step


class DownloadTimeout(BrowserError):
    pass


class LocalDownload:
    """A completed file found in Chromium's downloads directory.

    Some Flutter/Chromium combinations fire a download event that is canceled
    while the completed bytes are already in the browser download directory.
    This small adapter lets the Courier save those bytes through the same path.
    """

    def __init__(self, path: Path, suggested_filename: str):
        self.path = path
        self.suggested_filename = suggested_filename

    async def save_as(self, destination: str | Path) -> None:
        await asyncio.to_thread(shutil.copy2, str(self.path), str(destination))


def _sniff_download_suffix(path: Path) -> str:
    try:
        with open(path, "rb") as handle:
            head = handle.read(4096)
    except Exception:
        return ""
    if head.startswith(b"PK\x03\x04"):
        return ".xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return ".xls"
    if head and b"\x00" not in head[:512]:
        text = head.decode("utf-8", errors="ignore")
        if "," in text or "\t" in text or "\n" in text:
            return ".csv"
    return ""


class BrowserSession:
    def __init__(self, config: Dict[str, Any], run_dir: str | Path, screenshot_dir: str | Path):
        self.config = config
        self.run_dir = Path(run_dir)
        self.screenshot_dir = ensure_dir(screenshot_dir)
        profile = Path(str(config.get("browser_profile_dir", "browser_profile")))
        if not profile.is_absolute():
            profile = Path(__file__).resolve().parent.parent / profile
        self.profile_dir = profile
        self.headless = bool(config.get("headless", False))
        self.timeouts = config.get("timeouts_seconds", {})
        self._pw: Optional[Playwright] = None
        self.context: Optional[BrowserContext] = None
        self._active_page: Optional[Page] = None
        self._registered_pages: set = set()
        self.download_queue: asyncio.Queue = asyncio.Queue()
        self.downloads: List[Dict[str, Any]] = []
        self.screenshots: List[str] = []
        self.logs: List[str] = []
        self._operation_lock = asyncio.Lock()
        self._flutter_semantics_urls: set[str] = set()
        self.downloads_path = Path(__file__).resolve().parent.parent / "tmp" / "playwright"
        self._download_sizes: Dict[Path, int] = {}

    @property
    def page(self) -> Page:
        if self._active_page is None or self._active_page.is_closed():
            if self.context:
                open_pages = [p for p in self.context.pages if not p.is_closed()]
                if open_pages:
                    self._active_page = open_pages[-1]
                    return self._active_page
            raise BrowserClosed("The browser window was closed.")
        return self._active_page

    @property
    def is_open(self) -> bool:
        try:
            return self.context is not None and self._active_page is not None and not self._active_page.is_closed()
        except Exception:
            return False

    async def start(self) -> None:
        ensure_dir(self.profile_dir)
        tmp_dir = Path(__file__).resolve().parent.parent / "tmp" / "playwright"
        ensure_dir(tmp_dir)
        self.downloads_path = tmp_dir
        # Start each run with an empty download directory. This prevents a
        # completed file from a previous company being mistaken for the next
        # company's report.
        try:
            for old in tmp_dir.iterdir():
                if old.is_file():
                    old.unlink(missing_ok=True)
        except Exception:
            pass
        self._download_sizes.clear()
        try:
            self._pw = await async_playwright().start()
            self.context = await self._pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=self.headless,
                viewport={"width": 1440, "height": 900},
                accept_downloads=True,
                downloads_path=str(tmp_dir),
                locale="en-IN",
                timezone_id="Asia/Kolkata",
                args=[
                    "--disable-notifications",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-networking",
                    "--disable-component-update",
                    "--disable-sync",
                    "--metrics-recording-only",
                    "--disable-features=Translate,OptimizationHints,MediaRouter",
                ],
            )
        except Exception as exc:
            if self._pw:
                try:
                    await self._pw.stop()
                except Exception:
                    pass
            self._pw = None
            raise BrowserError(
                "Could not open the local browser. If another run is using the profile, "
                f"close it and try again. Details: {exc}"
            ) from exc
        action_ms = float(self.timeouts.get("action", 20)) * 1000
        nav_ms = float(self.timeouts.get("navigation", 60)) * 1000
        self.context.set_default_timeout(action_ms)
        self.context.set_default_navigation_timeout(nav_ms)
        self.context.on("page", self._on_page)
        pages = [p for p in self.context.pages if not p.is_closed()]
        self._active_page = pages[-1] if pages else await self.context.new_page()
        await self._register_page(self._active_page)

    def _on_page(self, page: Page) -> None:
        self._active_page = page
        # Attach synchronously so a download fired immediately by a popup is
        # not missed while the async registration task is queued.
        try:
            if id(page) not in self._registered_pages:
                self._registered_pages.add(id(page))
                page.on("download", lambda download: self._on_download(download))
                page.on("dialog", lambda dialog: asyncio.create_task(self._dismiss_dialog(dialog)))
        except Exception:
            pass
        asyncio.create_task(self._register_page(page))

    async def _register_page(self, page: Page) -> None:
        if id(page) in self._registered_pages:
            return
        self._registered_pages.add(id(page))
        try:
            page.on("download", lambda download: self._on_download(download))
            page.on("dialog", lambda dialog: asyncio.create_task(self._dismiss_dialog(dialog)))
        except Exception:
            pass

    def _on_download(self, download) -> None:
        try:
            self.download_queue.put_nowait(download)
        except asyncio.QueueFull:
            pass

    def drain_downloads(self) -> int:
        """Discard stale download events before a new company starts."""
        count = 0
        while True:
            try:
                self.download_queue.get_nowait()
                count += 1
            except asyncio.QueueEmpty:
                break
        return count

    def clean_downloads(self) -> int:
        """Remove completed files from the previous company's download area."""
        removed = 0
        try:
            if self.downloads_path.exists():
                for path in self.downloads_path.iterdir():
                    if path.is_file():
                        try:
                            path.unlink()
                            removed += 1
                        except Exception:
                            pass
        except Exception:
            pass
        self._download_sizes.clear()
        return removed

    async def _dismiss_dialog(self, dialog) -> None:
        # Native alerts are not content modals; accept them so the run can continue.
        try:
            self.logs.append(f"Dismissed native {dialog.type} dialog: {dialog.message[:120]}")
            await dialog.accept()
        except Exception:
            pass

    @staticmethod
    def _font(size: int = 18):
        try:
            return ImageFont.truetype("segoeui.ttf", size)
        except Exception:
            return ImageFont.load_default()

    def _privacy_image(self, image: Image.Image, message: str = "Login page hidden for privacy") -> Image.Image:
        blurred = image.filter(ImageFilter.GaussianBlur(22))
        draw = ImageDraw.Draw(blurred)
        width, height = blurred.size
        box_h = min(96, int(height * 0.18))
        top = (height - box_h) // 2
        draw.rounded_rectangle(
            (int(width * 0.14), top, int(width * 0.86), top + box_h),
            radius=18,
            fill=(250, 249, 245),
            outline=(217, 119, 87),
            width=2,
        )
        text = message
        font = self._font(max(14, min(26, width // 42)))
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(((width - tw) / 2, top + (box_h - th) / 2 - 3), text, fill=(140, 70, 50), font=font)
        return blurred

    async def enable_flutter_semantics(self) -> bool:
        """Expose Flutter Web canvas controls as accessible DOM nodes.

        Limitless is a FlutterFlow application: its buttons are painted on a
        canvas and only become locatable after the built-in accessibility
        placeholder is activated. This is the same switch a keyboard/screen
        reader user triggers; it does not alter business data.
        """
        if not self.is_open:
            return False
        page = self.page
        url = page.url or ""
        try:
            if await page.locator("flt-semantics").count() > 2:
                self._flutter_semantics_urls.add(url)
                return True
            host = (urlparse(url).hostname or "").lower()
            if host.startswith("limitless."):
                # The Flutter bundle can take several seconds to paint after the
                # URL changes. Do not fail or start clicking on the page before
                # the canvas and its accessibility switch exist.
                for _ in range(24):
                    if await page.locator("flt-glass-pane").count():
                        break
                    await page.wait_for_timeout(450)
            if not await page.locator("flt-glass-pane").count():
                return False
            for _ in range(16):
                try:
                    await page.evaluate(
                        "() => document.querySelector('flt-semantics-placeholder')?.click()"
                    )
                except Exception:
                    pass
                await page.wait_for_timeout(450)
                if await page.locator("flt-semantics[role=button]").count() > 0:
                    self._flutter_semantics_urls.add(url)
                    await page.wait_for_timeout(250)
                    return True
        except BrowserClosed:
            raise
        except Exception:
            return False
        return False

    async def is_hysecure_signin(self) -> bool:
        try:
            page = self.page
            for frame in page.frames:
                if "loginpage.htm" in (frame.url or "").lower():
                    try:
                        if await frame.locator("#uname:visible").count():
                            return True
                    except Exception:
                        pass
            return False
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def is_webapps_page(self) -> bool:
        try:
            page = self.page
            for frame in page.frames:
                if "apptab.html" in (frame.url or "").lower():
                    return True
                try:
                    body = await frame.locator("body").inner_text(timeout=800)
                    if "WEB APPLICATIONS" in body.upper() and "Limitless" in body:
                        return True
                except Exception:
                    continue
        except BrowserClosed:
            raise
        except Exception:
            return False
        return False

    async def has_session_expired(self) -> bool:
        """Detect HySecure's one-session/expired-session page."""
        try:
            page = self.page
            for frame in page.frames:
                try:
                    body = await frame.locator("body").inner_text(timeout=700)
                except Exception:
                    continue
                lowered = body.lower()
                if "session has expired" in lowered or "logged in from another client" in lowered:
                    return True
            return False
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def dismiss_session_expired(self) -> bool:
        page = self.page
        for label in ("OK", "Ok", "Okay"):
            try:
                loc = page.get_by_role("button", name=label, exact=True)
                if await loc.count() and await loc.first.is_visible():
                    await loc.first.click(timeout=3000)
                    await self.settle(1200)
                    return True
            except Exception:
                continue
        for frame in page.frames:
            try:
                loc = frame.get_by_text("OK", exact=True)
                if await loc.count() and await loc.first.is_visible():
                    await loc.first.click(timeout=3000)
                    await self.settle(1200)
                    return True
            except Exception:
                continue
        return False

    async def is_limitless_login(self) -> bool:
        try:
            page = self.page
            url = (page.url or "").lower()
            host = (urlparse(page.url).hostname or "").lower()
            path = urlparse(page.url).path or "/"
            if not (host == "limitless.workspace.dtdc.com" or host.startswith("limitless.")):
                return False
            if path not in ("", "/"):
                return False
            await self.enable_flutter_semantics()
            try:
                if await page.get_by_text("Login with ADFS", exact=False).count():
                    return True
                if await page.get_by_text(re.compile(r"Welcome to the Limitless Platform", re.I)).count():
                    return True
            except Exception:
                pass
            return False
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def is_limitless_root(self) -> bool:
        try:
            page = self.page
            host = (urlparse(page.url).hostname or "").lower()
            path = urlparse(page.url).path or "/"
            return host.startswith("limitless.") and path in ("", "/")
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def is_adfs_login(self) -> bool:
        try:
            page = self.page
            if "adfs" not in (page.url or "").lower():
                return False
            for frame in page.frames:
                try:
                    if await frame.locator("#userNameInput:visible").count():
                        return True
                except Exception:
                    continue
            return False
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def is_login_page(self) -> bool:
        try:
            page = self.page
            url = (page.url or "").lower()
            if any(token in url for token in ("adfs", "login.microsoftonline", "/login", "signin")):
                return True
            host = (urlparse(page.url).hostname or "").lower()
            if host.startswith("limitless.") and (urlparse(page.url).path or "/") in ("", "/"):
                return True
            if await self.is_hysecure_signin():
                return True
            for frame in page.frames:
                try:
                    count = await frame.locator("input[type='password']:visible").count()
                    if count:
                        return True
                except Exception:
                    continue
        except BrowserClosed:
            raise
        except Exception:
            return False
        return False

    async def wait_for_dashboard_ready(self, timeout_s: float = 30.0) -> bool:
        """Wait until the Flutter dashboard has usable sidebar controls."""
        try:
            page = self.page
            host = (urlparse(page.url).hostname or "").lower()
            if not host.startswith("limitless."):
                return await self.is_dashboard()
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                try:
                    if await page.locator("flt-glass-pane").count():
                        await self.enable_flutter_semantics()
                        tracking = page.get_by_role("button", name="Tracking", exact=True)
                        if await tracking.count() and await tracking.first.is_visible():
                            return True
                except Exception:
                    pass
                await asyncio.sleep(0.5)
            return await self.is_dashboard()
        except BrowserClosed:
            raise
        except Exception:
            return False

    async def is_dashboard(self) -> bool:
        try:
            page = self.page
            if await self.is_login_page():
                return False
            # The HySecure Web Applications page also has an app card named
            # "Tracking". It is not the Limitless dashboard and must never be
            # treated as one.
            if await self.is_webapps_page():
                return False
            url = (page.url or "").lower()
            parsed = urlparse(page.url)
            host = (parsed.hostname or "").lower()
            path = parsed.path or "/"
            # Only the Limitless app is the automation dashboard. HySecure
            # (workspace.dtdc.com) and every other dtdc.com subdomain are never
            # the dashboard, even if a page happens to contain the word
            # "Tracking". This prevents clicking the public tracking app.
            if host.endswith("dtdc.com") and not host.startswith("limitless."):
                return False
            if host.startswith("limitless."):
                return path not in ("", "/")
            is_local = host in ("127.0.0.1", "localhost", "::1") or "mock" in url
            if is_local and ("/dashboard" in url or "/bulktracking" in url):
                return True
            if not is_local and host:
                # Non-DTDC custom portals may still expose a dashboard.
                return False
            await self.enable_flutter_semantics()
            for frame in page.frames:
                try:
                    for text in ("Tracking", "Bulk Tracking"):
                        loc = frame.get_by_text(text, exact=True)
                        if await loc.count():
                            for i in range(min(3, await loc.count())):
                                if await loc.nth(i).is_visible():
                                    return True
                except Exception:
                    continue
        except BrowserClosed:
            raise
        except Exception:
            return False
        return False

    async def navigate(self, url: str) -> None:
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=float(self.timeouts.get("navigation", 60)) * 1000)
            await self.settle()
        except PWTimeoutError:
            # A slow dashboard can still be usable; the caller checks indicators.
            pass
        except Exception as exc:
            raise BrowserError(f"Could not open {url}: {exc}") from exc

    async def settle(self, timeout_ms: int = 2500) -> None:
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
            await self.page.wait_for_timeout(250)
        except Exception:
            pass

    async def _locator_candidates(self, step: str, text_candidates: List[str], css_candidates: List[str]) -> List[Tuple[Locator, Dict[str, str]]]:
        out: List[Tuple[Locator, Dict[str, str]]] = []
        page = self.page
        frames = [page] + [f for f in page.frames if f != page.main_frame]
        selectors = load_selectors()
        learned = selectors.get("learned", {}).get(step)
        if learned:
            kind = learned.get("kind", "css")
            selector = learned.get("selector", "")
            role = learned.get("role")
            if selector:
                for frame in frames:
                    try:
                        if kind == "text" and role == "button":
                            loc = frame.get_by_role("button", name=selector, exact=False).first
                        elif kind == "text" and role == "link":
                            loc = frame.get_by_role("link", name=selector, exact=False).first
                        elif kind == "text":
                            loc = frame.get_by_text(selector, exact=False).first
                        else:
                            loc = frame.locator(selector).first
                        out.append((loc, {"kind": kind, "selector": selector, "role": role, "source": "learned"}))
                    except Exception:
                        continue
        step_cfg = selectors.get("steps", {}).get(step, {})
        texts = list(dict.fromkeys([*(step_cfg.get("text") or []), *text_candidates]))
        csses = list(dict.fromkeys([*(step_cfg.get("css") or []), *css_candidates]))
        for frame in frames:
            for text in texts:
                try:
                    out.append((frame.get_by_role("button", name=text, exact=False).first, {"kind": "text", "selector": text, "role": "button", "source": "discovered"}))
                    out.append((frame.get_by_role("link", name=text, exact=False).first, {"kind": "text", "selector": text, "role": "link", "source": "discovered"}))
                    out.append((frame.get_by_text(text, exact=False).first, {"kind": "text", "selector": text, "source": "discovered"}))
                except Exception:
                    continue
            for css in csses:
                try:
                    out.append((frame.locator(css).first, {"kind": "css", "selector": css, "source": "discovered"}))
                except Exception:
                    continue
        return out

    async def find(
        self,
        step: str,
        text_candidates: Optional[List[str]] = None,
        css_candidates: Optional[List[str]] = None,
        timeout_ms: Optional[int] = None,
        require_visible: bool = True,
    ) -> Tuple[Locator, Dict[str, str]]:
        text_candidates = text_candidates or []
        css_candidates = css_candidates or []
        await self.enable_flutter_semantics()
        budget = timeout_ms if timeout_ms is not None else 4000
        deadline = time.monotonic() + budget / 1000
        candidates = await self._locator_candidates(step, text_candidates, css_candidates)
        if not candidates:
            raise SelectorNotFound(step, f"No candidates are configured for '{step}'.")
        while time.monotonic() < deadline:
            for loc, meta in candidates:
                try:
                    if not require_visible:
                        return loc, meta
                    if await loc.is_visible(timeout=250):
                        return loc, meta
                except Exception:
                    continue
            await asyncio.sleep(0.2)
        readable = ", ".join(dict.fromkeys(c[1]["selector"] for c in candidates[:14]))
        raise SelectorNotFound(
            step,
            f"Could not find the '{step}' element. Tried: {readable}",
        )

    async def click_step(
        self,
        step: str,
        text_candidates: Optional[List[str]] = None,
        css_candidates: Optional[List[str]] = None,
        timeout_ms: Optional[int] = None,
        learn: bool = True,
    ) -> Dict[str, str]:
        loc, meta = await self.find(step, text_candidates, css_candidates, timeout_ms)
        try:
            await loc.scroll_into_view_if_needed(timeout=1500)
        except Exception:
            pass
        try:
            await loc.click(timeout=float(self.timeouts.get("action", 20)) * 1000)
        except Exception as exc:
            raise SelectorNotFound(step, f"The '{step}' element was found but could not be clicked: {exc}") from exc
        if learn and meta.get("kind") in ("css", "text") and meta.get("selector"):
            try:
                learn_selector(step, meta["selector"], meta["kind"], meta.get("role"))
            except Exception:
                pass
        await self.settle()
        self._active_page = self._latest_page()
        return meta

    def _latest_page(self) -> Page:
        candidates = [p for p in (self.context.pages if self.context else []) if not p.is_closed()]
        if not candidates:
            raise BrowserClosed("The browser window was closed.")
        return candidates[-1]

    async def click_flutter_ok(self, timeout_s: float = 2.0) -> bool:
        """Dismiss the small Flutter confirmation dialog used after upload."""
        page = self.page
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for label in ("Ok", "OK", "Okay"):
                try:
                    loc = page.get_by_role("button", name=label, exact=True)
                    if await loc.count() and await loc.first.is_visible():
                        await loc.first.click(timeout=3000)
                        await self.settle(500)
                        return True
                except Exception:
                    continue
            await asyncio.sleep(0.2)
        return False

    async def confirm_flutter_success(self, timeout_s: float = 8.0) -> bool:
        """Dismiss the real Bulk Tracking "Success! File Download Complete!" dialog.

        The real Limitless page keeps that modal open after generating the
        report. Leaving it open prevents the download handoff from completing.
        """
        page = self.page
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                body = (await page.locator("body").inner_text(timeout=700)).lower()
            except Exception:
                body = ""
            if "file download complete" in body or "download complete" in body or "success!" in body:
                for label in ("Okay", "Ok", "OK"):
                    try:
                        loc = page.get_by_role("button", name=label, exact=True)
                        if await loc.count() and await loc.first.is_visible():
                            await loc.first.click(timeout=3000)
                            await self.settle(700)
                            self.logs.append("Dismissed the DTDC download-complete dialog.")
                            return True
                    except Exception:
                        continue
            await asyncio.sleep(0.25)
        return False

    async def choose_upload_file(self, path: str | Path, button_texts: Optional[List[str]] = None) -> bool:
        """Set a file on a classic input or on Flutter's native file chooser.

        The real DTDC Bulk Tracking page (Flutter/Limitless) uses
        ``input[name='consg_number']`` for the file field. That is tried
        first, then the generic ``input[type='file']`` locator, and finally
        the Flutter file-chooser dialog triggered by a visible button.
        """
        path = str(path)
        page = self.page
        # 1. Real DTDC Bulk page: named consg_number input
        for frame in page.frames:
            for selector in (
                "input[name='consg_number']",
                "input[name='consignment']",
                "input[name='file']",
            ):
                try:
                    loc = frame.locator(selector).first
                    if await loc.count():
                        await loc.set_input_files(path)
                        await self.settle(650)
                        return True
                except Exception:
                    continue
        # 2. Generic file input
        for frame in page.frames:
            try:
                loc = frame.locator("input[type='file']").first
                if await loc.count():
                    await loc.set_input_files(path)
                    await self.settle(650)
                    return True
            except Exception:
                continue
        texts = button_texts or ["Choose File", "Choose file", "Upload File", "Browse"]
        try:
            async with page.expect_file_chooser(timeout=15000) as chooser_info:
                await self.click_step("upload_input", texts, [], timeout_ms=5000)
            chooser = await chooser_info.value
            await chooser.set_files(path)
            await self.settle(800)
            return True
        except Exception as exc:
            raise SelectorNotFound(
                "upload_input", f"Could not open the file chooser for {Path(path).name}: {exc}"
            ) from exc

    async def click_flutter_radio(self, label: str, timeout_ms: int = 8000) -> bool:
        """Select a Flutter radio by clicking the control beside its text label.

        Flutter exposes the text and the 40x40 hit target as separate semantics
        nodes. The selected state is not represented by aria-checked, so the
        actual pixel is sampled to verify the change.
        """
        await self.enable_flutter_semantics()
        page = self.page
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            try:
                text_loc = page.get_by_text(label, exact=True).first
                if not await text_loc.count() or not await text_loc.is_visible():
                    await asyncio.sleep(0.25)
                    continue
                box = await text_loc.bounding_box()
                if not box:
                    await asyncio.sleep(0.25)
                    continue
                target_x = box["x"] - 20
                target_y = box["y"] + box["height"] / 2
                buttons = page.locator("flt-semantics[role='button']")
                chosen = None
                for i in range(await buttons.count()):
                    candidate = buttons.nth(i)
                    try:
                        if ((await candidate.inner_text(timeout=150) or "").strip()):
                            continue
                        cbox = await candidate.bounding_box()
                    except Exception:
                        continue
                    if not cbox:
                        continue
                    cx = cbox["x"] + cbox["width"] / 2
                    cy = cbox["y"] + cbox["height"] / 2
                    if abs(cx - target_x) <= 8 and abs(cy - target_y) <= 8:
                        chosen = candidate
                        break
                if chosen is None:
                    return False
                await chosen.click(timeout=4000)
                await page.wait_for_timeout(650)
                shot = await page.screenshot()
                try:
                    from PIL import Image as _Image
                    image = _Image.open(io.BytesIO(shot)).convert("RGB")
                    px = image.getpixel((int(target_x), int(target_y)))
                    # Selected radio centre is the app's cyan/blue.
                    if px[2] > 170 and px[0] < 80 and px[1] > 90:
                        return True
                except Exception:
                    pass
                # One retry by clicking the label itself for custom widgets.
                try:
                    await text_loc.click(timeout=3000)
                except Exception:
                    pass
            except Exception:
                await asyncio.sleep(0.25)
        return False

    async def click_optional_modal(self, timeout_s: float = 6.0) -> bool:
        """Click OK only inside a visible modal/dialog."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            page = self.page
            for frame in page.frames:
                try:
                    dialogs = frame.locator(
                        "[role='dialog'], dialog[open], [aria-modal='true'], "
                        ".modal.show, .modal.in, .MuiDialog-root, .ant-modal-wrap, .modal"
                    )
                    count = await dialogs.count()
                except Exception:
                    continue
                for i in range(count):
                    dialog = dialogs.nth(i)
                    try:
                        if not await dialog.is_visible():
                            continue
                    except Exception:
                        continue
                    for label in ("OK", "Ok", "Okay"):
                        try:
                            button = dialog.get_by_role("button", name=label, exact=True)
                            if not (await button.count()):
                                button = dialog.locator(f"button:has-text('{label}')")
                            if await button.count() and await button.first.is_visible():
                                await button.first.click(timeout=3000)
                                await self.settle(1200)
                                self.logs.append("Optional modal detected and dismissed with OK.")
                                return True
                        except Exception:
                            continue
            await asyncio.sleep(0.25)
        return False

    async def screenshot(self, name: str, step: int = 0, company: str = "", tag: str = "") -> Optional[str]:
        if not self.is_open:
            return None
        filename = name or timestamp_for_screenshot(step, company, tag)
        if not filename.lower().endswith(".png"):
            filename += ".png"
        path = self.screenshot_dir / sanitize_filename(Path(filename).stem, suffix=".png")
        try:
            data = await self.page.screenshot(full_page=False, type="png")
        except Exception:
            return None
        try:
            image = Image.open(io.BytesIO(data)).convert("RGB")
            if await self.is_login_page():
                image = self._privacy_image(image)
            image.save(path, "PNG")
            self.screenshots.append(str(path))
            return str(path)
        except Exception:
            try:
                path.write_bytes(data)
                self.screenshots.append(str(path))
                return str(path)
            except Exception:
                return None

    async def preview_png(self) -> Optional[bytes]:
        if not self.is_open:
            return None
        try:
            data = await self.page.screenshot(full_page=False, type="png")
        except Exception:
            return None
        try:
            image = Image.open(io.BytesIO(data)).convert("RGB")
            if await self.is_login_page():
                image = self._privacy_image(image)
            # Throttled preview quality and size: the UI is a small card.
            image.thumbnail((960, 600))
            out = io.BytesIO()
            image.save(out, "PNG", optimize=True)
            return out.getvalue()
        except Exception:
            return data

    async def page_info(self) -> Dict[str, Any]:
        try:
            page = self.page
            url = page.url or ""
            parsed = urlparse(url)
            return {
                "url": url,
                "host": parsed.netloc,
                "title": await page.title(),
                "private": await self.is_login_page(),
            }
        except Exception:
            return {"url": "", "host": "", "title": "", "private": False}

    def _completed_download_from_disk(self, baseline: set[str], since_wall: float) -> Optional[LocalDownload]:
        """Recover a finished file if Chromium never surfaced a download event."""
        try:
            if not self.downloads_path.exists():
                return None
            for path in sorted(self.downloads_path.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if not path.is_file() or path.name in baseline:
                    continue
                suffix = path.suffix.lower()
                if suffix in (".crdownload", ".tmp", ".partial"):
                    continue
                try:
                    stat = path.stat()
                except Exception:
                    continue
                if stat.st_size < 512 or stat.st_mtime < since_wall - 3:
                    continue
                previous = self._download_sizes.get(path)
                self._download_sizes[path] = stat.st_size
                if previous != stat.st_size:
                    # Still being written; check again on the next pass.
                    continue
                if not suffix:
                    sniffed = _sniff_download_suffix(path)
                    if not sniffed:
                        continue
                    suggested = path.name + sniffed
                elif suffix in (".xlsx", ".xls", ".csv", ".txt", ".tsv"):
                    suggested = path.name
                else:
                    continue
                self.logs.append(f"Recovered completed download from disk: {path.name}")
                return LocalDownload(path, suggested)
        except Exception:
            return None
        return None

    async def wait_for_download(
        self,
        timeout_s: Optional[float] = None,
        on_wait: Optional[Callable[[str], Awaitable[None]]] = None,
    ):
        timeout = float(timeout_s if timeout_s is not None else self.timeouts.get("download", 300))
        started = time.monotonic()
        since_wall = time.time()
        last_success_check = 0.0
        try:
            baseline = {p.name for p in self.downloads_path.iterdir() if p.is_file()}
        except Exception:
            baseline = set()
        self._download_sizes.clear()
        while time.monotonic() - started < timeout:
            if not self.is_open:
                raise BrowserClosed("The browser window was closed while waiting for the download.")
            try:
                download = await asyncio.wait_for(self.download_queue.get(), timeout=1.0)
                # The success dialog may still be open even when Chromium has
                # surfaced the download object. Close it before saving.
                try:
                    await self.confirm_flutter_success(timeout_s=1.0)
                except Exception:
                    pass
                return download
            except asyncio.TimeoutError:
                pass
            local = self._completed_download_from_disk(baseline, since_wall)
            if local is not None:
                return local
            try:
                if await self.is_login_page():
                    raise SessionExpired("The DTDC session expired while waiting for the download.")
                if on_wait:
                    try:
                        body = (await self.page.locator("body").inner_text(timeout=1500)).lower()
                        state = "processing" if ("processing" in body or "generating" in body) else "waiting"
                        await on_wait(state)
                    except Exception:
                        pass
                # The real Bulk Tracking page shows "Success! File Download
                # Complete!" with an Okay button after preparing the report.
                # Never click Download Report again while that dialog is open:
                # a second click cancels the in-flight download.
                if time.monotonic() - last_success_check > 2.0:
                    last_success_check = time.monotonic()
                    await self.confirm_flutter_success(timeout_s=0.15)
            except SessionExpired:
                raise
            except BrowserClosed:
                raise
            except Exception:
                continue
        raise DownloadTimeout(f"No download arrived within {int(timeout)} seconds.")

    async def save_download(self, download, destination_without_extension: Path) -> Path:
        suggested = download.suggested_filename or "download.xlsx"
        suffix = Path(suggested).suffix.lower()
        if suffix in (".crdownload", ".tmp", ".partial") or not suffix:
            suffix = ".xlsx"
        dest = destination_without_extension.with_suffix(suffix)
        dest.parent.mkdir(parents=True, exist_ok=True)
        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                await download.save_as(str(dest))
                if not dest.exists() or dest.stat().st_size == 0:
                    raise RuntimeError("The downloaded file was empty.")
                detected = _sniff_download_suffix(dest)
                if detected and detected != dest.suffix.lower():
                    renamed = dest.with_suffix(detected)
                    if renamed.exists():
                        renamed.unlink()
                    dest.replace(renamed)
                    dest = renamed
                self.downloads.append({"suggested": suggested, "path": str(dest)})
                self.logs.append(f"Saved download to {dest} ({dest.stat().st_size} bytes)")
                return dest
            except Exception as exc:
                last_error = exc
                if attempt == 0 and "cancel" in str(exc).lower():
                    # A success dialog/re-render can briefly cancel the first
                    # save attempt; let the browser settle, then retry once.
                    await asyncio.sleep(1.5)
                    continue
                break
        # Some Chromium builds complete the file in downloads_path even when
        # save_as races with the page. Recover the newest completed file.
        try:
            candidates = []
            if download.suggested_filename:
                exact = self.downloads_path / download.suggested_filename
                if exact.exists() and exact.stat().st_size:
                    candidates.append(exact)
            if self.downloads_path.exists():
                for path in self.downloads_path.iterdir():
                    if not path.is_file() or path.suffix.lower() in (".crdownload", ".tmp", ".partial"):
                        continue
                    try:
                        stat = path.stat()
                    except Exception:
                        continue
                    if stat.st_size > 512 and stat.st_mtime > time.time() - 900:
                        candidates.append(path)
            for local in sorted(set(candidates), key=lambda p: p.stat().st_mtime, reverse=True):
                detected = _sniff_download_suffix(local) or local.suffix.lower() or ".xlsx"
                if detected not in (".xlsx", ".xls", ".csv", ".txt", ".tsv"):
                    continue
                recovered = destination_without_extension.with_suffix(detected)
                if recovered.exists():
                    recovered.unlink()
                await asyncio.to_thread(shutil.copy2, str(local), str(recovered))
                self.downloads.append({"suggested": local.name, "path": str(recovered), "recovered": True})
                self.logs.append(f"Recovered completed download {local.name} -> {recovered}")
                return recovered
        except Exception:
            pass
        raise RuntimeError(f"Could not save {suggested}: {last_error}") from last_error

    async def close(self) -> None:
        try:
            if self.context:
                await self.context.close()
        except Exception:
            pass
        try:
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self.context = None
        self._pw = None
        self._active_page = None
