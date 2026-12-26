"""Thread-safe Server-Sent Events (SSE) broker for live run telemetry."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from typing import Any, Deque, Dict, List

from .db import utc_now_iso


class EventBus:
    """Pub/sub broker bridging worker threads (LangGraph/Playwright) to FastAPI SSE."""

    def __init__(self, history_size: int = 300) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._history: Dict[str, Deque[Dict[str, Any]]] = {}
        self._history_size = history_size

    def subscribe(self, run_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subscribers.setdefault(run_id, []).append((loop, q))
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id, [])
            self._subscribers[run_id] = [(lp, sq) for (lp, sq) in subs if sq is not q]

    def history(self, run_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._history.get(run_id, ()))

    def emit(self, run_id: str, event: str, data: Dict[str, Any]) -> None:
        envelope = {
            "event": event,
            "data": {**data, "ts": utc_now_iso()},
        }
        with self._lock:
            hist = self._history.setdefault(run_id, deque(maxlen=self._history_size))
            hist.append(envelope)
            subs = list(self._subscribers.get(run_id, []))
            global_subs = list(self._subscribers.get("*", []))

        for lp, q in subs + global_subs:
            try:
                lp.call_soon_threadsafe(_safe_put, q, envelope)
            except RuntimeError:
                pass


def _safe_put(q: asyncio.Queue, item: Dict[str, Any]) -> None:
    try:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        q.put_nowait(item)
    except Exception:
        pass


def format_sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


event_bus = EventBus()
