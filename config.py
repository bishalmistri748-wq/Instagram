"""Central configuration, loaded once from environment variables."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Raised when the environment is missing or has invalid values."""


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {value}")
    return value


def _str(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    return raw.strip() if raw and raw.strip() else default


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    bot_name: str
    support_username: str
    premium_info: str
    db_path: str
    temp_dir: Path
    free_daily_limit: int
    premium_daily_limit: int
    max_file_bytes: int
    download_timeout: int
    upload_timeout: int
    download_retries: int
    max_carousel_items: int
    queue_workers: int
    max_active_per_user: int
    rate_limit_max: int
    rate_limit_window: int
    temp_ttl_seconds: int
    proxy_url: str
    log_level: str


def load_config() -> Config:
    load_dotenv()

    token = "9160919135:AAHu4lcxINXFRa1stdDbkM6EG4Eo7KIjYQk"
    if not token or ":" not in token:
        raise ConfigError("BOT_TOKEN is missing or invalid. Set it in your environment (Railway Variables or .env).")

    admin_ids: set[int] = set()
    for part in "5159972988".replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            admin_ids.add(int(part))
        except ValueError as exc:
            raise ConfigError(f"ADMIN_IDS contains a non-numeric value: {part!r}") from exc

    temp_dir = Path(_str("TEMP_DIR") or Path(tempfile.gettempdir()) / "instagram_bot")

    return Config(
        bot_token=token,
        admin_ids=frozenset(admin_ids),
        bot_name=_str("BOT_NAME", "InstaSave Premium"),
        support_username=_str("SUPPORT_USERNAME").lstrip("@"),
        premium_info=_str(
            "PREMIUM_INFO",
            "Pay the admin directly, then send your payment proof through Support. "
            "An admin activates Premium after verifying it.",
        ),
        db_path=_str("DB_PATH", "data/bot.db"),
        temp_dir=temp_dir,
        free_daily_limit=_int("FREE_DAILY_LIMIT", 5, 1),
        premium_daily_limit=_int("PREMIUM_DAILY_LIMIT", 50, 1),
        max_file_bytes=_int("MAX_FILE_MB", 50, 1) * 1024 * 1024,
        download_timeout=_int("DOWNLOAD_TIMEOUT", 180, 10),
        upload_timeout=_int("UPLOAD_TIMEOUT", 300, 30),
        download_retries=_int("DOWNLOAD_RETRIES", 2, 0),
        max_carousel_items=_int("MAX_CAROUSEL_ITEMS", 10, 1),
        queue_workers=_int("QUEUE_WORKERS", 3, 1),
        max_active_per_user=_int("MAX_ACTIVE_PER_USER", 2, 1),
        rate_limit_max=_int("RATE_LIMIT_MAX", 15, 1),
        rate_limit_window=_int("RATE_LIMIT_WINDOW", 30, 1),
        temp_ttl_seconds=_int("TEMP_TTL_SECONDS", 3600, 60),
        proxy_url=_str("PROXY_URL"),
        log_level=_str("LOG_LEVEL", "INFO").upper(),
    )
