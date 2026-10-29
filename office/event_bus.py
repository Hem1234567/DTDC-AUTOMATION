"""Async event bus: WebSocket fan-out and the authoritative JSONL run log."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .models import Event
from .utils import ensure_dir, jsonl_append, jsonl_read


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue] = set()
        self._history: List[Dict[str, Any]] = []
        self._lock = asyncio.Lock()
        self._run_dir: Optional[Path] = None
        self._events_file: Optional[Path] = None
        self.run_id: str = ""

    def set_run(self, run_id: str, run_dir: Path) -> None:
        self.run_id = run_id
        self._run_dir = Path(run_dir)
        self._events_file = self._run_dir / "events.jsonl"
        self._history.clear()
        ensure_dir(self._run_dir)

    def clear(self) -> None:
        self._history.clear()
        self._run_dir = None
        self._events_file = None
        self.run_id = ""

    @property
    def events_file(self) -> Optional[str]:
        return str(self._events_file) if self._events_file else None

    async def publish(self, event: Event | Dict[str, Any]) -> Dict[str, Any]:
        payload = event.to_dict() if isinstance(event, Event) else dict(event)
        if not payload.get("run_id"):
            payload["run_id"] = self.run_id
        async with self._lock:
            self._history.append(payload)
            if len(self._history) > 5000:
                self._history = self._history[-4000:]
            if self._events_file:
                try:
                    jsonl_append(self._events_file, payload)
                except OSError:
                    # The UI must still receive events if the disk is unavailable.
                    pass
            dead: List[asyncio.Queue] = []
            for queue in list(self._subscribers):
                try:
                    queue.put_nowait(payload)
                except asyncio.QueueFull:
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        queue.put_nowait(payload)
                    except asyncio.QueueFull:
                        dead.append(queue)
                except Exception:
                    dead.append(queue)
            for queue in dead:
                self._subscribers.discard(queue)
        return payload

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1500)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def recent(self, limit: int = 200) -> List[Dict[str, Any]]:
        return self._history[-limit:]

    def history(self) -> List[Dict[str, Any]]:
        return list(self._history)

    def log_path_for(self, run_id: str) -> Optional[Path]:
        if self._run_dir and self.run_id == run_id:
            return self._run_dir / "events.jsonl"
        return None


class EventBusReader:
    """Read persisted event logs for history and replay."""

    @staticmethod
    def read_run(run_dir: Path, limit: int = 0) -> List[Dict[str, Any]]:
        rows = jsonl_read(Path(run_dir) / "events.jsonl")
        return rows[-limit:] if limit else rows


bus = EventBus()
