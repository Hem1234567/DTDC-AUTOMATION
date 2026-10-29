"""Throttled, privacy-safe live browser preview.

The latest thumbnail is kept in memory only. It is never written to disk: the
preview is a live observation, not a debug artifact. Explicit step screenshots
are separate and only saved by the agents.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, Optional

from .browser import BrowserSession
from .utils import ensure_dir, now_iso


class LivePreviewer:
    def __init__(self, manager, session: BrowserSession, output_dir: str | Path, interval_ms: int = 2000):
        self.manager = manager
        self.session = session
        # Kept for API compatibility with the run layout, but no preview image
        # is persisted there.
        self.output_dir = ensure_dir(output_dir)
        self.interval_ms = max(500, int(interval_ms or 2000))
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self.latest_png: Optional[bytes] = None
        self.latest: Dict[str, Any] = {
            "available": False,
            "private": False,
            "title": "",
            "host": "",
            "url": "",
            "updated_at": None,
        }

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="live-browser-preview")

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.session.is_open:
                    self.latest = {**self.latest, "available": False, "updated_at": now_iso()}
                else:
                    info = await self.session.page_info()
                    png = await self.session.preview_png()
                    if png:
                        self.latest_png = png
                        self.latest = {
                            "available": True,
                            "private": bool(info.get("private")),
                            "title": info.get("title") or "",
                            "host": info.get("host") or "",
                            "url": info.get("url") or "",
                            "updated_at": now_iso(),
                            "version": int(asyncio.get_running_loop().time() * 1000),
                        }
                        await self.manager.emit(
                            type="preview_updated",
                            task="Live browser preview updated",
                            payload={
                                "available": True,
                                "private": self.latest["private"],
                                "title": self.latest["title"],
                                "host": self.latest["host"],
                                "version": self.latest["version"],
                                "image_url": "/api/preview/latest",
                            },
                            plain_english="A fresh, privacy-safe thumbnail of the real browser is available.",
                        )
                    else:
                        self.latest = {**self.latest, "available": False, "updated_at": now_iso()}
            except asyncio.CancelledError:
                break
            except Exception:
                self.latest = {**self.latest, "available": False, "updated_at": now_iso()}
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval_ms / 1000)
            except asyncio.TimeoutError:
                pass

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=3)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
            self._task = None
        self.latest_png = None
