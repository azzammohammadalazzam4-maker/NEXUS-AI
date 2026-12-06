"""Asynchronous event bus.

Events are persisted in the database by the runtime as well; this bus only
handles live delivery to Server-Sent-Events subscribers.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._global: set[asyncio.Queue] = set()
        self._lock = asyncio.Lock()

    def subscribe(self, task_id: str | None = None, maxsize: int = 256) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        if task_id:
            self._subscribers[task_id].add(queue)
        else:
            self._global.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue, task_id: str | None = None) -> None:
        if task_id:
            self._subscribers[task_id].discard(queue)
        else:
            self._global.discard(queue)

    def publish(self, event: dict[str, Any], task_id: str | None = None) -> None:
        targets = list(self._global)
        if task_id:
            targets += list(self._subscribers.get(task_id, ()))
        for queue in targets:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:  # slow consumer: drop rather than block the runtime
                pass

    def subscriber_count(self, task_id: str | None = None) -> int:
        if task_id:
            return len(self._subscribers.get(task_id, ()))
        return len(self._global)
