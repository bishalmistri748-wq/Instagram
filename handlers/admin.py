"""
handlers/admin.py — Admin-only panel. Every handler here double-checks
`is_admin` itself (not just relying on the middleware/filter wiring)
because admin actions are destructive/sensitive enough to deserve a
belt-and-suspenders check.
"""
from __future__ import annotations

import asyncio

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import config
from database import db
from keyboards import CB, admin_panel, cancel_admin_action, main_menu
from utils.logger import logger

router = Router(name="admin")


class AdminStates(StatesGroup):
    waiting_broadcast = State()
    waiting_ban_id = State()
    waiting_unban_id = State()


def _require_admin(user_id: int) -> bool:
    return user_id in config.admin_ids


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not _require_admin(message.from_user.id):
        await message.answer("🚫 This command is restricted to administrators.")
        return
    await message.answer("🛠 <b>Admin Panel</b>", reply_markup=admin_panel())


@router.callback_query(F.data == CB.ADMIN_PANEL)
async def cb_admin_panel(callback: CallbackQuery) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await callback.message.edit_text("🛠 <b>Admin Panel</b>", reply_markup=admin_panel())
    await callback.answer()


@router.callback_query(F.data == CB.ADMIN_STATS)
async def cb_admin_stats(callback: CallbackQuery) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    stats = await db.get_stats()
    maintenance = await db.get_maintenance()
    text = (
        "📈 <b>Bot Statistics</b>\n\n"
        f"👥 Total users: <b>{stats['total_users']}</b>\n"
        f"🟢 Active (24h): <b>{stats['active_users_24h']}</b>\n"
        f"⭐ Premium users: <b>{stats['premium_users']}</b>\n"
        f"🚫 Banned users: <b>{stats['banned_users']}</b>\n\n"
        f"📥 Total downloads: <b>{stats['total_downloads']}</b>\n"
        f"✅ Successful: <b>{stats['successful_downloads']}</b>\n"
        f"❌ Failed: <b>{stats['failed_downloads']}</b>\n\n"
        f"🛠 Maintenance mode: <b>{'ON 🔴' if maintenance else 'OFF 🟢'}</b>"
    )
    await callback.message.edit_text(text, reply_markup=admin_panel())
    await callback.answer()


@router.callback_query(F.data == CB.ADMIN_MAINTENANCE_ON)
async def cb_maintenance_on(callback: CallbackQuery) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await db.set_maintenance(True)
    logger.info("Maintenance mode ENABLED by admin %s", callback.from_user.id)
    await callback.answer("🔴 Maintenance mode enabled.", show_alert=True)
    await cb_admin_panel(callback)


@router.callback_query(F.data == CB.ADMIN_MAINTENANCE_OFF)
async def cb_maintenance_off(callback: CallbackQuery) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await db.set_maintenance(False)
    logger.info("Maintenance mode DISABLED by admin %s", callback.from_user.id)
    await callback.answer("🟢 Maintenance mode disabled.", show_alert=True)
    await cb_admin_panel(callback)


@router.callback_query(F.data == CB.ADMIN_BROADCAST)
async def cb_broadcast_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_broadcast)
    await callback.message.edit_text(
        "📢 <b>Broadcast</b>\n\nSend the message you want to broadcast to all users.",
        reply_markup=cancel_admin_action(),
    )
    await callback.answer()


@router.message(StateFilter(AdminStates.waiting_broadcast))
async def do_broadcast(message: Message, state: FSMContext, bot: Bot) -> None:
    if not _require_admin(message.from_user.id):
        return
    await state.clear()
    user_ids = await db.all_user_ids()
    status = await message.answer(f"📢 Broadcasting to {len(user_ids)} users…")

    sent, failed = 0, 0
    for uid in user_ids:
        try:
            await bot.copy_message(
                chat_id=uid, from_chat_id=message.chat.id, message_id=message.message_id
            )
            sent += 1
        except Exception:  # noqa: BLE001 — user may have blocked the bot, etc.
            failed += 1
        await asyncio.sleep(0.05)  # stay well under Telegram's rate limits

    await status.edit_text(f"📢 <b>Broadcast complete</b>\n✅ Sent: {sent}\n❌ Failed: {failed}")
    logger.info("Broadcast by admin %s: sent=%s failed=%s", message.from_user.id, sent, failed)


@router.callback_query(F.data == CB.ADMIN_BAN)
async def cb_ban_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_ban_id)
    await callback.message.edit_text(
        "🚫 <b>Ban User</b>\n\nSend the numeric Telegram user ID to ban.",
        reply_markup=cancel_admin_action(),
    )
    await callback.answer()


@router.message(StateFilter(AdminStates.waiting_ban_id))
async def do_ban(message: Message, state: FSMContext) -> None:
    if not _require_admin(message.from_user.id):
        return
    await state.clear()
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("❌ That's not a valid numeric user ID.", reply_markup=admin_panel())
        return
    target_id = int(text)
    await db.set_banned(target_id, True)
    logger.info("User %s banned by admin %s", target_id, message.from_user.id)
    await message.answer(f"🚫 User <code>{target_id}</code> has been banned.", reply_markup=admin_panel())


@router.callback_query(F.data == CB.ADMIN_UNBAN)
async def cb_unban_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _require_admin(callback.from_user.id):
        await callback.answer("🚫 Admins only.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_unban_id)
    await callback.message.edit_text(
        "✅ <b>Unban User</b>\n\nSend the numeric Telegram user ID to unban.",
        reply_markup=cancel_admin_action(),
    )
    await callback.answer()


@router.message(StateFilter(AdminStates.waiting_unban_id))
async def do_unban(message: Message, state: FSMContext) -> None:
    if not _require_admin(message.from_user.id):
        return
    await state.clear()
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("❌ That's not a valid numeric user ID.", reply_markup=admin_panel())
        return
    target_id = int(text)
    await db.set_banned(target_id, False)
    logger.info("User %s unbanned by admin %s", target_id, message.from_user.id)
    await message.answer(f"✅ User <code>{target_id}</code> has been unbanned.", reply_markup=admin_panel())


@router.callback_query(F.data == CB.ADMIN_CANCEL)
async def cb_admin_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.edit_text("🛠 <b>Admin Panel</b>", reply_markup=admin_panel())
    await callback.answer("Cancelled.")


@router.message(Command("grant_premium"))
async def cmd_grant_premium(message: Message) -> None:
    """Usage: /grant_premium <user_id> <days|lifetime>
    Intentionally a typed command (not a button) — this changes billing
    state and admins should not be able to fat-finger it via a tap."""
    if not _require_admin(message.from_user.id):
        await message.answer("🚫 This command is restricted to administrators.")
        return
    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Usage: <code>/grant_premium &lt;user_id&gt; &lt;days|lifetime|revoke&gt;</code>")
        return
    _, raw_id, raw_days = parts
    if not raw_id.isdigit():
        await message.answer("❌ Invalid user ID.")
        return
    target_id = int(raw_id)

    if raw_days == "lifetime":
        await db.set_premium(target_id, None)
        await message.answer(f"⭐ Granted lifetime premium to <code>{target_id}</code>.")
    elif raw_days == "revoke":
        await db.set_premium(target_id, 0)
        await message.answer(f"🔻 Revoked premium from <code>{target_id}</code>.")
    elif raw_days.isdigit():
        await db.set_premium(target_id, int(raw_days))
        await message.answer(f"⭐ Granted {raw_days} day(s) premium to <code>{target_id}</code>.")
    else:
        await message.answer("Usage: <code>/grant_premium &lt;user_id&gt; &lt;days|lifetime|revoke&gt;</code>")
        return
    logger.info("Admin %s set premium for %s: %s", message.from_user.id, target_id, raw_days)
