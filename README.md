# 🛡️ CyberNews Telegram Bot

An async Telegram bot that streams cybersecurity news from 20+ RSS feeds and
freshly published GitHub PoC exploits straight to your chat — with category
filters, full-text search, and bookmarks.

---

## 1. Setup

1. **Create a bot** — message [@BotFather](https://t.me/BotFather), run
   `/newbot`, and copy the **token** it gives you.
2. **Get your Chat ID** — message [@userinfobot](https://t.me/userinfobot); it
   replies with your numeric **Chat ID**.
3. **Fill in `.env`** — copy `.env.example` to `.env` and set the values:
   ```env
   TELEGRAM_TOKEN=123456:ABC-your-token
   CHAT_ID=987654321
   GITHUB_TOKEN=ghp_optional_pat   # optional, raises GitHub rate limits
   ```
4. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```
5. **Run it**
   ```bash
   python bot.py
   ```

> Requires **Python 3.11+**.

---

## 2. Docker

```bash
docker build -t cyberbot .
docker run -d --env-file .env cyberbot
```

To persist the dedup database across restarts, mount a volume:

```bash
docker run -d --env-file .env -v "$PWD/data:/app" cyberbot
```

---

## 3. Commands Reference

| Command | Description |
|---------|-------------|
| `/start` | Welcome message + list of tracked categories |
| `/latest` | Immediately fetch and send latest 3 items per category |
| `/status` | Bot uptime, articles collected today, feeds monitored |
| `/feeds` | List all configured feeds with emoji and category |
| `/digest` | Trigger the daily digest (count per category) |
| `/poc` | Show 5 most recently found PoC repos |
| `/filter` | Show current filter status as an inline toggle keyboard |
| `/filter cve,pentest` | Enable only those categories |
| `/filter all` | Enable all categories |
| `/filter none` | Disable all categories |
| `/search <query>` | Search past articles by keyword (AND logic) |
| `/bookmarks` | List saved bookmarks |
| `/unbookmark <id>` | Remove a bookmark by ID |
| `/clearbookmarks` | Clear all bookmarks (with Yes/No confirmation) |
| `/help` | Show all commands |

Tap the **⭐ Bookmark** button under any article to save it; the button
becomes **✅ Saved**.

---

## 4. Feed Categories

| Category | Covers |
|----------|--------|
| `cve` | Newly published CVEs (NVD) |
| `exploit` | Public exploit releases (Exploit-DB) |
| `bugbounty` | Bug bounty writeups & platform blogs (HackerOne, Bugcrowd, Intigriti) |
| `hacking` | General hacking news (The Hacker News, Krebs, Darknet) |
| `pentest` | Offensive security & pentest tradecraft |
| `defensive` | Blue-team / detection (SANS ISC, Schneier) |
| `malware` | Malware analysis & reporting (Bleeping Computer, Malwarebytes) |
| `threat` | Threat intelligence (Threatpost, Dark Reading) |
| `news` | Broad industry news (SecurityWeek) |
| `research` | Vulnerability research & tooling (Project Zero, PortSwigger, Rapid7, Troy Hunt) |

---

## 5. Features

1. **RSS polling** — Every 30 minutes all feeds are fetched concurrently
   (aiohttp + feedparser), deduplicated against SQLite, and new, filter-matching
   articles are pushed to your chat.
2. **PoC exploit tracker** — Every 2 hours the GitHub Search API is queried for
   newly created CVE proof-of-concept repos; new ones trigger a 🧨 alert.
3. **Category filters** — Per-chat toggles control which categories you receive,
   via inline buttons or `/filter`.
4. **Search** — `/search <query>` runs an AND-logic keyword search over every
   article the bot has seen (title, summary, feed name).
5. **Bookmarks** — Save any article with one tap; list, remove, or clear them.
6. **Publish time** — Every article shows an absolute UTC timestamp plus a
   friendly relative time (e.g. *3 hours ago*). A **daily digest** at 08:00 UTC
   summarizes the day's haul per category.

---

## Project Structure

```
cyberbot/
├── bot.py            # Entry point — commands & callbacks
├── config.py         # Settings & feed list
├── fetcher.py        # Async RSS fetcher
├── db.py             # SQLite deduplication & storage
├── formatter.py      # Message formatting
├── scheduler.py      # APScheduler jobs + send helpers
├── poc_tracker.py    # GitHub PoC exploit tracker
├── .env              # TELEGRAM_TOKEN + CHAT_ID (+ optional GITHUB_TOKEN)
├── requirements.txt
├── Dockerfile
└── README.md
```

### A note on the bookmark button

Telegram caps inline `callback_data` at 64 bytes, which real article URLs
exceed. The bot therefore stores full article details in an in-process registry
and sends a short token (`bookmark:<token>`) in the button. Tokens live for the
lifetime of the running process; restarting the bot invalidates buttons on old
messages (they answer with a friendly "expired" toast).
