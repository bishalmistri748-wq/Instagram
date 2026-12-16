"""
utils/logger.py — Central logging configuration.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path


def setup_logger(name: str = "instagram_bot", level: str = "INFO", log_file: str = "logs/bot.log") -> logging.Logger:
    log = logging.getLogger(name)
    if log.handlers:
        return log  # already configured (avoid duplicate handlers on reload)

    log.setLevel(getattr(logging, level.upper(), logging.INFO))

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    log.addHandler(console)

    try:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(fmt)
        log.addHandler(file_handler)
    except OSError:
        # If the filesystem is read-only or unavailable, fall back to console-only.
        log.warning("Could not open log file %s; logging to console only.", log_file)

    log.propagate = False
    return log


# Import-time default logger; main.py re-applies config.log_level/log_file at startup.
logger = setup_logger()
