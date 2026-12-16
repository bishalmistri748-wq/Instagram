"""
services/cleanup.py — Removes downloaded media after it's been sent, and
sweeps any orphaned files left behind by a crash or a failed send so the
download directory never grows unbounded.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from config import config
from utils.logger import logger

_ORPHAN_MAX_AGE_SECONDS = 3600  # sweep anything older than 1 hour


def delete_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
            logger.debug("Cleaned up temp file: %s", path)
    except OSError as exc:
        logger.warning("Failed to delete temp file %s: %s", path, exc)


async def sweep_orphans_forever(interval_seconds: int = 900) -> None:
    """Background task: periodically deletes stale files in the download
    directory (e.g. left over from a crash mid-send)."""
    dest_dir = config.download_dir
    while True:
        try:
            now = time.time()
            if dest_dir.exists():
                for f in dest_dir.iterdir():
                    if f.is_file() and (now - f.stat().st_mtime) > _ORPHAN_MAX_AGE_SECONDS:
                        delete_file(f)
        except Exception as exc:  # noqa: BLE001 — never let the sweeper die
            logger.warning("Orphan sweep error: %s", exc)
        await asyncio.sleep(interval_seconds)
