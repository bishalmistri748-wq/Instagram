"""
handlers/download.py — Listens for pasted Instagram links and runs them
through the download pipeline, enforcing daily quota first.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.types import Message

from config import config
from database import UserRecord, db
from downloader import process_download_request
from utils.validators import extract_instagram_urls

router = Router(name="download")


@router.message(F.text.contains("instagram.com"))
async def handle_possible_link(message: Message, user_record: UserRecord, bot: Bot) -> None:
    urls = extract_instagram_urls(message.text or "")
    if not urls:
        await message.answer(
            "🤔 That doesn't look like a supported Instagram link.\n"
            "I can fetch public <b>reels</b>, <b>video posts</b>, and <b>IGTV</b> links."
        )
        return

    limit = (
        config.premium_daily_limit
        if user_record.premium_active
        else config.free_daily_limit
    )
    used = await db.get_today_usage(user_record.user_id)
    if used >= limit:
        upgrade_hint = (
            "" if user_record.premium_active else "\n⭐ Upgrade to Premium for a higher limit."
        )
        await message.answer(
            f"📊 <b>Daily limit reached</b>\n"
            f"You've used {used}/{limit} downloads today.{upgrade_hint}"
        )
        return

    # Process sequentially per message to keep progress updates coherent;
    # the queue/semaphore in services.queue still bounds global concurrency
    # across different users' simultaneous messages.
    for url in urls[:5]:  # defensive cap: never process more than 5 links from one message
        await process_download_request(bot, message, url)
