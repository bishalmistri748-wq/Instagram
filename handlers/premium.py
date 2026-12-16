"""
handlers/premium.py — "Premium Features" info screen.

This does NOT implement any payment flow. Per the project spec, fake
payment confirmations are explicitly disallowed: activating premium for
a user happens only through the admin panel (handlers/admin.py), driven
by whatever real payment verification process you run outside the bot
(a payment provider webhook, manual confirmation, etc.). Wire that
verification into database.set_premium() — don't let users self-grant it.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import config
from keyboards import CB, premium_menu

router = Router(name="premium")

PREMIUM_TEXT = (
    "⭐ <b>Premium Features</b>\n\n"
    f"🚀 <b>{config.premium_daily_limit}</b> downloads/day (vs {config.free_daily_limit} free)\n"
    "⚡ Priority queue — your downloads jump ahead of free users\n"
    "🏅 Premium badge on your profile\n"
    "📈 Separate premium usage statistics\n\n"
    f"💬 To upgrade, contact {config.support_username} to arrange payment — "
    "your account is activated by an admin once payment is verified."
)


@router.callback_query(F.data == CB.PREMIUM)
async def cb_premium(callback: CallbackQuery) -> None:
    await callback.message.edit_text(PREMIUM_TEXT, reply_markup=premium_menu())
    await callback.answer()


@router.callback_query(F.data == CB.BUY_PREMIUM)
async def cb_buy_premium(callback: CallbackQuery) -> None:
    await callback.answer(
        f"Contact {config.support_username} to upgrade — no in-chat payments.",
        show_alert=True,
    )
