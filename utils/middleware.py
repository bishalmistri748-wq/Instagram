"""
utils/middleware.py — Cross-cutting concerns applied to every update:
user registration, ban enforcement, maintenance mode, and a simple
per-user rate limit. Keeping these out of individual handlers means no
handler can accidentally skip a check.
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from config import config
from database import db


class UserContextMiddleware(BaseMiddleware):
    """Registers/updates the user row and enforces ban + maintenance mode.
    Admins bypass maintenance mode so they can always manage the bot."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        record = await db.get_or_create_user(user.id, user.username, user.first_name)
        data["user_record"] = record
        data["is_admin"] = user.id in config.admin_ids

        if record.is_banned:
            target = _reply_target(event)
            if target is not None:
                await target.answer("🚫 You have been banned from using this bot.")
            return None

        if await db.get_maintenance() and not data["is_admin"]:
            target = _reply_target(event)
            if target is not None:
                await target.answer(
                    "🛠 <b>Under maintenance</b>\nThe bot is temporarily unavailable. Please check back soon."
                )
            return None

        return await handler(event, data)


class RateLimitMiddleware(BaseMiddleware):
    """Blocks a user from firing requests faster than config.rate_limit_seconds apart."""

    def __init__(self, min_interval: float):
        super().__init__()
        self.min_interval = min_interval
        self._last_seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        is_admin = data.get("is_admin", False)
        if user is not None and not is_admin:
            now = time.monotonic()
            last = self._last_seen.get(user.id, 0.0)
            if now - last < self.min_interval:
                target = _reply_target(event)
                if target is not None:
                    await target.answer("⏳ Slow down a little — try again in a moment.")
                return None
            self._last_seen[user.id] = now
        return await handler(event, data)


def _reply_target(event: Update):
    if event.message:
        return event.message
    if event.callback_query and event.callback_query.message:
        return event.callback_query.message
    return None
