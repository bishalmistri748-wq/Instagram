"""Formatting helpers and safe Telegram message editing."""
from __future__ import annotations

import html
from datetime import datetime

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from utils.logger import get_logger

log = get_logger(__name__)


def esc(value: object) -> str:
    return html.escape(str(value), quote=False)


def human_size(num: int | float) -> str:
    size = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def progress_bar(percent: float, width: int = 10) -> str:
    percent = max(0.0, min(100.0, percent))
    filled = round(width * percent / 100)
    return "▰" * filled + "▱" * (width - filled)


def fmt_date(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y")
    except ValueError:
        return "—"


def fmt_datetime(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return "—"


def display_name(user_id: int, username: str | None, first_name: str | None) -> str:
    if username:
        return f"@{username}"
    return first_name or str(user_id)


def badge(is_admin: bool, is_premium: bool) -> str:
    if is_admin:
        return "👑 Admin"
    if is_premium:
        return "💎 Premium"
    return "🆓 Free"


async def safe_edit(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> bool:
    """Edit a message; return True when the message shows ``text`` afterwards."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
        return True
    except TelegramBadRequest as exc:
        if "not modified" in str(exc).lower():
            return True
        log.debug("edit_text failed: %s", exc)
        return False
    except TelegramRetryAfter:
        return False
    except TelegramAPIError as exc:
        log.debug("edit_text API error: %s", exc)
        return False


async def show(event: Message | CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    """Edit the clicked message for callbacks, send a new one for commands."""
    if isinstance(event, CallbackQuery):
        try:
            await event.answer()
        except TelegramAPIError:
            pass
        if isinstance(event.message, Message):
            if await safe_edit(event.message, text, reply_markup):
                return
            await event.message.answer(text, reply_markup=reply_markup)
        return
    await event.answer(text, reply_markup=reply_markup)
