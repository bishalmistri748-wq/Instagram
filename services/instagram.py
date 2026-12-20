"""Instagram service: turns a validated link into downloaded video files."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from config import Config
from downloader import DownloadedFile, ProgressCallback, download_media
from services.cleanup import TempManager
from utils.logger import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class MediaBundle:
    work_dir: Path
    files: list[DownloadedFile]
    title: str
    author: str
    skipped: int

    @property
    def total_size(self) -> int:
        return sum(f.size for f in self.files)


class InstagramService:
    def __init__(self, config: Config, temp: TempManager) -> None:
        self._config = config
        self._temp = temp

    async def fetch(
        self, url: str, user_id: int, progress: ProgressCallback | None = None, audio: bool = False
    ) -> MediaBundle:
        """Download the video(s) (or MP3 audio when ``audio``) of a public post. The caller must remove ``bundle.work_dir``."""
        work_dir = self._temp.new_job_dir(user_id)
        try:
            result = await download_media(
                url,
                work_dir,
                max_bytes=self._config.max_file_bytes,
                max_items=self._config.max_carousel_items,
                timeout=self._config.download_timeout,
                retries=self._config.download_retries,
                proxy=self._config.proxy_url,
                progress=progress,
                audio=audio,
            )
        except BaseException:
            await self._temp.remove(work_dir)
            raise
        log.info("Downloaded %d file(s) for user %s", len(result.files), user_id)
        return MediaBundle(work_dir, result.files, result.title, result.author, result.skipped)
