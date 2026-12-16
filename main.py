"""
main.py — Entrypoint. Wires config, database, middlewares, routers, and
background tasks together, then runs long-polling with graceful shutdown.
"""
from __future__ import annotations

import asyncio
import signal

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import config
from database import db
from handlers import admin, download, premium, profile, start
from services.cleanup import sweep_orphans_forever
from utils.logger import setup_logger
from utils.middleware import RateLimitMiddleware, UserContextMiddleware

logger = setup_logger(level=config.log_level, log_file=config.log_file)


async def main() -> None:
    config.validate()

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Order matters: user-context (registration/ban/maintenance) first,
    # then rate limiting, so banned/maintenance users never even count
    # against the rate limiter.
    dp.update.outer_middleware(UserContextMiddleware())
    dp.update.outer_middleware(RateLimitMiddleware(config.rate_limit_seconds))

    dp.include_router(admin.router)       # admin routes first: explicit, narrow filters
    dp.include_router(start.router)
    dp.include_router(premium.router)
    dp.include_router(profile.router)
    dp.include_router(download.router)    # catch-all "contains instagram.com" last

    await db.connect()
    cleanup_task = asyncio.create_task(sweep_orphans_forever())

    stop_event = asyncio.Event()

    def _handle_stop_signal(*_args) -> None:
        logger.info("Shutdown signal received")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_stop_signal)
        except NotImplementedError:
            # add_signal_handler isn't available on some platforms (e.g. Windows)
            signal.signal(sig, lambda *_: _handle_stop_signal())

    polling_task = asyncio.create_task(dp.start_polling(bot))

    await stop_event.wait()

    logger.info("Shutting down gracefully…")
    polling_task.cancel()
    cleanup_task.cancel()
    for task in (polling_task, cleanup_task):
        try:
            await task
        except asyncio.CancelledError:
            pass

    await dp.storage.close()
    await bot.session.close()
    await db.close()
    logger.info("Shutdown complete.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
