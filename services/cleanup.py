"""Temporary directory management and periodic cleanup."""
from __future__ import annotations

import asyncio
import shutil
import time
import uuid
from pathlib import Path

from utils.logger import get_logger

log = get_logger(__name__)


class TempManager:
    def __init__(self, root: Path, ttl_seconds: int) -> None:
        self.root = root
        self._ttl = ttl_seconds

    def prepare(self) -> None:
        """Create the root and wipe leftovers from a previous run."""
        self.root.mkdir(parents=True, exist_ok=True)
        for child in self.root.iterdir():
            self._delete(child)

    def new_job_dir(self, user_id: int) -> Path:
        path = self.root / f"{user_id}_{uuid.uuid4().hex[:12]}"
        path.mkdir(parents=True, exist_ok=False)
        return path

    async def remove(self, path: Path) -> None:
        await asyncio.to_thread(self._delete, path)

    def _delete(self, path: Path) -> None:
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(self.root.resolve()) or resolved == self.root.resolve():
                log.error("Refusing to delete path outside temp root: %s", path)
                return
            if resolved.is_dir():
                shutil.rmtree(resolved, ignore_errors=True)
            else:
                resolved.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Cleanup failed for %s: %s", path, exc)

    def _sweep(self) -> int:
        removed = 0
        cutoff = time.time() - self._ttl
        for child in self.root.iterdir():
            try:
                if child.stat().st_mtime < cutoff:
                    self._delete(child)
                    removed += 1
            except OSError:
                continue
        return removed

    async def sweeper(self, interval: int = 300) -> None:
        """Background loop; start exactly once from main()."""
        while True:
            await asyncio.sleep(interval)
            try:
                removed = await asyncio.to_thread(self._sweep)
                if removed:
                    log.info("Temp sweeper removed %d stale item(s)", removed)
            except Exception:  # noqa: BLE001
                log.exception("Temp sweeper iteration failed")
