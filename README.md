# 📥 Premium Instagram Video Downloader — Telegram Bot

Paste a **public** Instagram link in Telegram, get the video back. No login, no cookies, no accounts linked.
Python 3.11+ · aiogram 3 · yt-dlp · SQLite · built for Railway.

## Features
- Reels, public video posts, carousel videos (photos are skipped), auto link detection
- After a link you choose **🎬 Video** (with sound) or **🎵 MP3** (audio only, no video)
- Premium inline UI: 📥 Download Video · 📊 My Statistics · 👤 My Profile · ⭐ Premium Features · 📖 How To Use · 💬 Support
- Real download progress (bar, size, speed), async downloads, duplicate protection, timeout, file-size check, temp cleanup
- Priority queue: Premium/admin jobs run before free jobs
- Daily limits: Free (default 5) · Premium (default 50) · Admin unlimited
- Admin panel: stats, users, ban/unban, grant/revoke premium, broadcast, maintenance mode
- Maintenance ON: normal users are blocked, admins keep full access. OFF: instant restore
- Premium is activated **manually by an admin after you verified payment outside the bot** (no in-chat payments)

Private posts, stories and login-only content are **not** supported. The bot never asks for an Instagram password or cookie. If Instagram requires a login, the user gets a clear message.

## Project structure
```
main.py  config.py  database.py  downloader.py  keyboards.py  middlewares.py
handlers/   start.py download.py profile.py premium.py admin.py
services/   instagram.py queue.py cleanup.py
utils/      logger.py validators.py helpers.py
Procfile  nixpacks.toml (installs ffmpeg on Railway)  requirements.txt  .env.example
```

## Run locally
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then edit BOT_TOKEN and ADMIN_IDS
python main.py
```
Install `ffmpeg` locally too. It is required for video **with sound** (Instagram serves video and audio separately) and for MP3. On Railway it is installed by `nixpacks.toml`; the log shows a warning at startup if it is missing.

## Deploy on Railway
1. Push this folder to a **private** GitHub repo (`.env` is git-ignored).
2. Railway → **New Project → Deploy from GitHub repo**.
3. **Variables** tab: `BOT_TOKEN` (from @BotFather), `ADMIN_IDS` (your numeric Telegram ID), `DB_PATH=/data/bot.db`.
4. **Add a Volume** and mount it at `/data` (otherwise the database resets on every deploy).
5. Deploy. Logs should show `Starting @your_bot_username`. It is a worker (no port needed).

## Environment variables
| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | required | Bot token from @BotFather |
| `ADMIN_IDS` | empty | Comma-separated admin Telegram IDs |
| `BOT_NAME` | InstaSave Premium | Branding shown to users |
| `SUPPORT_USERNAME` | empty | Optional @username on the Support button |
| `PREMIUM_INFO` | generic text | How users should pay/contact you |
| `DB_PATH` | data/bot.db | SQLite file (use `/data/bot.db` on Railway) |
| `FREE_DAILY_LIMIT` / `PREMIUM_DAILY_LIMIT` | 5 / 50 | Successful downloads per UTC day |
| `MAX_FILE_MB` | 50 | Telegram bot upload limit |
| `DOWNLOAD_TIMEOUT` / `UPLOAD_TIMEOUT` | 180 / 300 | Seconds |
| `QUEUE_WORKERS` | 3 | Parallel downloads |
| `MAX_ACTIVE_PER_USER` | 2 | Concurrent jobs per user |
| `RATE_LIMIT_MAX` / `RATE_LIMIT_WINDOW` | 15 / 30 | Max actions per window (seconds) |
| `PROXY_URL` | empty | Optional proxy for downloads |

## Commands
Users: `/start /menu /download /mystats /profile /premium /support /help /cancel`

Admins: `/admin /stats /user <id|@name> /ban <id> /unban <id> /grant <id> [days] /revoke <id> /broadcast /maintenance on|off /reply <id> <text>`

Every admin handler passes through a guard that checks `ADMIN_IDS` on each message and each button press.

## Important notes
- **Instagram reliability:** Instagram often blocks datacenter IPs (Railway included) and changes its pages often. Some links will answer "login required / rate limit". The bot reports this clearly and does not try to get around it. Redeploying pulls the newest `yt-dlp`, which fixes most breakages. `PROXY_URL` lets you route downloads through a proxy you own.
- **Telegram limit:** bots can send files up to 50 MB; bigger videos are rejected with a clear message.
- **Token safety:** never paste the bot token into chats or commit it. If it leaked, open @BotFather → `/revoke` and put the new token in Railway Variables.
- Only download content you have the right to download.
