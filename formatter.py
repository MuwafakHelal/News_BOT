"""Message formatting helpers and the inline-bookmark token registry.

Telegram limits ``callback_data`` to 64 bytes, which real article URLs blow
past easily. To keep the bookmark button working while staying faithful to the
spec's data model, full article details are stored in an in-process registry
and the button carries a short token (``bookmark:<token>``).
"""

import html
import itertools
import logging
from datetime import datetime, timezone

from dateutil import parser as dateparser
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

logger = logging.getLogger(__name__)

# token -> {url, title, feed_name, category}
_bookmark_registry: dict[str, dict] = {}
_counter = itertools.count(1)


def register_bookmark(item: dict) -> str:
    """Store article details for a bookmark button and return its short token."""
    token = str(next(_counter))
    _bookmark_registry[token] = {
        "url": item["url"],
        "title": item["title"][:50],
        "feed_name": item["feed_name"],
        "category": item["category"],
    }
    return token


def resolve_bookmark(token: str) -> dict | None:
    """Return the article details previously stored for a bookmark token."""
    return _bookmark_registry.get(token)


def format_publish_time(published_str: str) -> str:
    """Format an RSS date string with an absolute and relative timestamp.

    Returns e.g. ``📅 Jun 14, 2025 at 14:32 UTC  ·  3 hours ago`` or
    ``📅 Unknown date`` if the input cannot be parsed.
    """
    if not published_str:
        return "📅 Unknown date"
    try:
        dt = dateparser.parse(published_str)
    except (ValueError, OverflowError, TypeError):
        return "📅 Unknown date"
    if dt is None:
        return "📅 Unknown date"

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_utc = dt.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)

    absolute = dt_utc.strftime("%b %d, %Y at %H:%M UTC")

    delta = now - dt_utc
    seconds = delta.total_seconds()
    if seconds < 0:
        relative = "just now"
    elif seconds < 3600:
        minutes = max(1, int(seconds // 60))
        relative = f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    elif seconds < 86400:
        hours = int(seconds // 3600)
        relative = f"{hours} hour{'s' if hours != 1 else ''} ago"
    elif seconds < 604800:
        days = int(seconds // 86400)
        relative = f"{days} day{'s' if days != 1 else ''} ago"
    else:
        relative = f"on {dt_utc.strftime('%b %d, %Y')}"

    return f"📅 {absolute}  ·  {relative}"


def _esc(text: str) -> str:
    """HTML-escape text for Telegram's HTML parse mode."""
    return html.escape(text or "", quote=False)


def format_article(item: dict) -> tuple[str, InlineKeyboardMarkup]:
    """Build the HTML message and inline keyboard for a single article.

    Returns a ``(message_text, reply_markup)`` tuple. The keyboard holds one
    ``⭐ Bookmark`` button whose callback data is ``bookmark:<token>``.
    """
    summary = item.get("summary", "")
    if len(summary) > 300:
        summary = summary[:300] + "..."

    text = (
        f"{item['emoji']} <b>[{item['category'].upper()}] {_esc(item['feed_name'])}</b>\n\n"
        f"📌 <b>{_esc(item['title'])}</b>\n\n"
        f"📝 {_esc(summary)}\n\n"
        f"{format_publish_time(item.get('published_at', ''))}\n"
        f"🔗 <a href=\"{html.escape(item['url'], quote=True)}\">Read More</a>"
    )

    token = register_bookmark(item)
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⭐ Bookmark", callback_data=f"bookmark:{token}")]]
    )
    return text, keyboard


def format_poc(repo: dict) -> str:
    """Build the HTML alert message for a newly discovered PoC exploit repo."""
    description = (repo.get("description") or "")[:200]
    topics = repo.get("topics") or []
    topics_str = ", ".join(topics) if topics else "none"
    headline = repo.get("cve_id") or repo.get("full_name", "Unknown")

    return (
        "🧨 <b>NEW PoC EXPLOIT DETECTED</b>\n\n"
        f"🔴 <b>{_esc(headline)}</b>\n"
        f"📦 Repo: <a href=\"{html.escape(repo['html_url'], quote=True)}\">"
        f"{_esc(repo['full_name'])}</a>\n"
        f"⭐ Stars: {repo.get('stargazers_count', 0)}\n"
        f"📝 {_esc(description)}\n"
        f"{format_publish_time(repo.get('created_at', ''))}\n"
        f"🏷 Topics: {_esc(topics_str)}"
    )
