"""Entry point: wires every component together and handles graceful shutdown."""
from __future__ import annotations

import asyncio
import shutil
import signal
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat

from config import Config, ConfigError, load_config
from database import Database
from downloader import setup_ffmpeg
from handlers import admin, download, premium, profile, start
from middlewares import AccessMiddleware
from services.cleanup import TempManager
from services.instagram import InstagramService
from services.queue import DownloadQueue
from utils.logger import get_logger, setup_logging

log = get_logger("main")

USER_COMMANDS = [
    BotCommand(command="start", description="Open the main menu"),
    BotCommand(command="download", description="Download an Instagram video"),
    BotCommand(command="mystats", description="Your statistics"),
    BotCommand(command="profile", description="Your profile"),
    BotCommand(command="premium", description="Premium features"),
    BotCommand(command="support", description="Contact support"),
    BotCommand(command="help", description="How to use the bot"),
    BotCommand(command="cancel", description="Cancel the current action"),
]
ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand(command="admin", description="Open the admin panel"),
    BotCommand(command="stats", description="Admin: overview statistics"),
    BotCommand(command="user", description="Admin: show a user"),
    BotCommand(command="ban", description="Admin: ban a user"),
    BotCommand(command="unban", description="Admin: unban a user"),
    BotCommand(command="grant", description="Admin: grant premium"),
    BotCommand(command="revoke", description="Admin: revoke premium"),
    BotCommand(command="broadcast", description="Admin: broadcast a message"),
    BotCommand(command="maintenance", description="Admin: maintenance on/off"),
    BotCommand(command="reply", description="Admin: reply to a user"),
]


async def set_commands(bot: Bot, config: Config) -> None:
    try:
        await bot.set_my_commands(USER_COMMANDS)
        for admin_id in config.admin_ids:
            try:
                await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=admin_id))
            except TelegramAPIError as exc:  # admin never opened the bot yet
                log.info("Could not set admin commands for %s: %s", admin_id, exc)
    except TelegramAPIError as exc:
        log.warning("Could not set bot commands: %s", exc)


async def run() -> int:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    setup_logging(config.log_level)
    if not config.admin_ids:
        log.warning("ADMIN_IDS is empty: nobody can use the admin panel")

    if setup_ffmpeg():
        log.info("ffmpeg ready: %s", shutil.which("ffmpeg"))
    else:
        log.warning("ffmpeg not found: videos may have no sound and MP3 is unavailable")

    db = Database(config.db_path)
    await db.connect()

    temp = TempManager(config.temp_dir, config.temp_ttl_seconds)
    temp.prepare()
    queue = DownloadQueue(config.queue_workers)
    instagram = InstagramService(config, temp)

    bot = Bot(
        token=config.bot_token,
        session=AiohttpSession(timeout=config.upload_timeout),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )

    sweeper: asyncio.Task[None] | None = None
    stop_waiter: asyncio.Task[bool] | None = None
    polling: asyncio.Task[None] | None = None
    dp: Dispatcher | None = None
    exit_code = 0
    try:
        try:
            me = await bot.get_me()
        except TelegramUnauthorizedError:
            log.error("Telegram rejected BOT_TOKEN. Check the token in your environment variables.")
            return 1
        log.info("Starting @%s", me.username)

        dp = Dispatcher(storage=MemoryStorage(), db=db, config=config, queue=queue, instagram=instagram, temp=temp)
        dp["bot_username"] = me.username or "bot"

        access = AccessMiddleware(db, config)
        dp.message.outer_middleware(access)
        dp.callback_query.outer_middleware(access)
        # Order matters: catch-all handlers (download) must come last.
        for router in (start.router, profile.router, premium.router, admin.router, download.router):
            dp.include_router(router)

        await bot.delete_webhook(drop_pending_updates=True)
        await set_commands(bot, config)

        queue.start()
        sweeper = asyncio.create_task(temp.sweeper(), name="temp-sweeper")

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # e.g. Windows
                pass

        polling = asyncio.create_task(
            dp.start_polling(
                bot,
                allowed_updates=dp.resolve_used_update_types(),
                handle_signals=False,
                close_bot_session=False,
            ),
            name="polling",
        )
        stop_waiter = asyncio.create_task(stop.wait(), name="stop-waiter")
        await asyncio.wait({polling, stop_waiter}, return_when=asyncio.FIRST_COMPLETED)

        if polling.done() and not polling.cancelled() and polling.exception() is not None:
            log.error("Polling stopped unexpectedly", exc_info=polling.exception())
            exit_code = 1  # non-zero so the platform restarts the service
        else:
            log.info("Shutdown requested")
    finally:
        if stop_waiter is not None:
            stop_waiter.cancel()
        if polling is not None and not polling.done() and dp is not None:
            try:
                await dp.stop_polling()
            except RuntimeError:
                pass
            await asyncio.gather(polling, return_exceptions=True)
        await queue.stop()
        await admin.shutdown_background()
        if sweeper is not None:
            sweeper.cancel()
            await asyncio.gather(sweeper, return_exceptions=True)
        await bot.session.close()
        await db.close()
        log.info("Bye 👋")
    return exit_code


def main() -> None:
    try:
        code = asyncio.run(run())
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
