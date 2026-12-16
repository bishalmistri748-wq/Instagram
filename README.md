# Premium Instagram Video Downloader — Telegram Bot

A production-structured aiogram 3.x bot that downloads **public** Instagram
Reels, video posts, and IGTV links and delivers them in-chat, with a
premium UI, per-user quotas, an admin panel, and a SQLite-backed usage/stats
system.

## What it does — and deliberately doesn't

- Downloads public Instagram media only. It never logs in, never asks for
  a password or session cookie, and never attempts to get around a private
  account or any access control. If a post is private, extraction fails —
  on purpose.
- Has no payment integration. The spec explicitly rules out fake payment
  confirmations, so premium activation is an **admin action**
  (`/grant_premium`), meant to be triggered after you've verified payment
  through whatever real payment processor you use outside the bot.

## Project layout

```
instagram_bot/
├── main.py              # entrypoint: wiring + polling + graceful shutdown
├── config.py            # env-based configuration
├── database.py          # async SQLite layer (users, downloads, quotas, state)
├── downloader.py         # end-to-end pipeline: validate -> queue -> fetch -> send -> cleanup
├── keyboards.py          # all inline keyboards
├── handlers/
│   ├── start.py         # /start, /help, main menu navigation
│   ├── download.py      # catches pasted links, enforces quota
│   ├── profile.py       # profile + stats views
│   ├── premium.py       # premium info screen (no payment flow)
│   └── admin.py         # stats, broadcast, ban/unban, maintenance, grant premium
├── services/
│   ├── instagram.py     # yt-dlp extraction, run off the event loop
│   ├── queue.py         # concurrency cap + duplicate-request protection
│   └── cleanup.py       # temp file deletion + orphan sweeper
├── utils/
│   ├── logger.py
│   ├── validators.py    # strict Instagram URL whitelist/validation
│   └── middleware.py    # user registration, ban/maintenance gate, rate limit
├── requirements.txt
├── .env.example
└── README.md
```

## Setup

```bash
cd instagram_bot
python3.11 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env: set BOT_TOKEN (from @BotFather) and ADMIN_IDS (your numeric Telegram user ID)
```

Get your numeric Telegram ID from **@userinfobot** if you don't have it handy.

## Running

```bash
python main.py
```

On first run it creates `data/bot.db` (SQLite) and `downloads/` /
`logs/` directories automatically.

## Admin commands

- `/admin` — opens the admin panel (stats, broadcast, ban/unban, maintenance toggle)
- `/grant_premium <user_id> <days|lifetime|revoke>` — typed on purpose,
  not a button, since it changes billing state

## Deploying to Railway

1. Push this folder to a GitHub repo (Railway deploys from Git).
2. On [railway.com](https://railway.com), **New Project → Deploy from GitHub repo** → pick the repo.
   Railway's Nixpacks builder auto-detects Python from `requirements.txt` and
   `runtime.txt`, and uses the included `Procfile` (`worker: python main.py`)
   as the start command.
3. Go to the service's **Variables** tab and add every key from `.env.example`
   (`BOT_TOKEN`, `ADMIN_IDS`, etc.) — Railway injects these as real env vars,
   you don't need a `.env` file in the repo.
4. **Attach a volume** (service → Settings → Volumes → New Volume) mounted at
   `/app/data`. This is the one thing that actually matters: without it,
   `data/bot.db` (your users/downloads/premium status) gets wiped every time
   you redeploy, since Railway's container filesystem is otherwise ephemeral.
5. Deploy. Check the **Deployments → Logs** tab for `Database connected` and
   `Start polling` — that confirms it's alive.
6. The bot has **no plan**, so on the **Free** plan it will sleep when idle
   and miss messages. Either stay on the 30-day Trial (always-on, $5 credit)
   or switch to **Hobby ($5/mo)** before the trial runs out if you want it
   always online.

## Deployment notes

- **Process manager**: run under `systemd`, `supervisord`, or inside Docker
  with `restart: unless-stopped` — the bot handles `SIGINT`/`SIGTERM` for a
  clean shutdown (closes DB, bot session, cancels background tasks) but
  something needs to restart it after a real crash.
- **Scaling**: this uses long polling, which is single-instance. For
  multiple replicas, switch to webhooks and move `daily_usage`/dedup state
  into something shared (e.g. Redis) instead of the current in-memory
  queue/rate-limit structures.
- **Instagram extraction is inherently fragile.** Instagram changes its
  internal endpoints and rate-limits aggressively; yt-dlp needs periodic
  updates (`pip install -U yt-dlp`) to keep working, and server IPs that do
  a lot of extraction can get throttled. Expect to monitor failure rates
  and update the dependency regularly — there's no way around this with any
  unofficial-API approach, including this one.
- **File size limit**: standard bots can send files up to 50 MB. If you need
  larger, you'd need a local Bot API server (Telegram supports this) and a
  higher `MAX_TELEGRAM_FILE_MB`.
- **Backups**: `data/bot.db` is the only state that matters — back it up.

## Testing checklist before going live

- [ ] `/start` renders the welcome menu with all buttons working
- [ ] Pasting a public reel link downloads and sends successfully
- [ ] Pasting a private-post link fails gracefully with a clear message
- [ ] Pasting a non-Instagram link is rejected by the validator
- [ ] Daily quota correctly blocks after `FREE_DAILY_LIMIT` downloads
- [ ] `/admin` is inaccessible to non-admin user IDs
- [ ] Ban → banned user is blocked by middleware → unban restores access
- [ ] Maintenance mode blocks non-admins, admins still get through
- [ ] Broadcast reaches all non-banned users and reports sent/failed counts
- [ ] Killing the process with Ctrl+C logs a clean shutdown, no orphaned tasks
