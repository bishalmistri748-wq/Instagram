"""Priority download queue with a fixed worker pool, duplicate protection and per-user limits."""
from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass
from enum import Enum
from typing import Awaitable, Callable

from utils.logger import get_logger

log = get_logger(__name__)


class Reserve(Enum):
    OK = "ok"
    DUPLICATE = "duplicate"
    TOO_MANY = "too_many"


@dataclass
class Job:
    user_id: int
    key: str
    priority: int                      # 0 = premium/admin, 1 = free
    run: Callable[[], Awaitable[None]]


class DownloadQueue:
    def __init__(self, workers: int) -> None:
        self._worker_count = workers
        self._queue: asyncio.PriorityQueue[tuple[int, int, Job]] = asyncio.PriorityQueue()
        self._tasks: list[asyncio.Task[None]] = []
        self._seq = itertools.count()
        self._waiting: dict[int, int] = {}          # seq -> priority
        self._reserved: dict[int, set[str]] = {}    # user_id -> in-flight keys
        self._running = 0

    # ----- reservations (synchronous, therefore atomic in asyncio) --------
    def user_pending(self, user_id: int) -> int:
        return len(self._reserved.get(user_id, ()))

    def reserve(self, user_id: int, key: str, max_active: int) -> Reserve:
        keys = self._reserved.setdefault(user_id, set())
        if key in keys:
            return Reserve.DUPLICATE
        if len(keys) >= max_active:
            return Reserve.TOO_MANY
        keys.add(key)
        return Reserve.OK

    def release(self, user_id: int, key: str) -> None:
        keys = self._reserved.get(user_id)
        if keys is None:
            return
        keys.discard(key)
        if not keys:
            del self._reserved[user_id]

    # ----- queue ----------------------------------------------------------
    def _ahead(self, priority: int) -> int:
        return sum(1 for p in self._waiting.values() if p <= priority)

    def preview(self, priority: int) -> tuple[int, bool]:
        """Position a new job with this priority would get, and whether it would have to wait."""
        ahead = self._ahead(priority)
        return ahead + 1, ahead + self._running >= self._worker_count

    def enqueue(self, job: Job) -> None:
        """Queue a job whose (user, key) was reserved with reserve()."""
        seq = next(self._seq)
        self._waiting[seq] = job.priority
        self._queue.put_nowait((job.priority, seq, job))

    def start(self) -> None:
        if self._tasks:
            return
        self._tasks = [asyncio.create_task(self._worker(i), name=f"download-worker-{i}") for i in range(self._worker_count)]
        log.info("Download queue started with %d worker(s)", self._worker_count)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    async def _worker(self, number: int) -> None:
        while True:
            _, seq, job = await self._queue.get()
            self._waiting.pop(seq, None)
            self._running += 1
            try:
                await job.run()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Unhandled error in download job (worker %d)", number)
            finally:
                self._running -= 1
                self.release(job.user_id, job.key)
                self._queue.task_done()
