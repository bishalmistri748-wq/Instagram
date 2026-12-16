"""
handlers/start.py — /start, /help, and main-menu navigation callbacks.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from config import config
from database import UserRecord, db
from keyboards import CB, back_to_menu, main_menu

router = Router(name="start")

WELCOME_TEXT = (
    "✨ <b>Welcome to Premium Instagram Downloader</b> ✨\n\n"
    "Send me a public Instagram <b>Reel</b>, <b>video post</b>, or <b>IGTV</b> link "
    "and I'll fetch it in its original quality — straight into this chat.\n\n"
    "👇 <b>Choose an option below to get started</b>"
)

HOWTO_TEXT = (
    "📖 <b>How To Use</b>\n\n"
    "1️⃣ Copy a public Instagram link (reel, post, or IGTV)\n"
    "2️⃣ Paste it directly into this chat\n"
    "3️⃣ I'll validate it, fetch it, and send the video back\n\n"
    "⚠️ <b>Limitations</b>\n"
    "• Private accounts and login-gated posts cannot be downloaded\n"
    f"• Files over {config.max_telegram_file_mb} MB can't be delivered (Telegram bot limit)\n"
    f"• Free accounts get {config.free_daily_limit} downloads/day — "
    f"Premium gets {config.premium_daily_limit}/day"
)

SUPPORT_TEXT = (
    "💬 <b>Need help?</b>\n\n"
    f"Reach out to {config.support_username} and we'll sort it out."
)


@router.message(CommandStart())
async def cmd_start(message: Message, is_admin: bool = False) -> None:
    await message.answer(WELCOME_TEXT, reply_markup=main_menu(is_admin))


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HOWTO_TEXT, reply_markup=back_to_menu())


@router.callback_query(F.data == CB.MAIN_MENU)
async def cb_main_menu(callback: CallbackQuery, is_admin: bool = False) -> None:
    await callback.message.edit_text(WELCOME_TEXT, reply_markup=main_menu(is_admin))
    await callback.answer()


@router.callback_query(F.data == CB.HOWTO)
async def cb_howto(callback: CallbackQuery) -> None:
    await callback.message.edit_text(HOWTO_TEXT, reply_markup=back_to_menu())
    await callback.answer()


@router.callback_query(F.data == CB.SUPPORT)
async def cb_support(callback: CallbackQuery) -> None:
    await callback.message.edit_text(SUPPORT_TEXT, reply_markup=back_to_menu())
    await callback.answer()


@router.callback_query(F.data == CB.DOWNLOAD)
async def cb_download_prompt(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "📥 <b>Download a video</b>\n\nJust paste a public Instagram link right here in the chat.",
        reply_markup=back_to_menu(),
    )
    await callback.answer()
