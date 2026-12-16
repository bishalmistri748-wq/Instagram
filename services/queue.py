"""
services/queue.py — Bounds concurrent downloads and blocks duplicate
in-flight requests (same user + same URL at the same time, or a user
spamming the button before their previous job finished).
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from config import config


class DownloadQueue:
    def __init__(self, max_concurrent: int):
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._in_flight: set[tuple[int, str]] = set()
        self._lock = asyncio.Lock()

    async def try_start(self, user_id: int, url: str) -> bool:
        """Returns False if this exact (user, url) job is already running."""
        async with self._lock:
            key = (user_id, url)
            if key in self._in_flight:
                return False
            self._in_flight.add(key)
            return True

    async def finish(self, user_id: int, url: str) -> None:
        async with self._lock:
            self._in_flight.discard((user_id, url))

    @asynccontextmanager
    async def slot(self):
        """Bounds total concurrent downloads across all users."""
        await self._semaphore.acquire()
        try:
            yield
        finally:
            self._semaphore.release()

    def active_count(self) -> int:
        return len(self._in_flight)


download_queue = DownloadQueue(config.max_concurrent_downloads)
