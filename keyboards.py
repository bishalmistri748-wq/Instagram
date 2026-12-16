"""
keyboards.py — All inline keyboard layouts, centralized so the UI stays
consistent and callback_data strings live in one place.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


# ---- callback_data namespace (avoid magic strings scattered everywhere) ----
class CB:
    MAIN_MENU = "menu:main"
    DOWNLOAD = "menu:download"
    STATS = "menu:stats"
    PROFILE = "menu:profile"
    PREMIUM = "menu:premium"
    HOWTO = "menu:howto"
    SUPPORT = "menu:support"
    BUY_PREMIUM = "premium:buy"
    ADMIN_PANEL = "admin:panel"
    ADMIN_STATS = "admin:stats"
    ADMIN_BROADCAST = "admin:broadcast"
    ADMIN_MAINTENANCE_ON = "admin:maint_on"
    ADMIN_MAINTENANCE_OFF = "admin:maint_off"
    ADMIN_BAN = "admin:ban"
    ADMIN_UNBAN = "admin:unban"
    ADMIN_CANCEL = "admin:cancel"


def main_menu(is_admin: bool = False) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📥 Download Video", callback_data=CB.DOWNLOAD))
    b.row(
        InlineKeyboardButton(text="📊 My Statistics", callback_data=CB.STATS),
        InlineKeyboardButton(text="👤 My Profile", callback_data=CB.PROFILE),
    )
    b.row(
        InlineKeyboardButton(text="⭐ Premium Features", callback_data=CB.PREMIUM),
        InlineKeyboardButton(text="📖 How To Use", callback_data=CB.HOWTO),
    )
    b.row(InlineKeyboardButton(text="💬 Support", callback_data=CB.SUPPORT))
    if is_admin:
        b.row(InlineKeyboardButton(text="🛠 Admin Panel", callback_data=CB.ADMIN_PANEL))
    return b.as_markup()


def back_to_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Back to Menu", callback_data=CB.MAIN_MENU))
    return b.as_markup()


def premium_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="💳 Upgrade to Premium", callback_data=CB.BUY_PREMIUM))
    b.row(InlineKeyboardButton(text="⬅️ Back to Menu", callback_data=CB.MAIN_MENU))
    return b.as_markup()


def admin_panel() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📈 Bot Statistics", callback_data=CB.ADMIN_STATS))
    b.row(InlineKeyboardButton(text="📢 Broadcast", callback_data=CB.ADMIN_BROADCAST))
    b.row(
        InlineKeyboardButton(text="🚫 Ban User", callback_data=CB.ADMIN_BAN),
        InlineKeyboardButton(text="✅ Unban User", callback_data=CB.ADMIN_UNBAN),
    )
    b.row(
        InlineKeyboardButton(text="🔴 Maintenance ON", callback_data=CB.ADMIN_MAINTENANCE_ON),
        InlineKeyboardButton(text="🟢 Maintenance OFF", callback_data=CB.ADMIN_MAINTENANCE_OFF),
    )
    b.row(InlineKeyboardButton(text="⬅️ Back to Menu", callback_data=CB.MAIN_MENU))
    return b.as_markup()


def cancel_admin_action() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✖️ Cancel", callback_data=CB.ADMIN_CANCEL))
    return b.as_markup()
