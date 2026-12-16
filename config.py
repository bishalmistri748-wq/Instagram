"""
config.py — Central configuration, loaded from environment variables.
Never hardcode secrets here. Use .env (see .env.example) + python-dotenv.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _get_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _get_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _get_int_list(name: str) -> list[int]:
    val = os.getenv(name, "")
    out: list[int] = []
    for part in val.split(","):
        part = part.strip()
        if part.isdigit() or (part.startswith("-") and part[1:].isdigit()):
            out.append(int(part))
    return out


@dataclass(frozen=True)
class Config:
    # --- Core bot identity ---
    bot_token: str = field(default_factory=lambda: "9160919135:AAFznh7l7o3Qt3nctBPrJ-fjFy98u9CpTBE")
    admin_ids: list[int] = field(default_factory=lambda: [5159972988])

    # --- Database ---
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///data/bot.db")
    )

    # --- Download behavior ---
    download_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DOWNLOAD_DIR", "downloads"))
    )
    download_timeout_seconds: int = field(
        default_factory=lambda: _get_int("DOWNLOAD_TIMEOUT_SECONDS", 90)
    )
    max_telegram_file_mb: int = field(
        default_factory=lambda: _get_int("MAX_TELEGRAM_FILE_MB", 50)
    )
    free_daily_limit: int = field(
        default_factory=lambda: _get_int("FREE_DAILY_LIMIT", 10)
    )
    premium_daily_limit: int = field(
        default_factory=lambda: _get_int("PREMIUM_DAILY_LIMIT", 100)
    )
    max_concurrent_downloads: int = field(
        default_factory=lambda: _get_int("MAX_CONCURRENT_DOWNLOADS", 3)
    )
    rate_limit_seconds: float = field(
        default_factory=lambda: float(os.getenv("RATE_LIMIT_SECONDS", "3"))
    )

    # --- Maintenance / misc ---
    support_username: str = field(
        default_factory=lambda: os.getenv("SUPPORT_USERNAME", "@your_support")
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_file: str = field(default_factory=lambda: os.getenv("LOG_FILE", "logs/bot.log"))

    def validate(self) -> None:
        if not self.bot_token:
            raise RuntimeError(
                "BOT_TOKEN is not set. Copy .env.example to .env and fill it in."
            )
        if not self.admin_ids:
            raise RuntimeError(
                "ADMIN_IDS is empty. Set at least one Telegram user ID as admin in .env."
            )


config = Config()
