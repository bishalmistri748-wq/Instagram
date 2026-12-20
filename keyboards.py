"""All inline keyboards and callback-data constants."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import User
from utils.helpers import display_name

MENU_HOME = "menu:home"
MENU_DOWNLOAD = "menu:download"
MENU_STATS = "menu:stats"
MENU_PROFILE = "menu:profile"
MENU_PREMIUM = "menu:premium"
MENU_HELP = "menu:help"
MENU_SUPPORT = "menu:support"
SUPPORT_WRITE = "support:write"
ADMIN_HOME = "adm:home"


def main_menu(is_admin: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📥 Download Video", callback_data=MENU_DOWNLOAD)
    b.button(text="📊 My Statistics", callback_data=MENU_STATS)
    b.button(text="👤 My Profile", callback_data=MENU_PROFILE)
    b.button(text="⭐ Premium Features", callback_data=MENU_PREMIUM)
    b.button(text="📖 How To Use", callback_data=MENU_HELP)
    b.button(text="💬 Support", callback_data=MENU_SUPPORT)
    sizes = [1, 2, 1, 2]
    if is_admin:
        b.button(text="🛠 Admin Panel", callback_data=ADMIN_HOME)
        sizes.append(1)
    b.adjust(*sizes)
    return b.as_markup()


def back_to_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🏠 Main Menu", callback_data=MENU_HOME)
    return b.as_markup()


def download_prompt() -> InlineKeyboardMarkup:
    return back_to_menu()


def format_choice(kind: str, code: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🎬 Video", callback_data=f"dl:v:{kind}:{code}")
    b.button(text="🎵 MP3 Audio", callback_data=f"dl:a:{kind}:{code}")
    b.button(text="✖️ Cancel", callback_data=MENU_HOME)
    b.adjust(2, 1)
    return b.as_markup()


def after_download() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📥 Download Another", callback_data=MENU_DOWNLOAD)
    b.button(text="🏠 Main Menu", callback_data=MENU_HOME)
    b.adjust(2)
    return b.as_markup()


def limit_reached() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⭐ Premium Features", callback_data=MENU_PREMIUM)
    b.button(text="🏠 Main Menu", callback_data=MENU_HOME)
    b.adjust(1)
    return b.as_markup()


def premium_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="💬 Contact Support To Upgrade", callback_data=MENU_SUPPORT)
    b.button(text="🏠 Main Menu", callback_data=MENU_HOME)
    b.adjust(1)
    return b.as_markup()


def support_menu(support_username: str, can_relay: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if can_relay:
        b.button(text="✉️ Send A Message", callback_data=SUPPORT_WRITE)
    if support_username:
        b.row(InlineKeyboardButton(text="💬 Open Telegram Chat", url=f"https://t.me/{support_username}"))
    b.row(InlineKeyboardButton(text="🏠 Main Menu", callback_data=MENU_HOME))
    return b.as_markup()


# ----- admin ------------------------------------------------------------------
def admin_panel(maintenance: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📊 Overview", callback_data="adm:stats")
    b.button(text="📥 Download Stats", callback_data="adm:dl")
    b.button(text="👥 Users", callback_data="adm:users:0")
    b.button(text="🔎 Find User", callback_data="adm:find")
    b.button(text="📢 Broadcast", callback_data="adm:broadcast")
    b.button(text=f"🛠 Maintenance: {'ON 🔴' if maintenance else 'OFF 🟢'}", callback_data="adm:maint")
    b.button(text="🏠 Main Menu", callback_data=MENU_HOME)
    b.adjust(2, 2, 1, 1, 1)
    return b.as_markup()


def admin_back() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="⬅️ Admin Panel", callback_data=ADMIN_HOME)
    return b.as_markup()


def users_page(users: list[User], page: int, pages: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for u in users:
        mark = "🚫" if u.is_banned else ("💎" if u.is_premium else "👤")
        b.button(text=f"{mark} {display_name(u.user_id, u.username, u.first_name)} · {u.user_id}", callback_data=f"adm:user:{u.user_id}")
    b.adjust(1)
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"adm:users:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=f"adm:users:{page}"))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"adm:users:{page + 1}"))
    b.row(*nav)
    b.row(InlineKeyboardButton(text="⬅️ Admin Panel", callback_data=ADMIN_HOME))
    return b.as_markup()


def user_card(user: User, target_is_admin: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    uid = user.user_id
    if not target_is_admin:
        if user.is_banned:
            b.button(text="✅ Unban", callback_data=f"adm:unban:{uid}")
        else:
            b.button(text="🚫 Ban", callback_data=f"adm:ban:{uid}")
        b.button(text="💎 +30 days", callback_data=f"adm:grant:{uid}:30")
        b.button(text="💎 +90 days", callback_data=f"adm:grant:{uid}:90")
        b.button(text="💎 +365 days", callback_data=f"adm:grant:{uid}:365")
        b.button(text="❌ Revoke Premium", callback_data=f"adm:revoke:{uid}")
        b.adjust(1, 3, 1)
    b.row(InlineKeyboardButton(text="👥 Users", callback_data="adm:users:0"))
    b.row(InlineKeyboardButton(text="⬅️ Admin Panel", callback_data=ADMIN_HOME))
    return b.as_markup()


def broadcast_confirm() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Send Now", callback_data="adm:bc:yes")
    b.button(text="❌ Cancel", callback_data="adm:bc:no")
    b.adjust(2)
    return b.as_markup()


def open_user(user_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="👤 Open User Card", callback_data=f"adm:user:{user_id}")
    return b.as_markup()
