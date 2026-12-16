"""
database.py — Async SQLite data layer.

All queries are parameterized (no string-formatted SQL) to prevent injection.
A single aiosqlite connection is shared and guarded by an asyncio.Lock since
SQLite serializes writers anyway; this keeps behavior predictable under
aiogram's concurrent handlers.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import aiosqlite

from config import config
from utils.logger import logger

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id         INTEGER PRIMARY KEY,
    username        TEXT,
    first_name      TEXT,
    registered_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL,
    is_banned       INTEGER NOT NULL DEFAULT 0,
    is_premium      INTEGER NOT NULL DEFAULT 0,
    premium_until   TEXT,
    download_count  INTEGER NOT NULL DEFAULT 0,
    fail_count      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS downloads (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    url             TEXT NOT NULL,
    status          TEXT NOT NULL,          -- 'success' | 'failed'
    error           TEXT,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (user_id)
);

CREATE TABLE IF NOT EXISTS daily_usage (
    user_id         INTEGER NOT NULL,
    usage_date      TEXT NOT NULL,          -- YYYY-MM-DD
    count           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, usage_date)
);

CREATE TABLE IF NOT EXISTS bot_state (
    key             TEXT PRIMARY KEY,
    value           TEXT
);
"""


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


@dataclass
class UserRecord:
    user_id: int
    username: Optional[str]
    first_name: Optional[str]
    registered_at: str
    last_seen_at: str
    is_banned: bool
    is_premium: bool
    premium_until: Optional[str]
    download_count: int
    fail_count: int

    @property
    def premium_active(self) -> bool:
        if not self.is_premium:
            return False
        if not self.premium_until:
            return True
        try:
            until = dt.datetime.fromisoformat(self.premium_until)
        except ValueError:
            return False
        return dt.datetime.now(dt.timezone.utc) < until


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        logger.info("Database connected at %s", self.path)

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            logger.info("Database connection closed")

    # ---------------- Users ----------------

    async def get_or_create_user(
        self, user_id: int, username: Optional[str], first_name: Optional[str]
    ) -> UserRecord:
        async with self._lock:
            cur = await self._conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            )
            row = await cur.fetchone()
            now = _now_iso()
            if row is None:
                await self._conn.execute(
                    """INSERT INTO users
                       (user_id, username, first_name, registered_at, last_seen_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (user_id, username, first_name, now, now),
                )
                await self._conn.commit()
                cur = await self._conn.execute(
                    "SELECT * FROM users WHERE user_id = ?", (user_id,)
                )
                row = await cur.fetchone()
                logger.info("New user registered: %s (%s)", user_id, username)
            else:
                await self._conn.execute(
                    """UPDATE users SET username = ?, first_name = ?, last_seen_at = ?
                       WHERE user_id = ?""",
                    (username, first_name, now, user_id),
                )
                await self._conn.commit()
            return self._row_to_user(row)

    async def get_user(self, user_id: int) -> Optional[UserRecord]:
        cur = await self._conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        )
        row = await cur.fetchone()
        return self._row_to_user(row) if row else None

    async def set_banned(self, user_id: int, banned: bool) -> None:
        async with self._lock:
            await self._conn.execute(
                "UPDATE users SET is_banned = ? WHERE user_id = ?",
                (1 if banned else 0, user_id),
            )
            await self._conn.commit()

    async def set_premium(self, user_id: int, days: Optional[int]) -> None:
        """days=None -> lifetime premium. days=0 -> revoke."""
        async with self._lock:
            if days == 0:
                await self._conn.execute(
                    "UPDATE users SET is_premium = 0, premium_until = NULL WHERE user_id = ?",
                    (user_id,),
                )
            elif days is None:
                await self._conn.execute(
                    "UPDATE users SET is_premium = 1, premium_until = NULL WHERE user_id = ?",
                    (user_id,),
                )
            else:
                until = (
                    dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)
                ).isoformat(timespec="seconds")
                await self._conn.execute(
                    "UPDATE users SET is_premium = 1, premium_until = ? WHERE user_id = ?",
                    (until, user_id),
                )
            await self._conn.commit()

    async def increment_download_count(self, user_id: int, success: bool) -> None:
        async with self._lock:
            if success:
                await self._conn.execute(
                    "UPDATE users SET download_count = download_count + 1 WHERE user_id = ?",
                    (user_id,),
                )
            else:
                await self._conn.execute(
                    "UPDATE users SET fail_count = fail_count + 1 WHERE user_id = ?",
                    (user_id,),
                )
            await self._conn.commit()

    async def log_download(
        self, user_id: int, url: str, status: str, error: Optional[str] = None
    ) -> None:
        async with self._lock:
            await self._conn.execute(
                """INSERT INTO downloads (user_id, url, status, error, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, url, status, error, _now_iso()),
            )
            await self._conn.commit()

    # ---------------- Daily quota ----------------

    async def get_today_usage(self, user_id: int) -> int:
        cur = await self._conn.execute(
            "SELECT count FROM daily_usage WHERE user_id = ? AND usage_date = ?",
            (user_id, _today()),
        )
        row = await cur.fetchone()
        return row["count"] if row else 0

    async def increment_today_usage(self, user_id: int) -> int:
        async with self._lock:
            today = _today()
            await self._conn.execute(
                """INSERT INTO daily_usage (user_id, usage_date, count)
                   VALUES (?, ?, 1)
                   ON CONFLICT(user_id, usage_date)
                   DO UPDATE SET count = count + 1""",
                (user_id, today),
            )
            await self._conn.commit()
            cur = await self._conn.execute(
                "SELECT count FROM daily_usage WHERE user_id = ? AND usage_date = ?",
                (user_id, today),
            )
            row = await cur.fetchone()
            return row["count"] if row else 0

    # ---------------- Admin / stats ----------------

    async def get_stats(self) -> dict:
        cur = await self._conn.execute("SELECT COUNT(*) AS c FROM users")
        total_users = (await cur.fetchone())["c"]

        cur = await self._conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE last_seen_at >= ?",
            ((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).isoformat(timespec="seconds"),),
        )
        active_users = (await cur.fetchone())["c"]

        cur = await self._conn.execute(
            "SELECT COUNT(*) AS c FROM downloads WHERE status = 'success'"
        )
        success = (await cur.fetchone())["c"]

        cur = await self._conn.execute(
            "SELECT COUNT(*) AS c FROM downloads WHERE status = 'failed'"
        )
        failed = (await cur.fetchone())["c"]

        cur = await self._conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE is_premium = 1"
        )
        premium = (await cur.fetchone())["c"]

        cur = await self._conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE is_banned = 1"
        )
        banned = (await cur.fetchone())["c"]

        return {
            "total_users": total_users,
            "active_users_24h": active_users,
            "total_downloads": success + failed,
            "successful_downloads": success,
            "failed_downloads": failed,
            "premium_users": premium,
            "banned_users": banned,
        }

    async def all_user_ids(self, only_active: bool = False) -> list[int]:
        cur = await self._conn.execute(
            "SELECT user_id FROM users WHERE is_banned = 0"
        )
        rows = await cur.fetchall()
        return [r["user_id"] for r in rows]

    async def get_maintenance(self) -> bool:
        cur = await self._conn.execute(
            "SELECT value FROM bot_state WHERE key = 'maintenance'"
        )
        row = await cur.fetchone()
        return bool(row and row["value"] == "1")

    async def set_maintenance(self, enabled: bool) -> None:
        async with self._lock:
            await self._conn.execute(
                """INSERT INTO bot_state (key, value) VALUES ('maintenance', ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                ("1" if enabled else "0",),
            )
            await self._conn.commit()

    @staticmethod
    def _row_to_user(row: aiosqlite.Row) -> UserRecord:
        return UserRecord(
            user_id=row["user_id"],
            username=row["username"],
            first_name=row["first_name"],
            registered_at=row["registered_at"],
            last_seen_at=row["last_seen_at"],
            is_banned=bool(row["is_banned"]),
            is_premium=bool(row["is_premium"]),
            premium_until=row["premium_until"],
            download_count=row["download_count"],
            fail_count=row["fail_count"],
        )


# Resolve sqlite path from DATABASE_URL (sqlite:///path/to.db)
def _resolve_sqlite_path(database_url: str) -> str:
    if database_url.startswith("sqlite:///"):
        return database_url[len("sqlite:///"):]
    return database_url


db = Database(_resolve_sqlite_path(config.database_url))
