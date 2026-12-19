"""Premium information screen. Activation is manual, done by an admin after real payment verification."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from database import User
from utils.helpers import esc, fmt_date, show

router = Router(name="premium")


def premium_text(config: Config, user: User, is_admin: bool) -> str:
    if is_admin:
        status = "👑 You're an <b>Admin</b> — unlimited downloads, always."
    elif user.is_premium:
        status = f"💎 Your Premium is <b>active</b> until <b>{fmt_date(user.premium_until)}</b>. Thank you!"
    else:
        status = "🆓 You're on the <b>Free</b> plan."
    return (
        "⭐ <b>Premium Features</b>\n\n"
        f"{status}\n\n"
        "💎 <b>What you get</b>\n"
        f"• 📥 <b>{config.premium_daily_limit}</b> downloads per day (Free: {config.free_daily_limit})\n"
        "• ⚡ Priority processing\n"
        "• 🚀 Faster queue handling\n"
        "• 💎 Premium badge on your profile\n"
        "• 📊 Separate premium statistics\n\n"
        "💳 <b>How to get Premium</b>\n"
        f"{esc(config.premium_info)}\n\n"
        "ℹ️ Premium is activated by an admin only after your payment has been verified."
    )


@router.message(Command("premium"))
async def cmd_premium(message: Message, config: Config, db_user: User, is_admin: bool) -> None:
    await message.answer(premium_text(config, db_user, is_admin), reply_markup=kb.premium_menu())


@router.callback_query(F.data == kb.MENU_PREMIUM)
async def cb_premium(cb: CallbackQuery, config: Config, db_user: User, is_admin: bool) -> None:
    await show(cb, premium_text(config, db_user, is_admin), kb.premium_menu())
