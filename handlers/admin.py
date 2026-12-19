"""Admin panel. Every handler in this router is protected by AdminGuard (checked on every single action)."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, TelegramObject

import keyboards as kb
from config import Config
from database import Database, User
from utils.helpers import badge, display_name, esc, fmt_date, fmt_datetime, human_size, show
from utils.logger import get_logger

log = get_logger(__name__)
router = Router(name="admin")

USERS_PER_PAGE = 8
_broadcast_task: asyncio.Task[None] | None = None


class AdminGuard(BaseMiddleware):
    """Runs before every admin handler. `is_admin` is derived from ADMIN_IDS only, never from user input."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if data.get("is_admin") is True:
            return await handler(event, data)
        user = data.get("event_from_user")
        log.warning("Blocked admin action from non-admin %s", user.id if user else "unknown")
        if isinstance(event, CallbackQuery):
            await event.answer("⛔ Admins only.", show_alert=True)
        elif isinstance(event, Message):
            await event.answer("⛔ <b>Admins only.</b>")
        return None


router.message.middleware(AdminGuard())
router.callback_query.middleware(AdminGuard())


class AdminStates(StatesGroup):
    find_user = State()
    broadcast = State()
    broadcast_confirm = State()


def _not_command(message: Message) -> bool:
    return not (message.text and message.text.startswith("/"))


def _is_plain_text(message: Message) -> bool:
    return bool(message.text) and not message.text.startswith("/")


# ----- renderers --------------------------------------------------------------------
async def overview_text(db: Database) -> str:
    s = await db.global_stats()
    u, d = s["users"], s["downloads"]
    rate = (d["success"] * 100 / d["total"]) if d.get("total") else 0
    return (
        "🛠 <b>Admin Panel — Overview</b>\n\n"
        "👥 <b>Users</b>\n"
        f"• Registered: <b>{u['total']}</b>\n"
        f"• Active (24h): <b>{u['active_24h']}</b>  •  Active (7d): <b>{u['active_7d']}</b>\n"
        f"• Premium: <b>{u['premium']}</b>  •  Banned: <b>{u['banned']}</b>\n\n"
        "📥 <b>Downloads</b>\n"
        f"• Total: <b>{d['total']}</b>  •  Today: <b>{d['today']}</b>\n"
        f"• ✅ Successful: <b>{d['success']}</b>  •  ❌ Failed: <b>{d['failed']}</b>\n"
        f"• Success rate: <b>{rate:.1f}%</b>\n"
        f"• Data delivered: <b>{human_size(d['bytes'])}</b>\n\n"
        f"🔧 Maintenance: <b>{'ON 🔴' if db.maintenance else 'OFF 🟢'}</b>"
    )


async def download_stats_text(db: Database) -> str:
    s = await db.global_stats()
    d = s["downloads"]
    rate = (d["success"] * 100 / d["total"]) if d.get("total") else 0
    lines = [
        "📥 <b>Download Statistics</b>\n",
        f"Total: <b>{d['total']}</b>  •  ✅ <b>{d['success']}</b>  •  ❌ <b>{d['failed']}</b>  •  <b>{rate:.1f}%</b>",
        f"💎 Premium downloads: <b>{d['premium_success']}</b>  •  🆓 Free/admin: <b>{d['success'] - d['premium_success']}</b>",
        "\n📅 <b>Last 7 days</b>",
    ]
    lines += [f"• {r['day']}: <b>{r['ok']}</b> ok / {r['total']} total" for r in s["per_day"]] or ["• No data yet"]
    lines.append("\n🏆 <b>Top users</b>")
    lines += [
        f"• {esc(display_name(r['user_id'], r['username'], r['first_name']))}: <b>{r['c']}</b>" for r in s["top_users"]
    ] or ["• No data yet"]
    lines.append("\n⚠️ <b>Top failure reasons</b>")
    lines += [f"• {esc(r['error'])}: <b>{r['c']}</b>" for r in s["top_errors"]] or ["• None 🎉"]
    return "\n".join(lines)


async def user_card(db: Database, config: Config, user_id: int) -> tuple[str, Any] | None:
    user = await db.get_user(user_id)
    if user is None:
        return None
    stats = await db.user_stats(user_id)
    is_admin = user_id in config.admin_ids
    text = (
        "👤 <b>User</b>\n\n"
        f"🆔 <code>{user.user_id}</code>\n"
        f"📛 {esc(user.first_name or '—')}  {('@' + esc(user.username)) if user.username else ''}\n"
        f"🏅 Plan: <b>{badge(is_admin, user.is_premium)}</b>\n"
        f"🚦 Status: <b>{'🚫 Banned' if user.is_banned else '✅ Active'}</b>\n"
        f"⭐ Premium until: <b>{fmt_date(user.premium_until) if user.is_premium else '—'}</b>\n"
        f"📅 Joined: {fmt_date(user.registered_at)}\n"
        f"🕘 Last active: {fmt_datetime(user.last_active)}\n"
        f"📥 Downloads: <b>{stats['success']}</b> ok / <b>{stats['failed']}</b> failed  •  today <b>{stats['today']}</b>\n"
        f"💎 Premium downloads: <b>{stats['premium_success']}</b>"
    )
    return text, kb.user_card(user, is_admin)


async def _send_card(event: Message | CallbackQuery, db: Database, config: Config, user_id: int) -> None:
    card = await user_card(db, config, user_id)
    if card is None:
        await show(event, "❓ <b>User not found.</b>", kb.admin_back())
        return
    await show(event, card[0], card[1])


async def _notify(bot: Bot, user_id: int, text: str) -> None:
    try:
        await bot.send_message(user_id, text)
    except TelegramAPIError as exc:
        log.info("Could not notify user %s: %s", user_id, exc)


# ----- actions shared by buttons and commands -----------------------------------------
async def act_ban(db: Database, config: Config, uid: int, ban: bool) -> str:
    if uid in config.admin_ids:
        return "⛔ Admins can't be banned."
    if await db.get_user(uid) is None:
        return "❓ User not found."
    await db.set_status(uid, "banned" if ban else "active")
    log.info("Admin action: user %s %s", uid, "banned" if ban else "unbanned")
    return f"🚫 User <code>{uid}</code> banned." if ban else f"✅ User <code>{uid}</code> unbanned."


async def act_grant(bot: Bot, db: Database, uid: int, days: int) -> str:
    until = await db.grant_premium(uid, days)
    if until is None:
        return "❓ User not found."
    log.info("Admin action: premium +%d days for %s", days, uid)
    await _notify(bot, uid, f"💎 <b>Premium activated!</b>\n\nYour Premium is active until <b>{fmt_date(until.isoformat())}</b>. Enjoy higher limits and priority processing! ✨")
    return f"💎 Premium granted to <code>{uid}</code> until <b>{fmt_date(until.isoformat())}</b>."


async def act_revoke(bot: Bot, db: Database, uid: int) -> str:
    user = await db.get_user(uid)
    if user is None:
        return "❓ User not found."
    if not user.is_premium and not user.premium_until:
        return "ℹ️ This user has no premium."
    await db.revoke_premium(uid)
    log.info("Admin action: premium revoked for %s", uid)
    await _notify(bot, uid, "ℹ️ Your <b>Premium</b> membership has ended. You're now on the Free plan.")
    return f"❌ Premium revoked for <code>{uid}</code>."


def _uid(value: str | None) -> int | None:
    try:
        return int((value or "").strip())
    except ValueError:
        return None


# ----- panel ------------------------------------------------------------------------
@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    await message.answer(await overview_text(db), reply_markup=kb.admin_panel(db.maintenance))


@router.callback_query(F.data == kb.ADMIN_HOME)
async def cb_home(cb: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await show(cb, await overview_text(db), kb.admin_panel(db.maintenance))


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database) -> None:
    await message.answer(await overview_text(db), reply_markup=kb.admin_panel(db.maintenance))


@router.callback_query(F.data == "adm:stats")
async def cb_stats(cb: CallbackQuery, db: Database) -> None:
    await show(cb, await overview_text(db), kb.admin_panel(db.maintenance))


@router.callback_query(F.data == "adm:dl")
async def cb_dl(cb: CallbackQuery, db: Database) -> None:
    await show(cb, await download_stats_text(db), kb.admin_back())


# ----- users ------------------------------------------------------------------------
@router.callback_query(F.data.startswith("adm:users:"))
async def cb_users(cb: CallbackQuery, db: Database) -> None:
    page = _uid((cb.data or "").split(":")[2]) or 0
    total = await db.count_users()
    pages = max(1, -(-total // USERS_PER_PAGE))
    page = max(0, min(page, pages - 1))
    users = await db.list_users(page * USERS_PER_PAGE, USERS_PER_PAGE)
    text = f"👥 <b>Users</b> — {total} registered\nPage {page + 1}/{pages}\n\n🚫 banned  •  💎 premium  •  👤 free"
    await show(cb, text, kb.users_page(users, page, pages))


@router.callback_query(F.data.startswith("adm:user:"))
async def cb_user(cb: CallbackQuery, db: Database, config: Config) -> None:
    uid = _uid((cb.data or "").split(":")[2])
    if uid is None:
        await cb.answer("Invalid user.", show_alert=True)
        return
    await _send_card(cb, db, config, uid)


@router.message(Command("user"))
async def cmd_user(message: Message, command: CommandObject, db: Database, config: Config) -> None:
    if not command.args:
        await message.answer("Usage: <code>/user &lt;id or @username&gt;</code>")
        return
    target = await db.find_user(command.args)
    if target is None:
        await message.answer("❓ <b>User not found.</b>", reply_markup=kb.admin_back())
        return
    await _send_card(message, db, config, target.user_id)


@router.callback_query(F.data == "adm:find")
async def cb_find(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.find_user)
    await show(cb, "🔎 <b>Find user</b>\n\nSend the user's numeric ID or @username.\nSend /cancel to abort.", kb.admin_back())


@router.message(AdminStates.find_user, _is_plain_text)
async def on_find(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    target = await db.find_user(message.text or "")
    if target is None:
        await message.answer("❓ <b>User not found.</b> Try another ID/@username, or /cancel.")
        return
    await state.clear()
    await _send_card(message, db, config, target.user_id)


@router.callback_query(F.data.startswith(("adm:ban:", "adm:unban:")))
async def cb_ban(cb: CallbackQuery, db: Database, config: Config) -> None:
    _, action, raw = (cb.data or "").split(":")[:3]
    uid = _uid(raw)
    if uid is None:
        await cb.answer("Invalid user.", show_alert=True)
        return
    result = await act_ban(db, config, uid, action == "ban")
    await cb.answer(result.replace("<code>", "").replace("</code>", ""), show_alert=True)
    await _send_card(cb, db, config, uid)


@router.callback_query(F.data.startswith("adm:grant:"))
async def cb_grant(cb: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    parts = (cb.data or "").split(":")
    uid, days = _uid(parts[2]), _uid(parts[3] if len(parts) > 3 else None)
    if uid is None or days is None or days <= 0:
        await cb.answer("Invalid request.", show_alert=True)
        return
    result = await act_grant(bot, db, uid, days)
    await cb.answer(result.replace("<code>", "").replace("</code>", "").replace("<b>", "").replace("</b>", ""), show_alert=True)
    await _send_card(cb, db, config, uid)


@router.callback_query(F.data.startswith("adm:revoke:"))
async def cb_revoke(cb: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    uid = _uid((cb.data or "").split(":")[2])
    if uid is None:
        await cb.answer("Invalid user.", show_alert=True)
        return
    result = await act_revoke(bot, db, uid)
    await cb.answer(result.replace("<code>", "").replace("</code>", ""), show_alert=True)
    await _send_card(cb, db, config, uid)


@router.message(Command("ban", "unban"))
async def cmd_ban(message: Message, command: CommandObject, db: Database, config: Config) -> None:
    uid = _uid(command.args)
    if uid is None:
        await message.answer(f"Usage: <code>/{command.command} &lt;user_id&gt;</code>")
        return
    await message.answer(await act_ban(db, config, uid, command.command == "ban"))


@router.message(Command("grant"))
async def cmd_grant(message: Message, command: CommandObject, bot: Bot, db: Database) -> None:
    args = (command.args or "").split()
    uid, days = _uid(args[0] if args else None), _uid(args[1] if len(args) > 1 else "30")
    if uid is None or days is None or not 1 <= days <= 3650:
        await message.answer("Usage: <code>/grant &lt;user_id&gt; [days 1-3650]</code> (default 30)")
        return
    await message.answer(await act_grant(bot, db, uid, days))


@router.message(Command("revoke"))
async def cmd_revoke(message: Message, command: CommandObject, bot: Bot, db: Database) -> None:
    uid = _uid(command.args)
    if uid is None:
        await message.answer("Usage: <code>/revoke &lt;user_id&gt;</code>")
        return
    await message.answer(await act_revoke(bot, db, uid))


@router.message(Command("reply"))
async def cmd_reply(message: Message, command: CommandObject, bot: Bot, db: Database) -> None:
    parts = (command.args or "").split(maxsplit=1)
    uid = _uid(parts[0] if parts else None)
    if uid is None or len(parts) < 2:
        await message.answer("Usage: <code>/reply &lt;user_id&gt; &lt;message&gt;</code>")
        return
    if await db.get_user(uid) is None:
        await message.answer("❓ User not found.")
        return
    try:
        await bot.send_message(uid, f"💬 <b>Support reply</b>\n\n{esc(parts[1])}")
        await message.answer("✅ Reply sent.")
    except TelegramAPIError as exc:
        await message.answer(f"⚠️ Could not deliver the reply: {esc(exc)}")


# ----- maintenance --------------------------------------------------------------------
@router.callback_query(F.data == "adm:maint")
async def cb_maint(cb: CallbackQuery, db: Database) -> None:
    await db.set_maintenance(not db.maintenance)
    log.info("Maintenance mode %s", "ON" if db.maintenance else "OFF")
    await cb.answer("🛠 Maintenance ON — users are blocked." if db.maintenance else "🟢 Maintenance OFF — everyone restored.", show_alert=True)
    await show(cb, await overview_text(db), kb.admin_panel(db.maintenance))


@router.message(Command("maintenance"))
async def cmd_maint(message: Message, command: CommandObject, db: Database) -> None:
    arg = (command.args or "").strip().lower()
    if arg in ("on", "off"):
        await db.set_maintenance(arg == "on")
        log.info("Maintenance mode %s", arg.upper())
    elif arg:
        await message.answer("Usage: <code>/maintenance on|off</code>")
        return
    await message.answer(f"🔧 Maintenance is <b>{'ON 🔴 (users blocked, admins unaffected)' if db.maintenance else 'OFF 🟢'}</b>.")


# ----- broadcast ----------------------------------------------------------------------
def _broadcast_running() -> bool:
    return _broadcast_task is not None and not _broadcast_task.done()


async def _start_broadcast_flow(event: Message | CallbackQuery, state: FSMContext) -> None:
    if _broadcast_running():
        await show(event, "⏳ A broadcast is already running. Wait for its report first.", kb.admin_back())
        return
    await state.set_state(AdminStates.broadcast)
    await show(
        event,
        "📢 <b>Broadcast</b>\n\nSend the message you want to deliver to all active users "
        "(text, photo, video… anything).\nSend /cancel to abort.",
        kb.admin_back(),
    )


@router.callback_query(F.data == "adm:broadcast")
async def cb_broadcast(cb: CallbackQuery, state: FSMContext) -> None:
    await _start_broadcast_flow(cb, state)


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, state: FSMContext) -> None:
    await _start_broadcast_flow(message, state)


@router.message(AdminStates.broadcast, _not_command)
async def on_broadcast_message(message: Message, state: FSMContext, bot: Bot, db: Database) -> None:
    recipients = await db.broadcast_ids()
    await state.update_data(chat_id=message.chat.id, message_id=message.message_id)
    await state.set_state(AdminStates.broadcast_confirm)
    await message.answer("👆 <b>Preview above.</b>")
    try:
        await bot.copy_message(message.chat.id, message.chat.id, message.message_id)
    except TelegramAPIError:
        pass
    await message.answer(f"Send this to <b>{len(recipients)}</b> active user(s)?", reply_markup=kb.broadcast_confirm())


@router.callback_query(F.data == "adm:bc:no")
async def cb_bc_no(cb: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await show(cb, "❌ Broadcast cancelled.", kb.admin_panel(db.maintenance))


@router.callback_query(F.data == "adm:bc:yes")
async def cb_bc_yes(cb: CallbackQuery, state: FSMContext, bot: Bot, db: Database) -> None:
    global _broadcast_task
    data = await state.get_data()
    await state.clear()
    if not data.get("message_id"):
        await show(cb, "⌛ This broadcast expired. Start again.", kb.admin_back())
        return
    if _broadcast_running():
        await show(cb, "⏳ A broadcast is already running.", kb.admin_back())
        return
    recipients = await db.broadcast_ids()
    await show(cb, f"📢 <b>Broadcast started</b> for {len(recipients)} user(s). You'll get a report when it's done.", kb.admin_back())
    _broadcast_task = asyncio.create_task(
        _run_broadcast(bot, cb.from_user.id, data["chat_id"], data["message_id"], recipients), name="broadcast"
    )


async def _run_broadcast(bot: Bot, admin_id: int, from_chat: int, message_id: int, recipients: list[int]) -> None:
    sent = failed = 0
    try:
        for uid in recipients:
            try:
                await bot.copy_message(uid, from_chat, message_id)
                sent += 1
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after)
                try:
                    await bot.copy_message(uid, from_chat, message_id)
                    sent += 1
                except TelegramAPIError:
                    failed += 1
            except TelegramForbiddenError:
                failed += 1  # user blocked the bot
            except TelegramAPIError as exc:
                log.info("Broadcast to %s failed: %s", uid, exc)
                failed += 1
            await asyncio.sleep(0.05)  # stay well below Telegram's ~30 msg/s limit
    except asyncio.CancelledError:
        log.info("Broadcast cancelled by shutdown (%d sent)", sent)
        raise
    log.info("Broadcast finished: %d sent, %d failed", sent, failed)
    await _notify(bot, admin_id, f"📢 <b>Broadcast finished</b>\n\n✅ Delivered: <b>{sent}</b>\n❌ Failed: <b>{failed}</b>")


async def shutdown_background() -> None:
    """Cancel a running broadcast during graceful shutdown."""
    if _broadcast_running() and _broadcast_task is not None:
        _broadcast_task.cancel()
        await asyncio.gather(_broadcast_task, return_exceptions=True)
