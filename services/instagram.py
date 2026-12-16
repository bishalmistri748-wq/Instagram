"""
services/instagram.py — Public Instagram media extraction.

Uses yt-dlp as the extraction backend. yt-dlp is invoked with no
authentication, no cookies, and no login — it only ever sees what an
anonymous, logged-out browser would see. If a post is private or
otherwise gated, extraction simply fails; we do not catch that failure
and retry with credentials, because we don't have or want any.

This module never shells out via os.system/subprocess with
string-interpolated input — yt-dlp's Python API is called directly with
a dict of options, so there is no command-injection surface here at all.
"""
from __future__ import annotations

import asyncio
import dataclasses
import functools
import time
import uuid
from pathlib import Path
from typing import Optional

import yt_dlp

from config import config
from utils.logger import logger


class ExtractionError(Exception):
    """Raised for any failure to fetch public media (private post, deleted,
    rate-limited, unsupported content type, geo-block, etc.)."""


@dataclasses.dataclass
class DownloadResult:
    file_path: Path
    title: str
    duration: Optional[float]
    width: Optional[int]
    height: Optional[int]
    size_bytes: int


def _ydl_opts(dest_template: str) -> dict:
    return {
        "format": "best[ext=mp4]/best",
        "outtmpl": dest_template,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "nocheckcertificate": False,
        "retries": 2,
        "socket_timeout": 20,
        # Explicitly anonymous — no cookies file, no username/password fields set.
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            )
        },
    }


def _run_extraction_sync(url: str, dest_dir: Path) -> DownloadResult:
    """Blocking yt-dlp call — always invoked via run_in_executor, never
    directly on the asyncio event loop."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex[:12]
    dest_template = str(dest_dir / f"{job_id}.%(ext)s")

    opts = _ydl_opts(dest_template)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as exc:
        raise ExtractionError(_friendly_reason(str(exc))) from exc
    except Exception as exc:  # noqa: BLE001 — convert anything unexpected to our error type
        raise ExtractionError(f"Unexpected extraction failure: {exc}") from exc

    if info is None:
        raise ExtractionError("No media information returned for this link.")

    # yt-dlp may return a playlist-like dict for carousels; take the first video entry.
    if "entries" in info and info["entries"]:
        info = next((e for e in info["entries"] if e), info)

    final_path = Path(ydl.prepare_filename(info))
    if not final_path.exists():
        # fallback: find whatever landed in dest_dir for this job_id
        matches = list(dest_dir.glob(f"{job_id}.*"))
        if not matches:
            raise ExtractionError("Download reported success but no file was found.")
        final_path = matches[0]

    size_bytes = final_path.stat().st_size
    return DownloadResult(
        file_path=final_path,
        title=info.get("title") or "Instagram video",
        duration=info.get("duration"),
        width=info.get("width"),
        height=info.get("height"),
        size_bytes=size_bytes,
    )


def _friendly_reason(raw_error: str) -> str:
    lowered = raw_error.lower()
    if "private" in lowered or "login" in lowered:
        return "This content is private or requires login — only public posts can be downloaded."
    if "rate" in lowered or "429" in lowered:
        return "Instagram is rate-limiting requests right now. Try again in a few minutes."
    if "unsupported url" in lowered:
        return "This link isn't a supported Instagram post/reel/IGTV URL."
    if "404" in lowered or "not found" in lowered:
        return "This post doesn't exist or was deleted."
    return "Could not fetch this media. It may be private, deleted, or temporarily unavailable."


async def download_public_media(url: str) -> DownloadResult:
    """
    Async wrapper: runs the blocking yt-dlp extraction in a thread executor
    with a hard timeout, so a stuck network call never blocks the bot's
    event loop or other users' requests.
    """
    loop = asyncio.get_running_loop()
    dest_dir = config.download_dir
    func = functools.partial(_run_extraction_sync, url, dest_dir)

    start = time.monotonic()
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(None, func),
            timeout=config.download_timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        raise ExtractionError(
            f"Download timed out after {config.download_timeout_seconds}s."
        ) from exc

    elapsed = time.monotonic() - start
    logger.info(
        "Extracted %s in %.1fs (%.1f MB)",
        url,
        elapsed,
        result.size_bytes / (1024 * 1024),
    )
    return result
