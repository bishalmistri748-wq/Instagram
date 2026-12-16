"""
downloader.py — Orchestrates a single download request end-to-end:
validate URL -> dedupe/queue -> extract -> validate size -> send -> cleanup -> log.

Handlers call `process_download_request`; everything else about the
pipeline lives here so handlers stay thin.
"""
from __future__ import annotations

from aiogram import Bot
from aiogram.types import FSInputFile, Message

from config import config
from database import db
from services import cleanup
from services.instagram import ExtractionError, download_public_media
from services.queue import download_queue
from utils.logger import logger
from utils.validators import InvalidInstagramURL, normalize_instagram_url


class DownloadOutcome:
    SUCCESS = "success"
    FAILED = "failed"
    DUPLICATE = "duplicate"
    BUSY = "busy"
    TOO_LARGE = "too_large"
    INVALID_URL = "invalid_url"


async def process_download_request(bot: Bot, message: Message, raw_url: str) -> str:
    """
    Runs the full pipeline for one URL, editing `progress_msg` as it goes.
    Returns a DownloadOutcome constant for the caller to log/react to.
    """
    user_id = message.from_user.id

    try:
        url = normalize_instagram_url(raw_url)
    except InvalidInstagramURL as exc:
        await message.answer(f"❌ <b>Invalid link</b>\n{exc}")
        return DownloadOutcome.INVALID_URL

    started = await download_queue.try_start(user_id, url)
    if not started:
        await message.answer(
            "⏳ That link is already downloading — hang tight, I won't start it twice."
        )
        return DownloadOutcome.DUPLICATE

    progress_msg = await message.answer("🔎 <b>Validating link…</b>")

    try:
        async with download_queue.slot():
            await progress_msg.edit_text(
                f"⬇️ <b>Downloading…</b>\n"
                f"<i>Queue slot acquired — {download_queue.active_count()} job(s) active.</i>"
            )
            try:
                result = await download_public_media(url)
            except ExtractionError as exc:
                await progress_msg.edit_text(f"❌ <b>Download failed</b>\n{exc}")
                await db.log_download(user_id, url, "failed", str(exc))
                await db.increment_download_count(user_id, success=False)
                return DownloadOutcome.FAILED

            size_mb = result.size_bytes / (1024 * 1024)
            if size_mb > config.max_telegram_file_mb:
                cleanup.delete_file(result.file_path)
                reason = (
                    f"File is {size_mb:.1f} MB, which exceeds the "
                    f"{config.max_telegram_file_mb} MB bot upload limit."
                )
                await progress_msg.edit_text(f"❌ <b>Too large to send</b>\n{reason}")
                await db.log_download(user_id, url, "failed", reason)
                await db.increment_download_count(user_id, success=False)
                return DownloadOutcome.TOO_LARGE

            await progress_msg.edit_text("📤 <b>Uploading to Telegram…</b>")
            try:
                caption = _build_caption(result.title, size_mb)
                await message.answer_video(
                    FSInputFile(result.file_path),
                    caption=caption,
                    width=result.width,
                    height=result.height,
                    duration=int(result.duration) if result.duration else None,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Telegram upload failed")
                await progress_msg.edit_text(
                    "❌ <b>Upload failed</b>\nTelegram rejected the file. Please try again."
                )
                await db.log_download(user_id, url, "failed", f"telegram upload: {exc}")
                await db.increment_download_count(user_id, success=False)
                return DownloadOutcome.FAILED
            finally:
                cleanup.delete_file(result.file_path)

            await progress_msg.delete()
            await db.log_download(user_id, url, "success")
            await db.increment_download_count(user_id, success=True)
            await db.increment_today_usage(user_id)
            return DownloadOutcome.SUCCESS
    finally:
        await download_queue.finish(user_id, url)


def _build_caption(title: str, size_mb: float) -> str:
    safe_title = (title or "Instagram video").strip()
    if len(safe_title) > 150:
        safe_title = safe_title[:147] + "..."
    return (
        f"✅ <b>Download complete</b>\n"
        f"🎬 {safe_title}\n"
        f"💾 {size_mb:.1f} MB\n"
        f"✨ Delivered by your Premium Downloader"
    )
