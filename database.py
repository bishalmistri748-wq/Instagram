"""Async SQLite layer. Every query is parameterised."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    username       TEXT,
    first_name     TEXT,
    registered_at  TEXT NOT NULL,
    last_active    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'banned')),
    premium_until  TEXT,
    download_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS downloads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(user_id),
    url         TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    error       TEXT,
    file_size   INTEGER NOT NULL DEFAULT 0,
    files_count INTEGER NOT NULL DEFAULT 0,
    is_premium  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dl_user_time ON downloads(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_dl_time ON downloads(created_at);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class User:
    user_id: int
    username: str | None
    first_name: str | None
    registered_at: str
    last_active: str
    status: str
    premium_until: str | None
    download_count: int

    @property
    def is_banned(self) -> bool:
        return self.status == "banned"

    @property
    def is_premium(self) -> bool:
        until = _parse(self.premium_until)
        return until is not None and until > utcnow()


def _user(row: aiosqlite.Row) -> User:
    return User(
        user_id=row["user_id"],
        username=row["username"],
        first_name=row["first_name"],
        registered_at=row["registered_at"],
        last_active=row["last_active"],
        status=row["status"],
        premium_until=row["premium_until"],
        download_count=row["download_count"],
    )


class Database:
    def __init__(self, path: str) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()
        self._maintenance = False

    # ----- lifecycle -----------------------------------------------------
    async def connect(self) -> None:
        Path(self._path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        row = await self._one("SELECT value FROM settings WHERE key = 'maintenance'")
        self._maintenance = bool(row and row["value"] == "1")

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # ----- low-level helpers ---------------------------------------------
    @property
    def _db(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def _one(self, sql: str, params: tuple[Any, ...] = ()) -> aiosqlite.Row | None:
        async with self._db.execute(sql, params) as cur:
            return await cur.fetchone()

    async def _all(self, sql: str, params: tuple[Any, ...] = ()) -> list[aiosqlite.Row]:
        async with self._db.execute(sql, params) as cur:
            return list(await cur.fetchall())

    async def _write(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        async with self._write_lock:
            cur = await self._db.execute(sql, params)
            await self._db.commit()
            count = cur.rowcount
            await cur.close()
            return count

    # ----- users ---------------------------------------------------------
    async def ensure_user(self, user_id: int, username: str | None, first_name: str | None) -> User:
        """Create the user if new, otherwise refresh name/last_active (at most once a minute)."""
        now = utcnow()
        row = await self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))
        if row is None:
            await self._write(
                "INSERT INTO users (user_id, username, first_name, registered_at, last_active) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id) DO NOTHING",
                (user_id, username, first_name, iso(now), iso(now)),
            )
            row = await self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))
            return _user(row)  # type: ignore[arg-type]

        user = _user(row)
        last = _parse(user.last_active) or now
        if (now - last).total_seconds() > 60 or user.username != username or user.first_name != first_name:
            await self._write(
                "UPDATE users SET username = ?, first_name = ?, last_active = ? WHERE user_id = ?",
                (username, first_name, iso(now), user_id),
            )
            user = replace(user, username=username, first_name=first_name, last_active=iso(now))
        return user

    async def get_user(self, user_id: int) -> User | None:
        row = await self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return _user(row) if row else None

    async def find_user(self, query: str) -> User | None:
        query = query.strip()
        if query.lstrip("-").isdigit():
            return await self.get_user(int(query))
        name = query.lstrip("@")
        if not name:
            return None
        row = await self._one("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (name,))
        return _user(row) if row else None

    async def set_status(self, user_id: int, status: str) -> bool:
        if status not in ("active", "banned"):
            raise ValueError("invalid status")
        return await self._write("UPDATE users SET status = ? WHERE user_id = ?", (status, user_id)) > 0

    async def grant_premium(self, user_id: int, days: int) -> datetime | None:
        """Add ``days`` of premium (extends an active subscription). None if the user is unknown."""
        user = await self.get_user(user_id)
        if user is None:
            return None
        now = utcnow()
        current = _parse(user.premium_until)
        base = current if current and current > now else now
        until = (base + timedelta(days=days)).replace(microsecond=0)
        await self._write("UPDATE users SET premium_until = ? WHERE user_id = ?", (iso(until), user_id))
        return until

    async def revoke_premium(self, user_id: int) -> bool:
        return await self._write("UPDATE users SET premium_until = NULL WHERE user_id = ?", (user_id,)) > 0

    async def count_users(self) -> int:
        row = await self._one("SELECT COUNT(*) AS c FROM users")
        return int(row["c"]) if row else 0

    async def list_users(self, offset: int, limit: int) -> list[User]:
        rows = await self._all("SELECT * FROM users ORDER BY registered_at DESC, user_id DESC LIMIT ? OFFSET ?", (limit, offset))
        return [_user(r) for r in rows]

    async def broadcast_ids(self) -> list[int]:
        rows = await self._all("SELECT user_id FROM users WHERE status = 'active'")
        return [int(r["user_id"]) for r in rows]

    # ----- downloads -----------------------------------------------------
    async def count_success_today(self, user_id: int) -> int:
        start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        row = await self._one(
            "SELECT COUNT(*) AS c FROM downloads WHERE user_id = ? AND status = 'success' AND created_at >= ?",
            (user_id, iso(start)),
        )
        return int(row["c"]) if row else 0

    async def log_download(
        self,
        user_id: int,
        url: str,
        status: str,
        error: str | None,
        file_size: int,
        files_count: int,
        is_premium: bool,
    ) -> None:
        async with self._write_lock:
            await self._db.execute(
                "INSERT INTO downloads (user_id, url, status, error, file_size, files_count, is_premium, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, url, status, error, file_size, files_count, int(is_premium), iso(utcnow())),
            )
            if status == "success":
                await self._db.execute(
                    "UPDATE users SET download_count = download_count + 1 WHERE user_id = ?", (user_id,)
                )
            await self._db.commit()

    async def user_stats(self, user_id: int) -> dict[str, Any]:
        row = await self._one(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(status = 'success'), 0) AS success, "
            "COALESCE(SUM(status = 'failed'), 0) AS failed, "
            "COALESCE(SUM(CASE WHEN status = 'success' THEN file_size ELSE 0 END), 0) AS bytes, "
            "COALESCE(SUM(CASE WHEN status = 'success' AND is_premium = 1 THEN 1 ELSE 0 END), 0) AS premium_success, "
            "COALESCE(SUM(CASE WHEN status = 'success' AND is_premium = 1 THEN file_size ELSE 0 END), 0) AS premium_bytes "
            "FROM downloads WHERE user_id = ?",
            (user_id,),
        )
        recent = await self._all(
            "SELECT url, status, created_at FROM downloads WHERE user_id = ? ORDER BY id DESC LIMIT 5", (user_id,)
        )
        data = dict(row) if row else {}
        data["today"] = await self.count_success_today(user_id)
        data["recent"] = [dict(r) for r in recent]
        return data

    async def global_stats(self) -> dict[str, Any]:
        now = utcnow()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        users = await self._one(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(status = 'banned'), 0) AS banned, "
            "COALESCE(SUM(premium_until IS NOT NULL AND premium_until > ?), 0) AS premium, "
            "COALESCE(SUM(last_active >= ?), 0) AS active_24h, "
            "COALESCE(SUM(last_active >= ?), 0) AS active_7d "
            "FROM users",
            (iso(now), iso(now - timedelta(hours=24)), iso(now - timedelta(days=7))),
        )
        dls = await self._one(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(status = 'success'), 0) AS success, "
            "COALESCE(SUM(status = 'failed'), 0) AS failed, "
            "COALESCE(SUM(created_at >= ?), 0) AS today, "
            "COALESCE(SUM(CASE WHEN status = 'success' THEN file_size ELSE 0 END), 0) AS bytes, "
            "COALESCE(SUM(CASE WHEN status = 'success' AND is_premium = 1 THEN 1 ELSE 0 END), 0) AS premium_success "
            "FROM downloads",
            (iso(day_start),),
        )
        per_day = await self._all(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS total, COALESCE(SUM(status = 'success'), 0) AS ok "
            "FROM downloads WHERE created_at >= ? GROUP BY day ORDER BY day DESC",
            (iso(day_start - timedelta(days=6)),),
        )
        top_users = await self._all(
            "SELECT u.user_id, u.username, u.first_name, COUNT(*) AS c FROM downloads d "
            "JOIN users u ON u.user_id = d.user_id WHERE d.status = 'success' "
            "GROUP BY d.user_id ORDER BY c DESC LIMIT 5"
        )
        top_errors = await self._all(
            "SELECT COALESCE(error, 'unknown') AS error, COUNT(*) AS c FROM downloads "
            "WHERE status = 'failed' GROUP BY error ORDER BY c DESC LIMIT 5"
        )
        return {
            "users": dict(users) if users else {},
            "downloads": dict(dls) if dls else {},
            "per_day": [dict(r) for r in per_day],
            "top_users": [dict(r) for r in top_users],
            "top_errors": [dict(r) for r in top_errors],
        }

    # ----- settings ------------------------------------------------------
    @property
    def maintenance(self) -> bool:
        return self._maintenance

    async def set_maintenance(self, enabled: bool) -> None:
        await self._write(
            "INSERT INTO settings (key, value) VALUES ('maintenance', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            ("1" if enabled else "0",),
        )
        self._maintenance = enabled
