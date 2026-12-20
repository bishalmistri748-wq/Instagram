"""Link detection, queueing, real progress updates and delivery of videos."""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, TypeVar

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, InputMediaVideo, Message

import keyboards as kb
from config import Config
from database import Database, User
from downloader import DownloadError
from services.cleanup import TempManager
from services.instagram import InstagramService, MediaBundle
from services.queue import DownloadQueue, Job, Reserve
from utils.helpers import esc, human_size, progress_bar, safe_edit, show
from utils.logger import get_logger
from utils.validators import InstagramLink, mentions_instagram, parse_instagram_url

log = get_logger(__name__)
router = Router(name="download")
T = TypeVar("T")

PROMPT_TEXT = (
    "📥 <b>Download Video</b>\n\n"
    "Send me the link of a <b>public</b> Instagram Reel or video post, then choose <b>🎬 Video</b> or <b>🎵 MP3</b>.\n\n"
    "🔗 Example:\n<code>https://www.instagram.com/reel/XXXXXXXXXXX/</code>"
)
NOT_A_LINK = (
    "🤔 <b>That doesn't look like an Instagram link.</b>\n\n"
    "Copy the link of a public Reel or video post and paste it here."
)
UNSUPPORTED_LINK = (
    "⚠️ <b>This link type isn't supported.</b>\n\n"
    "I can download public <b>Reels, video posts and carousels</b>.\n"
    "Stories, highlights and profiles need a login, so they can't be downloaded."
)


@router.message(Command("download"))
async def cmd_download(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(PROMPT_TEXT, reply_markup=kb.download_prompt())


@router.callback_query(F.data == kb.MENU_DOWNLOAD)
async def cb_download(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(cb, PROMPT_TEXT, kb.download_prompt())


class ProgressReporter:
    """Turns real yt-dlp progress into throttled message edits."""

    def __init__(self, status: Message, label: str = "Downloading", min_interval: float = 2.0) -> None:
        self._status = status
        self._label = label
        self._min_interval = min_interval
        self._last = 0.0
        self._closed = False

    def stop(self) -> None:
        self._closed = True

    async def update(self, done: int, total: int | None, speed: float | None) -> None:
        now = time.monotonic()
        if self._closed or now - self._last < self._min_interval:
            return
        self._last = now
        if total:
            pct = min(100.0, done * 100 / total)
            text = (
                f"📥 <b>{self._label}…</b>\n\n{progress_bar(pct)} <b>{pct:.0f}%</b>\n"
                f"📦 {human_size(done)} / {human_size(total)}"
            )
        else:
            text = f"📥 <b>{self._label}…</b>\n\n📦 {human_size(done)}"
        if speed:
            text += f"\n⚡ {human_size(speed)}/s"
        await safe_edit(self._status, text)


async def _with_retry(factory: Callable[[], Awaitable[T]], attempts: int = 3) -> T:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return await factory()
        except TelegramRetryAfter as exc:
            last = exc
            await asyncio.sleep(min(exc.retry_after, 30))
        except TelegramNetworkError as exc:
            last = exc
            await asyncio.sleep(2 * (attempt + 1))
    assert last is not None
    raise last


def _caption(bundle: MediaBundle, bot_username: str) -> str:
    parts: list[str] = []
    if bundle.title:
        parts.append(f"🎬 {esc(bundle.title)}")
    if bundle.author and not bundle.author.isdigit():
        parts.append(f"👤 @{esc(bundle.author)}")
    parts.append(f"✨ via @{esc(bot_username)}")
    return "\n".join(parts)[:1000]


async def _send_bundle(bot: Bot, chat_id: int, bundle: MediaBundle, bot_username: str, audio: bool = False) -> None:
    caption = _caption(bundle, bot_username)
    try:
        await bot.send_chat_action(chat_id, "upload_voice" if audio else "upload_video")
    except TelegramAPIError:
        pass
    files = bundle.files
    if audio:
        performer = bundle.author if bundle.author and not bundle.author.isdigit() else None
        title = bundle.title[:60] or "Instagram audio"
        for i, f in enumerate(files):
            await _with_retry(lambda f=f, i=i: bot.send_audio(
                chat_id, FSInputFile(f.path), caption=caption if i == 0 else None,
                title=title, performer=performer, duration=f.duration,
            ))
        return
    for start in range(0, len(files), 10):
        chunk = files[start:start + 10]
        first = start == 0
        if len(chunk) == 1:
            f = chunk[0]
            await _with_retry(lambda f=f: bot.send_video(
                chat_id, FSInputFile(f.path), caption=caption if first else None,
                duration=f.duration, width=f.width, height=f.height, supports_streaming=True,
            ))
        else:
            media = [
                InputMediaVideo(
                    media=FSInputFile(f.path),
                    caption=caption if (first and i == 0) else None,
                    duration=f.duration, width=f.width, height=f.height, supports_streaming=True,
                )
                for i, f in enumerate(chunk)
            ]
            await _with_retry(lambda media=media: bot.send_media_group(chat_id, media))


def _error_text(reason: str) -> str:
    return (
        "❌ <b>Download failed</b>\n\n"
        f"{esc(reason)}\n\n"
        "💡 Make sure the post is <b>public</b> and the link is correct."
    )


async def _log_download(db: Database, user_id: int, url: str, status: str, error: str | None,
                        size: int, count: int, premium: bool) -> None:
    try:
        await db.log_download(user_id, url, status, error, size, count, premium)
    except Exception:  # noqa: BLE001 - logging must never break the user flow
        log.exception("Could not record download result")


async def _execute(
    *, bot: Bot, db: Database, instagram: InstagramService, temp: TempManager, bot_username: str,
    link: InstagramLink, chat_id: int, user_id: int, status: Message, premium: bool, limit: int | None,
    audio: bool = False,
) -> None:
    started = time.monotonic()
    bundle: MediaBundle | None = None
    reporter = ProgressReporter(status, "Downloading audio" if audio else "Downloading")
    try:
        await safe_edit(status, "🔌 <b>Connecting to Instagram…</b>")
        bundle = await instagram.fetch(link.url, user_id, reporter.update, audio=audio)
        reporter.stop()
        await safe_edit(status, "📤 <b>Uploading to Telegram…</b>\nAlmost there!")
        await _send_bundle(bot, chat_id, bundle, bot_username, audio)

        await _log_download(db, user_id, link.url, "success", None, bundle.total_size, len(bundle.files), premium)
        used = await db.count_success_today(user_id)
        usage = f"{used} used • ♾ Unlimited" if limit is None else f"{used}/{limit} used"
        text = (
            f"{'🎵 <b>MP3 ready!</b>' if audio else '✅ <b>Download complete!</b>'}\n\n"
            f"🎞 Files: <b>{len(bundle.files)}</b>  •  📦 <b>{human_size(bundle.total_size)}</b>  •  "
            f"⏱ <b>{time.monotonic() - started:.1f}s</b>\n"
            f"📆 Today: <b>{usage}</b>\n"
        )
        if bundle.skipped:
            text += f"\n⚠️ {bundle.skipped} item(s) skipped (photos, wrong type or too large for Telegram).\n"
        text += "\n✨ Send another link whenever you're ready."
        await safe_edit(status, text, kb.after_download())
    except DownloadError as exc:
        reporter.stop()
        await _log_download(db, user_id, link.url, "failed", exc.code, 0, 0, premium)
        await safe_edit(status, _error_text(exc.user_message), kb.after_download())
    except TelegramAPIError as exc:
        reporter.stop()
        too_large = "too large" in str(exc).lower()
        log.warning("Telegram error while sending to %s: %s", user_id, exc)
        await _log_download(db, user_id, link.url, "failed", "too_large" if too_large else "telegram_error", 0, 0, premium)
        reason = ("The video is larger than Telegram allows bots to send." if too_large
                  else "Telegram couldn't receive the video right now. Please try again.")
        await safe_edit(status, _error_text(reason), kb.after_download())
    except Exception:  # noqa: BLE001
        reporter.stop()
        log.exception("Unexpected error while processing %s", link.url)
        await _log_download(db, user_id, link.url, "failed", "internal", 0, 0, premium)
        await safe_edit(status, _error_text("An unexpected error occurred. Please try again."), kb.after_download())
    finally:
        reporter.stop()
        if bundle is not None:
            await temp.remove(bundle.work_dir)


@router.message(F.text)
async def on_text(
    message: Message, bot: Bot, db: Database, config: Config, queue: DownloadQueue,
    instagram: InstagramService, temp: TempManager, bot_username: str, db_user: User, is_admin: bool,
) -> None:
    text = message.text or ""
    if text.startswith("/"):
        await message.answer("❓ <b>Unknown command.</b>\nUse the menu below.", reply_markup=kb.main_menu(is_admin))
        return

    link = parse_instagram_url(text)
    if link is None:
        await message.answer(UNSUPPORTED_LINK if mentions_instagram(text) else NOT_A_LINK, reply_markup=kb.back_to_menu())
        return

    await message.answer(
        "🔗 <b>Link detected!</b>\n\nWhat would you like?\n\n"
        "🎬 <b>Video</b> — with sound\n🎵 <b>MP3</b> — audio only, no video",
        reply_markup=kb.format_choice(link.kind, link.shortcode),
    )


@router.callback_query(F.data.startswith("dl:"))
async def on_format_choice(
    cb: CallbackQuery, bot: Bot, db: Database, config: Config, queue: DownloadQueue,
    instagram: InstagramService, temp: TempManager, bot_username: str, db_user: User, is_admin: bool,
) -> None:
    parts = (cb.data or "").split(":")
    link = None
    if len(parts) == 4 and parts[1] in ("v", "a"):
        link = parse_instagram_url(f"https://www.instagram.com/{parts[2]}/{parts[3]}/")
    msg = cb.message
    if link is None or not isinstance(msg, Message):
        await cb.answer("This button has expired. Send the link again.", show_alert=True)
        return
    audio = parts[1] == "a"

    uid = db_user.user_id
    premium = db_user.is_premium
    limit = None if is_admin else (config.premium_daily_limit if premium else config.free_daily_limit)

    if limit is not None:
        used = await db.count_success_today(uid)
        if used + queue.user_pending(uid) >= limit:
            await cb.answer()
            upsell = "" if premium else f"\n\n⭐ Premium members get <b>{config.premium_daily_limit}</b> downloads per day with priority processing."
            await safe_edit(
                msg,
                "🚦 <b>Daily limit reached</b>\n\n"
                f"You've used <b>{used}/{limit}</b> downloads today. The counter resets at 00:00 UTC.{upsell}",
                kb.limit_reached(),
            )
            return

    key = f"{link.shortcode}:{parts[1]}"
    reservation = queue.reserve(uid, key, config.max_active_per_user)
    if reservation is Reserve.DUPLICATE:
        await cb.answer("⏳ Already processing this link.", show_alert=True)
        return
    if reservation is Reserve.TOO_MANY:
        await cb.answer("⏳ You already have downloads in progress. Please wait for them to finish.", show_alert=True)
        return

    priority = 0 if (is_admin or premium) else 1
    try:
        await cb.answer()
        position, will_wait = queue.preview(priority)
        if will_wait:
            tag = " ⚡ Priority" if priority == 0 else ""
            first = f"⏳ <b>You're in the queue</b>{tag}\nPosition: <b>#{position}</b> — starting as soon as a slot frees up."
        else:
            first = "🔎 <b>Checking your link…</b>"
        await safe_edit(msg, first)  # also removes the Video/MP3 buttons so they can't be tapped twice
    except BaseException:
        queue.release(uid, key)
        raise

    async def run() -> None:
        await _execute(
            bot=bot, db=db, instagram=instagram, temp=temp, bot_username=bot_username, link=link,
            chat_id=msg.chat.id, user_id=uid, status=msg, premium=premium, limit=limit, audio=audio,
        )

    queue.enqueue(Job(user_id=uid, key=key, priority=priority, run=run))


@router.message()
async def on_other(message: Message, is_admin: bool) -> None:
    await message.answer(NOT_A_LINK, reply_markup=kb.main_menu(is_admin))


@router.callback_query()
async def on_stale_button(cb: CallbackQuery) -> None:
    await cb.answer("This button has expired. Send /menu to open the main menu.", show_alert=True)
