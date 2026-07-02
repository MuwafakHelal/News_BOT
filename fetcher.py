"""Asynchronous RSS fetching and parsing.

All feeds are fetched concurrently with aiohttp; parsing is delegated to
feedparser in a thread executor so it never blocks the event loop. Errors are
logged and swallowed so one bad feed cannot break a cycle.
"""

import asyncio
import logging
import warnings
from typing import Optional

import aiohttp
import feedparser
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

# Feed titles/snippets are short and sometimes look like filenames/URLs to bs4.
warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)

import db
from config import FEEDS

logger = logging.getLogger(__name__)

FETCH_TIMEOUT = aiohttp.ClientTimeout(total=10)
USER_AGENT = "CyberNewsBot/1.0 (+https://github.com/)"


def _strip_html(raw: str) -> str:
    """Return plain text with all HTML tags removed and whitespace collapsed."""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(separator=" ")
    return " ".join(text.split())


def _is_image_url(url: str) -> bool:
    """Heuristic: True if the URL looks like a directly sendable image."""
    if not url:
        return False
    low = url.lower().split("?")[0]
    return low.startswith("http") and low.endswith(
        (".jpg", ".jpeg", ".png", ".webp", ".gif")
    )


def _extract_image(entry, *raw_html: str) -> str:
    """Find the best representative image URL for a feed entry.

    Checks, in order: media:content, media:thumbnail, enclosures/links with an
    image type, then the first ``<img>`` found in the entry's HTML body.
    Returns an empty string if nothing usable is found.
    """
    # media:content
    for media in entry.get("media_content", []) or []:
        url = media.get("url", "")
        if url and (media.get("medium") == "image" or _is_image_url(url)):
            return url
    # media:thumbnail
    for thumb in entry.get("media_thumbnail", []) or []:
        if thumb.get("url"):
            return thumb["url"]
    # enclosures / links
    for link in entry.get("links", []) or []:
        if link.get("rel") == "enclosure" and "image" in (link.get("type") or ""):
            if link.get("href"):
                return link["href"]
    for enc in entry.get("enclosures", []) or []:
        if "image" in (enc.get("type") or "") and enc.get("href"):
            return enc["href"]
    # first <img> in any HTML body
    for html_block in raw_html:
        if not html_block:
            continue
        img = BeautifulSoup(html_block, "html.parser").find("img")
        if img and img.get("src"):
            return img["src"]
    return ""


def _parse_feed(content: bytes, feed: dict, only_new: bool) -> list[dict]:
    """Parse raw feed bytes into a list of normalized article dicts.

    Runs inside an executor (feedparser is synchronous). When ``only_new`` is
    True, entries already present in the DB are skipped.
    """
    parsed = feedparser.parse(content)
    items: list[dict] = []
    for entry in parsed.entries:
        link = entry.get("link", "").strip()
        if not link:
            continue
        if only_new and db.is_seen(link):
            continue
        raw_summary = entry.get("summary", entry.get("description", "")) or ""
        raw_content = ""
        if entry.get("content"):
            raw_content = entry["content"][0].get("value", "") if entry["content"] else ""
        title = _strip_html(entry.get("title", "")) or "(no title)"
        summary = _strip_html(raw_summary)
        published = entry.get("published", entry.get("updated", "")) or ""
        image_url = _extract_image(entry, raw_content, raw_summary)
        items.append(
            {
                "title": title,
                "url": link,
                "summary": summary,
                "feed_name": feed["name"],
                "category": feed["category"],
                "emoji": feed["emoji"],
                "published_at": published,
                "image_url": image_url,
            }
        )
    return items


async def _fetch_one(
    session: aiohttp.ClientSession, feed: dict, only_new: bool
) -> list[dict]:
    """Fetch and parse a single feed; never raises."""
    try:
        async with session.get(feed["url"]) as resp:
            if resp.status != 200:
                logger.warning("Feed %s returned HTTP %s", feed["name"], resp.status)
                return []
            content = await resp.read()
    except asyncio.TimeoutError:
        logger.warning("Timeout fetching feed %s", feed["name"])
        return []
    except Exception as exc:  # noqa: BLE001 - feeds must never crash the bot
        logger.warning("Error fetching feed %s: %s", feed["name"], exc)
        return []

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, _parse_feed, content, feed, only_new)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Error parsing feed %s: %s", feed["name"], exc)
        return []


async def fetch_all(only_new: bool = True, feeds: Optional[list[dict]] = None) -> list[dict]:
    """Fetch every configured feed concurrently and return new article dicts.

    Args:
        only_new: When True, drop entries already recorded in ``seen_items``.
        feeds: Optional subset of feeds to fetch (defaults to all).
    """
    feeds = feeds if feeds is not None else FEEDS
    headers = {"User-Agent": USER_AGENT}
    async with aiohttp.ClientSession(timeout=FETCH_TIMEOUT, headers=headers) as session:
        tasks = [_fetch_one(session, feed, only_new) for feed in feeds]
        results = await asyncio.gather(*tasks)
    items: list[dict] = []
    for chunk in results:
        items.extend(chunk)
    logger.info("Fetched %d %s items across %d feeds",
                len(items), "new" if only_new else "total", len(feeds))
    return items
