"""Scheduled jobs and the shared Telegram send helpers.

Exposes ``fetch_and_send``, ``check_poc_exploits``, and ``send_daily_digest``
which are also reused by interactive commands in ``bot.py``. ``setup_scheduler``
registers them on an ``AsyncIOScheduler``.
"""

import asyncio
import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import BadRequest, RetryAfter, TelegramError

import db
import fetcher
import poc_tracker
from config import (
    CHAT_ID,
    DIGEST_HOUR_UTC,
    FETCH_INTERVAL_MINUTES,
    MAX_ITEMS_PER_FEED,
    POC_INTERVAL_MINUTES,
    SEND_DELAY_SECONDS,
    category_emoji,
)
from formatter import format_article, format_poc

logger = logging.getLogger(__name__)


async def safe_send(bot: Bot, text: str, reply_markup=None) -> None:
    """Send an HTML message to CHAT_ID, honouring Telegram flood limits (429)."""
    for attempt in range(3):
        try:
            await bot.send_message(
                chat_id=CHAT_ID,
                text=text,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            return
        except RetryAfter as exc:
            wait = int(getattr(exc, "retry_after", 1)) + 1
            logger.warning("Rate limited; waiting %s s before retry", wait)
            await asyncio.sleep(wait)
        except TelegramError as exc:
            logger.error("Telegram send failed: %s", exc)
            return
    logger.error("Giving up sending message after retries")


async def send_article(bot: Bot, item: dict, chat_id: str | None = None) -> None:
    """Send a single article as a photo+caption, falling back to text.

    If the item carries an ``image_url`` the article is sent with
    ``sendPhoto`` (caption capped at Telegram's 1024-char limit). When no image
    exists, or the image fails to load, it is sent as a text message with the
    link's web-page preview enabled so an image can still surface. Honours
    Telegram flood limits (429).
    """
    chat_id = chat_id or CHAT_ID
    text, markup = format_article(item)
    image_url = item.get("image_url") or ""

    for attempt in range(3):
        try:
            if image_url and len(text) <= 1024:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=image_url,
                    caption=text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            else:
                await bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=False,
                )
            return
        except RetryAfter as exc:
            wait = int(getattr(exc, "retry_after", 1)) + 1
            logger.warning("Rate limited; waiting %s s before retry", wait)
            await asyncio.sleep(wait)
        except BadRequest as exc:
            # Image URL was unreachable/unsupported — retry once as plain text.
            logger.warning("Photo send failed (%s); falling back to text", exc)
            image_url = ""
        except TelegramError as exc:
            logger.error("Article send failed: %s", exc)
            return
    logger.error("Giving up sending article after retries")


async def fetch_and_send(bot: Bot) -> int:
    """Poll all feeds and push new, filter-matching articles to the chat.

    Respects the chat's category filters and the per-feed item cap. Returns the
    number of articles sent.
    """
    enabled = set(db.get_user_categories(CHAT_ID))
    items = await fetcher.fetch_all(only_new=True)

    per_feed: dict[str, int] = {}
    sent = 0
    for item in items:
        # Always record so it is never re-sent, even if filtered out now.
        db.mark_seen(
            item["url"], item["title"], item["summary"],
            item["feed_name"], item["category"], item["published_at"],
        )
        if item["category"] not in enabled:
            continue
        if per_feed.get(item["feed_name"], 0) >= MAX_ITEMS_PER_FEED:
            continue
        per_feed[item["feed_name"]] = per_feed.get(item["feed_name"], 0) + 1

        await send_article(bot, item)
        sent += 1
        await asyncio.sleep(SEND_DELAY_SECONDS)

    logger.info("fetch_and_send: sent %d articles", sent)
    return sent


async def check_poc_exploits(bot: Bot) -> int:
    """Search GitHub for new PoC repos and alert the chat. Returns count sent."""
    try:
        repos = await poc_tracker.find_new_poc()
    except Exception as exc:  # noqa: BLE001
        logger.error("PoC tracker failed: %s", exc)
        return 0

    sent = 0
    for repo in repos:
        await safe_send(bot, format_poc(repo))
        sent += 1
        await asyncio.sleep(SEND_DELAY_SECONDS)
    logger.info("check_poc_exploits: sent %d alerts", sent)
    return sent


async def send_daily_digest(bot: Bot) -> None:
    """Send a summary of how many articles were collected today, by category."""
    counts = db.digest_counts()
    total = sum(row["n"] for row in counts)
    lines = ["📊 <b>Daily CyberNews Digest</b>", ""]
    if not counts:
        lines.append("No new articles in the last 24 hours.")
    else:
        lines.append(f"Collected <b>{total}</b> articles today:\n")
        for row in counts:
            cat = row["category"]
            lines.append(f"{category_emoji(cat)} <b>{cat}</b>: {row['n']}")
    await safe_send(bot, "\n".join(lines))


def setup_scheduler(bot: Bot) -> AsyncIOScheduler:
    """Create and start the AsyncIOScheduler with all recurring jobs."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    now = datetime.now(scheduler.timezone)
    # Run an initial fetch shortly after launch instead of waiting a full cycle.
    scheduler.add_job(
        fetch_and_send, "interval", minutes=FETCH_INTERVAL_MINUTES,
        args=[bot], id="rss_polling", max_instances=1, coalesce=True,
        next_run_time=now + timedelta(seconds=10),
    )
    scheduler.add_job(
        check_poc_exploits, "interval", minutes=POC_INTERVAL_MINUTES,
        args=[bot], id="poc_tracker", max_instances=1, coalesce=True,
        next_run_time=now + timedelta(seconds=30),
    )
    scheduler.add_job(
        send_daily_digest, "cron", hour=DIGEST_HOUR_UTC, minute=0,
        args=[bot], id="daily_digest",
    )
    scheduler.start()
    logger.info(
        "Scheduler started: RSS every %dm, PoC every %dm, digest at %02d:00 UTC",
        FETCH_INTERVAL_MINUTES, POC_INTERVAL_MINUTES, DIGEST_HOUR_UTC,
    )
    return scheduler
