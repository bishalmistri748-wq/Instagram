"""Profile, statistics and support relay."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from database import Database, User
from utils.helpers import badge, display_name, esc, fmt_date, fmt_datetime, human_size, show
from utils.logger import get_logger

log = get_logger(__name__)
router = Router(name="profile")

SUPPORT_MAX_LEN = 1000


class SupportStates(StatesGroup):
    waiting = State()


def daily_limit(config: Config, user: User, is_admin: bool) -> int | None:
    if is_admin:
        return None
    return config.premium_daily_limit if user.is_premium else config.free_daily_limit


def usage_line(used: int, limit: int | None) -> str:
    return f"{used} used • ♾ Unlimited" if limit is None else f"{used}/{limit} used"


async def render_profile(db: Database, config: Config, user: User, is_admin: bool) -> str:
    used = await db.count_success_today(user.user_id)
    premium = f"💎 Active until <b>{fmt_date(user.premium_until)}</b>" if user.is_premium else "—"
    return (
        "👤 <b>My Profile</b>\n\n"
        f"🆔 ID: <code>{user.user_id}</code>\n"
        f"📛 Name: <b>{esc(user.first_name or '—')}</b>\n"
        f"🔗 Username: {('@' + esc(user.username)) if user.username else '—'}\n"
        f"🏅 Plan: <b>{badge(is_admin, user.is_premium)}</b>\n"
        f"⭐ Premium: {premium}\n"
        f"📅 Joined: {fmt_date(user.registered_at)}\n"
        f"📥 Total downloads: <b>{user.download_count}</b>\n"
        f"📆 Today: {usage_line(used, daily_limit(config, user, is_admin))}"
    )


async def render_stats(db: Database, config: Config, user: User, is_admin: bool) -> str:
    s = await db.user_stats(user.user_id)
    limit = daily_limit(config, user, is_admin)
    lines = [
        "📊 <b>My Statistics</b>\n",
        f"📥 Total requests: <b>{s['total']}</b>",
        f"✅ Successful: <b>{s['success']}</b>",
        f"❌ Failed: <b>{s['failed']}</b>",
        f"📦 Data delivered: <b>{human_size(s['bytes'])}</b>",
        f"📆 Today: <b>{usage_line(s['today'], limit)}</b>",
    ]
    if user.is_premium or s["premium_success"]:
        lines += [
            "\n💎 <b>Premium Statistics</b>",
            f"🎬 Premium downloads: <b>{s['premium_success']}</b>",
            f"📦 Premium data: <b>{human_size(s['premium_bytes'])}</b>",
        ]
    if s["recent"]:
        lines.append("\n🕘 <b>Recent activity</b>")
        for r in s["recent"]:
            icon = "✅" if r["status"] == "success" else "❌"
            lines.append(f"{icon} {fmt_datetime(r['created_at'])}")
    return "\n".join(lines)


@router.message(Command("profile"))
async def cmd_profile(message: Message, db: Database, config: Config, db_user: User, is_admin: bool) -> None:
    await message.answer(await render_profile(db, config, db_user, is_admin), reply_markup=kb.back_to_menu())


@router.callback_query(F.data == kb.MENU_PROFILE)
async def cb_profile(cb: CallbackQuery, db: Database, config: Config, db_user: User, is_admin: bool) -> None:
    await show(cb, await render_profile(db, config, db_user, is_admin), kb.back_to_menu())


@router.message(Command("mystats"))
async def cmd_stats(message: Message, db: Database, config: Config, db_user: User, is_admin: bool) -> None:
    await message.answer(await render_stats(db, config, db_user, is_admin), reply_markup=kb.back_to_menu())


@router.callback_query(F.data == kb.MENU_STATS)
async def cb_stats(cb: CallbackQuery, db: Database, config: Config, db_user: User, is_admin: bool) -> None:
    await show(cb, await render_stats(db, config, db_user, is_admin), kb.back_to_menu())


# ----- support -------------------------------------------------------------------
def support_text(config: Config) -> str:
    extra = f"\n\n📨 Direct contact: @{esc(config.support_username)}" if config.support_username else ""
    return (
        "💬 <b>Support</b>\n\n"
        "Questions, problems or want to upgrade to Premium? We're happy to help.\n"
        "Send a message and our team will get back to you."
        f"{extra}"
    )


@router.message(Command("support"))
async def cmd_support(message: Message, state: FSMContext, config: Config) -> None:
    await state.clear()
    await message.answer(support_text(config), reply_markup=kb.support_menu(config.support_username, bool(config.admin_ids)))


@router.callback_query(F.data == kb.MENU_SUPPORT)
async def cb_support(cb: CallbackQuery, state: FSMContext, config: Config) -> None:
    await state.clear()
    await show(cb, support_text(config), kb.support_menu(config.support_username, bool(config.admin_ids)))


@router.callback_query(F.data == kb.SUPPORT_WRITE)
async def cb_support_write(cb: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not config.admin_ids:
        await cb.answer("Support is not available right now.", show_alert=True)
        return
    await state.set_state(SupportStates.waiting)
    await show(
        cb,
        "✉️ <b>Write your message</b>\n\nType it below and send it. Send /cancel to go back.",
        kb.back_to_menu(),
    )


def _is_plain_text(message: Message) -> bool:
    return bool(message.text) and not message.text.startswith("/")


@router.message(SupportStates.waiting, _is_plain_text)
async def on_support_message(
    message: Message, state: FSMContext, bot: Bot, config: Config, db_user: User, is_admin: bool
) -> None:
    text = (message.text or "").strip()[:SUPPORT_MAX_LEN]
    who = display_name(db_user.user_id, db_user.username, db_user.first_name)
    report = (
        "💬 <b>New support message</b>\n\n"
        f"From: <b>{esc(who)}</b> (<code>{db_user.user_id}</code>) • {badge(False, db_user.is_premium)}\n\n"
        f"{esc(text)}\n\n"
        f"↩️ Reply with: <code>/reply {db_user.user_id} your answer</code>"
    )
    delivered = 0
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(admin_id, report, reply_markup=kb.open_user(db_user.user_id))
            delivered += 1
        except TelegramAPIError as exc:
            log.warning("Could not deliver support message to admin %s: %s", admin_id, exc)
    await state.clear()
    if delivered:
        await message.answer("✅ <b>Message sent!</b>\nOur team will reply here as soon as possible.", reply_markup=kb.main_menu(is_admin))
    else:
        await message.answer("⚠️ Sorry, support couldn't be reached right now. Please try again later.", reply_markup=kb.main_menu(is_admin))
