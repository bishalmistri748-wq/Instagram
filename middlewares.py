"""Access control applied to every update: registration, ban, maintenance and rate limiting."""
from __future__ import annotations

import time
from collections import deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import Config
from database import Database
from utils.logger import get_logger

log = get_logger(__name__)

BANNED_TEXT = (
    "🚫 <b>Access restricted</b>\n\n"
    "Your account has been suspended from using this bot.\n"
    "If you believe this is a mistake, please contact the bot owner."
)
MAINTENANCE_TEXT = (
    "🛠 <b>Under maintenance</b>\n\n"
    "We're making the bot even better right now.\n"
    "Please come back in a little while — thanks for your patience! 💙"
)
RATE_TEXT = "⏱ <b>Slow down a little</b>\nYou're sending requests too quickly. Try again in a few seconds."


class RateLimiter:
    """Sliding-window limiter with bounded memory."""

    def __init__(self, max_events: int, window: int) -> None:
        self._max = max_events
        self._window = window
        self._events: dict[int, deque[float]] = {}
        self._warned: dict[int, float] = {}

    def hit(self, user_id: int) -> bool:
        now = time.monotonic()
        q = self._events.setdefault(user_id, deque())
        while q and now - q[0] > self._window:
            q.popleft()
        if len(q) >= self._max:
            return False
        q.append(now)
        if len(self._events) > 10_000:
            self._prune(now)
        return True

    def should_warn(self, user_id: int) -> bool:
        now = time.monotonic()
        if now - self._warned.get(user_id, 0.0) < self._window:
            return False
        self._warned[user_id] = now
        return True

    def _prune(self, now: float) -> None:
        for uid in list(self._events):
            q = self._events[uid]
            while q and now - q[0] > self._window:
                q.popleft()
            if not q:
                del self._events[uid]
        for uid in [u for u, t in self._warned.items() if now - t > self._window]:
            del self._warned[uid]


class AccessMiddleware(BaseMiddleware):
    def __init__(self, db: Database, config: Config) -> None:
        self._db = db
        self._config = config
        self._limiter = RateLimiter(config.rate_limit_max, config.rate_limit_window)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        chat = data.get("event_chat")
        if chat is not None and chat.type != "private":
            return None  # the bot only works in private chats

        row = await self._db.ensure_user(tg_user.id, tg_user.username, tg_user.first_name)
        is_admin = tg_user.id in self._config.admin_ids
        data["db_user"] = row
        data["is_admin"] = is_admin

        if is_admin:
            return await handler(event, data)  # admins bypass bans, maintenance and rate limits

        if row.is_banned:
            await self._deny(event, BANNED_TEXT, "🚫 Your account is suspended.")
            return None
        if self._db.maintenance:
            await self._deny(event, MAINTENANCE_TEXT, "🛠 The bot is under maintenance.")
            return None
        if not self._limiter.hit(tg_user.id):
            if isinstance(event, CallbackQuery) or self._limiter.should_warn(tg_user.id):
                await self._deny(event, RATE_TEXT, "⏱ Slow down a little.")
            return None
        return await handler(event, data)

    @staticmethod
    async def _deny(event: TelegramObject, text: str, alert: str) -> None:
        try:
            if isinstance(event, Message):
                await event.answer(text)
            elif isinstance(event, CallbackQuery):
                await event.answer(alert, show_alert=True)
        except TelegramAPIError as exc:
            log.debug("Could not deliver deny message: %s", exc)
