"""Low-level yt-dlp wrapper. Public content only: no cookies, no login, no bypassing."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import yt_dlp
from yt_dlp.utils import DownloadCancelled

from utils.logger import get_logger

log = get_logger(__name__)

# (downloaded_bytes, total_bytes or None, speed bytes/s or None)
ProgressCallback = Callable[[int, "int | None", "float | None"], Awaitable[None]]

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
AUDIO_EXTENSIONS = {".mp3"}

# Instagram often serves video and audio as separate streams: download both and merge them with ffmpeg,
# otherwise the video can end up without sound. H.264 + AAC is preferred because Telegram plays it everywhere.
_VIDEO_FORMAT_MERGE = "bv*[ext=mp4][vcodec^=avc]+ba[ext=m4a]/bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b"
_VIDEO_FORMAT_NO_FFMPEG = "b[ext=mp4]/b"


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def setup_ffmpeg() -> bool:
    """Make sure an ffmpeg binary is on PATH.

    Uses the system ffmpeg when present. Otherwise falls back to the static binary shipped with the
    ``imageio-ffmpeg`` pip package, so no apt/nix package is needed on the hosting platform.
    """
    if ffmpeg_available():
        return True
    try:
        import imageio_ffmpeg

        exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception as exc:  # noqa: BLE001
        log.warning("Bundled ffmpeg unavailable: %s", exc)
        return False
    bin_dir = Path(tempfile.gettempdir()) / "igbot_bin"
    try:
        bin_dir.mkdir(parents=True, exist_ok=True)
        link = bin_dir / "ffmpeg"
        if link.is_symlink() or link.exists():
            link.unlink()
        try:
            link.symlink_to(exe)
        except OSError:
            shutil.copy2(exe, link)
            link.chmod(0o755)
    except OSError as exc:
        log.warning("Could not prepare bundled ffmpeg: %s", exc)
        return False
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    return ffmpeg_available()

_MESSAGES = {
    "restricted": "Instagram wouldn't serve this link without a login. The post may be private or restricted, "
                  "or Instagram is limiting requests right now.",
    "not_found": "This post could not be found. It may have been deleted or the link is wrong.",
    "no_video": "This post doesn't contain a downloadable video.",
    "no_audio": "This post doesn't contain downloadable audio.",
    "no_ffmpeg": "MP3 conversion isn't available on this server right now.",
    "unsupported": "This kind of link isn't supported. Send a public Reel, video post or carousel link.",
    "too_large": "The video is larger than Telegram allows bots to send.",
    "timeout": "The download took too long and was stopped. Please try again.",
    "network": "A temporary network problem occurred. Please try again in a moment.",
    "cancelled": "The download was cancelled.",
    "failed": "Something went wrong while downloading this video. Please try again later.",
}


class DownloadError(Exception):
    """Failure with a message that is safe to show to end users."""

    def __init__(self, code: str, *, transient: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.transient = transient
        self.user_message = _MESSAGES.get(code, _MESSAGES["failed"])


def classify(raw: str) -> DownloadError:
    """Map a raw yt-dlp error string to a user-safe DownloadError."""
    text = raw.lower()
    if any(s in text for s in (
        "login required", "log in", "logged in", "logged-in", "cookies", "private", "rate-limit",
        "rate limit", "empty media response", "age-restricted", "age restricted", "checkpoint",
        "429", "too many requests", "not granting access",
    )):
        return DownloadError("restricted")
    if any(s in text for s in ("404", "not found", "does not exist", "been removed", "no longer available", "unavailable")):
        return DownloadError("not_found")
    if any(s in text for s in ("no video formats", "there is no video", "no video in this post")):
        return DownloadError("no_video")
    if "unsupported url" in text:
        return DownloadError("unsupported")
    if any(s in text for s in (
        "timed out", "timeout", "connection", "network", "temporary failure", "name resolution",
        "urlopen error", "http error 5", "remote end closed", "ssl", "incomplete read", "reset by peer",
    )):
        return DownloadError("network", transient=True)
    return DownloadError("failed")


@dataclass(frozen=True)
class DownloadedFile:
    path: Path
    size: int
    width: int | None
    height: int | None
    duration: int | None


@dataclass(frozen=True)
class RawResult:
    files: list[DownloadedFile]
    title: str
    author: str
    skipped: int


class _QuietLogger:
    def debug(self, msg: str) -> None: ...
    def info(self, msg: str) -> None: ...

    def warning(self, msg: str) -> None:
        log.debug("yt-dlp warning: %s", msg)

    def error(self, msg: str) -> None:
        log.debug("yt-dlp error: %s", msg)


def _int(value: object) -> int | None:
    try:
        return int(value) if value else None  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _swallow(fut: Future) -> None:
    if not fut.cancelled():
        fut.exception()


def _run(
    url: str,
    work_dir: Path,
    max_bytes: int,
    max_items: int,
    proxy: str,
    progress: ProgressCallback | None,
    loop: asyncio.AbstractEventLoop,
    cancel: threading.Event,
    audio: bool,
) -> RawResult:
    state = {"reason": None}

    def hook(d: dict) -> None:
        if cancel.is_set():
            raise DownloadCancelled("cancelled")
        if d.get("status") != "downloading":
            return
        done = int(d.get("downloaded_bytes") or 0)
        exact_total = d.get("total_bytes")
        total = exact_total or d.get("total_bytes_estimate")
        if (exact_total and exact_total > max_bytes) or done > max_bytes:
            state["reason"] = "too_large"
            raise DownloadCancelled("too large")
        if progress is not None:
            fut = asyncio.run_coroutine_threadsafe(
                progress(done, int(total) if total else None, d.get("speed")), loop
            )
            fut.add_done_callback(_swallow)

    options: dict = {
        "outtmpl": str(work_dir / "%(id)s_%(playlist_index|0)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        "playlistend": max_items,
        "progress_hooks": [hook],
        "cachedir": False,
        "ignoreconfig": True,
        "restrictfilenames": True,
    }
    if audio:
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        ]
    elif ffmpeg_available():
        options["format"] = _VIDEO_FORMAT_MERGE
        options["merge_output_format"] = "mp4"
    else:
        log.warning("ffmpeg not found: videos may have no sound. Install ffmpeg.")
        options["format"] = _VIDEO_FORMAT_NO_FFMPEG
    if proxy:
        options["proxy"] = proxy

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:  # noqa: BLE001 - everything is mapped to a DownloadError below
        if state["reason"] == "too_large":
            raise DownloadError("too_large") from exc
        if cancel.is_set() or isinstance(exc, DownloadCancelled):
            raise DownloadError("cancelled") from exc
        log.info("yt-dlp failed for %s: %s", url, exc)
        raise classify(str(exc)) from exc

    if not info:
        raise DownloadError("failed")

    entries = [e for e in (info.get("entries") or []) if e] or [info]
    candidates: list[tuple[Path, dict]] = []
    for entry in entries:
        for item in entry.get("requested_downloads") or []:
            filepath = item.get("filepath") or item.get("filename")
            if filepath:
                candidates.append((Path(filepath), entry))
    if not candidates:
        candidates = [(p, info) for p in sorted(work_dir.iterdir()) if p.is_file()]

    allowed = AUDIO_EXTENSIONS if audio else VIDEO_EXTENSIONS
    files: list[DownloadedFile] = []
    seen: set[Path] = set()
    skipped = oversize = 0
    for path, entry in candidates:
        if path in seen or not path.is_file() or path.suffix == ".part":
            continue
        seen.add(path)
        if path.suffix.lower() not in allowed:
            skipped += 1
            continue
        size = path.stat().st_size
        if size > max_bytes:
            skipped += 1
            oversize += 1
            continue
        files.append(DownloadedFile(path, size, _int(entry.get("width")), _int(entry.get("height")), _int(entry.get("duration"))))

    if not files:
        raise DownloadError("too_large" if oversize else ("no_audio" if audio else "no_video"))

    text = (info.get("description") or info.get("title") or "").strip()
    title = text.splitlines()[0][:150] if text else ""
    author = str(info.get("uploader_id") or info.get("uploader") or info.get("channel") or "")
    return RawResult(files=files, title=title, author=author, skipped=skipped)


async def download_media(
    url: str,
    work_dir: Path,
    *,
    max_bytes: int,
    max_items: int,
    timeout: int,
    retries: int,
    proxy: str = "",
    progress: ProgressCallback | None = None,
    audio: bool = False,
) -> RawResult:
    """Download in a worker thread with a hard timeout and retries on transient network errors."""
    if audio and not ffmpeg_available():
        raise DownloadError("no_ffmpeg")
    loop = asyncio.get_running_loop()
    cancel = threading.Event()
    try:
        async with asyncio.timeout(timeout):
            attempt = 0
            while True:
                try:
                    return await asyncio.to_thread(
                        _run, url, work_dir, max_bytes, max_items, proxy, progress, loop, cancel, audio
                    )
                except DownloadError as exc:
                    if exc.transient and attempt < retries:
                        attempt += 1
                        log.warning("Transient failure (%s), retry %d/%d", exc.code, attempt, retries)
                        await asyncio.sleep(2 * attempt)
                        continue
                    raise
    except TimeoutError as exc:
        raise DownloadError("timeout") from exc
    finally:
        cancel.set()  # stops a lingering thread at its next progress tick
