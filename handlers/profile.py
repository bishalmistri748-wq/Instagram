"""
handlers/profile.py — "My Profile" and "My Statistics" views.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import config
from database import UserRecord, db
from keyboards import CB, back_to_menu

router = Router(name="profile")


@router.callback_query(F.data == CB.PROFILE)
async def cb_profile(callback: CallbackQuery, user_record: UserRecord) -> None:
    badge = "⭐ Premium" if user_record.premium_active else "🆓 Free"
    expiry = (
        f"\n⏳ Premium until: <code>{user_record.premium_until}</code>"
        if user_record.premium_active and user_record.premium_until
        else ""
    )
    text = (
        "👤 <b>My Profile</b>\n\n"
        f"🆔 ID: <code>{user_record.user_id}</code>\n"
        + (f"🏷 Username: @{user_record.username}\n" if user_record.username else "")
        + f"🎖 Status: {badge}{expiry}\n"
        + f"📅 Joined: <code>{user_record.registered_at[:10]}</code>"
    )
    await callback.message.edit_text(text, reply_markup=back_to_menu())
    await callback.answer()


@router.callback_query(F.data == CB.STATS)
async def cb_stats(callback: CallbackQuery, user_record: UserRecord) -> None:
    limit = (
        config.premium_daily_limit
        if user_record.premium_active
        else config.free_daily_limit
    )
    used_today = await db.get_today_usage(user_record.user_id)
    text = (
        "📊 <b>My Statistics</b>\n\n"
        f"✅ Successful downloads: <b>{user_record.download_count}</b>\n"
        f"❌ Failed attempts: <b>{user_record.fail_count}</b>\n"
        f"📈 Today's usage: <b>{used_today}/{limit}</b>"
    )
    await callback.message.edit_text(text, reply_markup=back_to_menu())
    await callback.answer()
