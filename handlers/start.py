"""/start, /menu, /help and main-menu navigation."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from database import User
from utils.helpers import badge, esc, show

router = Router(name="start")


def welcome_text(config: Config, user: User, first_name: str, is_admin: bool) -> str:
    return (
        f"✨ <b>Welcome to {esc(config.bot_name)}</b> ✨\n\n"
        f"Hey <b>{esc(first_name)}</b>! {badge(is_admin, user.is_premium)}\n\n"
        "Paste any <b>public Instagram link</b> and I'll deliver the video straight to this chat.\n\n"
        "🎬 Reels  •  📹 Video posts  •  🎞 Carousel videos\n"
        "⚡ Fast  •  🔒 No login needed  •  📦 Original quality\n\n"
        "👇 Choose an option below, or just send a link."
    )


HELP_TEXT = (
    "📖 <b>How To Use</b>\n\n"
    "1️⃣ Open Instagram and copy the link of a <b>public</b> Reel or video post.\n"
    "2️⃣ Paste the link here in the chat.\n"
    "3️⃣ Choose <b>🎬 Video</b> (with sound) or <b>🎵 MP3</b> (audio only).\n4️⃣ Wait a few seconds — your file arrives automatically. 🎉\n\n"
    "✅ <b>Supported</b>\n"
    "• Reels\n• Public video posts\n• Carousel posts containing videos\n\n"
    "❌ <b>Not supported</b>\n"
    "• Private accounts or login-only content\n• Stories and highlights\n• Photo-only posts\n\n"
    "💡 <b>Commands</b>\n"
    "/start • /menu • /download • /mystats • /profile • /premium • /support • /help"
)


@router.message(Command("start", "menu"))
async def cmd_start(message: Message, state: FSMContext, config: Config, db_user: User, is_admin: bool) -> None:
    await state.clear()
    name = message.from_user.first_name if message.from_user else "there"
    await message.answer(welcome_text(config, db_user, name, is_admin), reply_markup=kb.main_menu(is_admin))


@router.callback_query(F.data == kb.MENU_HOME)
async def cb_home(cb: CallbackQuery, state: FSMContext, config: Config, db_user: User, is_admin: bool) -> None:
    await state.clear()
    await show(cb, welcome_text(config, db_user, cb.from_user.first_name, is_admin), kb.main_menu(is_admin))


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(HELP_TEXT, reply_markup=kb.back_to_menu())


@router.callback_query(F.data == kb.MENU_HELP)
async def cb_help(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(cb, HELP_TEXT, kb.back_to_menu())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, is_admin: bool) -> None:
    current = await state.get_state()
    await state.clear()
    text = "✅ Cancelled." if current else "Nothing to cancel."
    await message.answer(text, reply_markup=kb.main_menu(is_admin))
