"""CyberNews Telegram bot — entry point, command handlers, and callbacks."""

import asyncio
import html
import logging
from datetime import datetime, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

import db
import fetcher
import scheduler as jobs
from config import (
    CHAT_ID,
    FEEDS,
    TELEGRAM_TOKEN,
    all_categories,
    category_emoji,
)
from formatter import format_publish_time, resolve_bookmark

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("cyberbot")

START_TIME = datetime.now(timezone.utc)


# --- helpers -----------------------------------------------------------------
def _uptime() -> str:
    """Return a human-friendly uptime string since process start."""
    delta = datetime.now(timezone.utc) - START_TIME
    secs = int(delta.total_seconds())
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def _filter_keyboard(chat_id: str) -> InlineKeyboardMarkup:
    """Build the toggle keyboard reflecting a user's current filter status."""
    status = db.get_filter_status(chat_id)
    rows = []
    for cat in all_categories():
        mark = "✅" if status[cat] else "❌"
        rows.append(
            [InlineKeyboardButton(
                f"{category_emoji(cat)} {cat} {mark}",
                callback_data=f"filter_toggle:{cat}",
            )]
        )
    return InlineKeyboardMarkup(rows)


def _filter_text(chat_id: str) -> str:
    """Build the textual filter-status block."""
    status = db.get_filter_status(chat_id)
    lines = ["⚙️ <b>Your Active Feed Filters</b>", ""]
    for cat in all_categories():
        mark = "✅" if status[cat] else "❌"
        lines.append(f"{category_emoji(cat)} {cat} {mark}")
    lines.append("")
    lines.append("Tap to toggle, or use /filter &lt;categories&gt;")
    return "\n".join(lines)


# --- commands ----------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Welcome message and the list of tracked categories."""
    cats = ", ".join(all_categories())
    text = (
        "👋 <b>Welcome to CyberNews Bot!</b>\n\n"
        "I monitor cybersecurity RSS feeds and GitHub for fresh PoC exploits, "
        "then push them straight to this chat.\n\n"
        f"📡 <b>Tracked categories:</b>\n{html.escape(cats)}\n\n"
        "Use /help to see everything I can do."
    )
    await update.message.reply_html(text, disable_web_page_preview=True)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the full command reference."""
    text = (
        "🛠 <b>CyberNews Bot — Commands</b>\n\n"
        "/start — Welcome &amp; tracked categories\n"
        "/latest — Latest 3 items per category now\n"
        "/status — Uptime, articles today, feeds\n"
        "/feeds — List all configured feeds\n"
        "/digest — Trigger the daily digest\n"
        "/poc — 5 most recent PoC repos\n"
        "/filter — Show filter toggles\n"
        "/filter cve,pentest — Enable only those\n"
        "/filter all — Enable all categories\n"
        "/filter none — Disable all categories\n"
        "/search &lt;query&gt; — Search past articles\n"
        "/bookmarks — List saved bookmarks\n"
        "/unbookmark &lt;id&gt; — Remove a bookmark\n"
        "/clearbookmarks — Clear all bookmarks\n"
        "/help — This message"
    )
    await update.message.reply_html(text, disable_web_page_preview=True)


async def cmd_latest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fetch immediately and send the latest 3 items per enabled category."""
    chat = update.effective_chat
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
    await update.message.reply_html("⏳ Fetching the latest items…")

    enabled = set(db.get_user_categories(str(chat.id)))
    items = await fetcher.fetch_all(only_new=False)

    per_cat: dict[str, int] = {}
    sent = 0
    for item in items:
        cat = item["category"]
        if cat not in enabled:
            continue
        if per_cat.get(cat, 0) >= 3:
            continue
        per_cat[cat] = per_cat.get(cat, 0) + 1
        db.mark_seen(
            item["url"], item["title"], item["summary"],
            item["feed_name"], item["category"], item["published_at"],
        )
        await jobs.send_article(context.bot, item, chat_id=str(chat.id))
        sent += 1
        await asyncio.sleep(0.5)

    if sent == 0:
        await update.message.reply_html("❌ No items found for your active categories.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Report uptime, articles collected today, and feed count."""
    text = (
        "📈 <b>Bot Status</b>\n\n"
        f"⏱ Uptime: {_uptime()}\n"
        f"📰 Articles today: {db.count_today()}\n"
        f"📡 Feeds monitored: {len(FEEDS)}\n"
        f"🗂 Categories: {len(all_categories())}"
    )
    await update.message.reply_html(text)


async def cmd_feeds(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List every configured feed with its emoji and category."""
    lines = ["📡 <b>Configured Feeds</b>", ""]
    for feed in FEEDS:
        lines.append(
            f"{feed['emoji']} <b>{html.escape(feed['name'])}</b> "
            f"<i>[{feed['category']}]</i>"
        )
    await update.message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manually trigger the daily digest."""
    await jobs.send_daily_digest(context.bot)


async def cmd_poc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the 5 most recently discovered PoC repositories."""
    repos = db.get_recent_poc(5)
    if not repos:
        await update.message.reply_html("📭 No PoC repos recorded yet.")
        return
    lines = ["🧨 <b>Recent PoC Exploits</b>", ""]
    for i, repo in enumerate(repos, 1):
        headline = repo["cve_id"] or repo["repo_name"]
        lines.append(
            f"{i}. 🔴 <b>{html.escape(headline)}</b>\n"
            f"   📦 <a href=\"{html.escape(repo['url'], quote=True)}\">"
            f"{html.escape(repo['repo_name'])}</a> · ⭐ {repo['stars']}\n"
            f"   {format_publish_time(repo['fetched_at'])}"
        )
    await update.message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def cmd_filter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show or update category filters."""
    chat_id = str(update.effective_chat.id)
    args = context.args
    valid = set(all_categories())

    if not args:
        await update.message.reply_html(
            _filter_text(chat_id), reply_markup=_filter_keyboard(chat_id)
        )
        return

    arg = " ".join(args).lower().strip()
    if arg == "all":
        db.set_user_categories(chat_id, list(valid))
        await update.message.reply_html("✅ All categories enabled.",
                                        reply_markup=_filter_keyboard(chat_id))
        return
    if arg == "none":
        db.set_user_categories(chat_id, [])
        await update.message.reply_html("🚫 All categories disabled.",
                                        reply_markup=_filter_keyboard(chat_id))
        return

    requested = [c.strip() for c in arg.replace(" ", ",").split(",") if c.strip()]
    selected = [c for c in requested if c in valid]
    unknown = [c for c in requested if c not in valid]
    if not selected:
        await update.message.reply_html(
            "⚠️ No valid categories given.\n"
            f"Valid: {html.escape(', '.join(sorted(valid)))}"
        )
        return
    db.set_user_categories(chat_id, selected)
    msg = f"✅ Active categories: {html.escape(', '.join(selected))}"
    if unknown:
        msg += f"\n⚠️ Ignored unknown: {html.escape(', '.join(unknown))}"
    await update.message.reply_html(msg, reply_markup=_filter_keyboard(chat_id))


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Search previously collected articles by keyword."""
    chat = update.effective_chat
    if not context.args:
        await update.message.reply_html("ℹ️ Usage: <code>/search &lt;query&gt;</code>")
        return

    query = " ".join(context.args)
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
    results = db.search_articles(query, limit=10)

    if not results:
        await update.message.reply_html(f"❌ No results found for: {html.escape(query)}")
        return

    lines = [
        f"🔎 <b>Search Results for \"{html.escape(query)}\"</b>",
        f"Found {len(results)} result(s)",
        "",
    ]
    for i, row in enumerate(results, 1):
        emoji = category_emoji(row["category"])
        lines.append(
            f"{i}. {emoji} <b>{html.escape(row['title'])}</b>\n"
            f"   📂 {html.escape(row['feed_name'])} | 📅 {html.escape(row['published_at'] or 'Unknown')}\n"
            f"   🔗 <a href=\"{html.escape(row['url'], quote=True)}\">Read More</a>"
        )
    await update.message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def cmd_bookmarks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List the user's saved bookmarks."""
    chat_id = str(update.effective_chat.id)
    marks = db.get_bookmarks(chat_id)
    if not marks:
        await update.message.reply_html("📭 You have no bookmarks yet.")
        return
    lines = [f"⭐ <b>Your Bookmarks</b> ({len(marks)} saved)", ""]
    for i, m in enumerate(marks, 1):
        lines.append(
            f"{i}. {category_emoji(m['category'])} <b>{html.escape(m['title'])}</b>\n"
            f"   📂 {html.escape(m['feed_name'])} | 📅 {html.escape(str(m['saved_at']))}\n"
            f"   🔗 <a href=\"{html.escape(m['url'], quote=True)}\">Read More</a>\n"
            f"   Remove: /unbookmark {m['id']}"
        )
    await update.message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def cmd_unbookmark(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Remove a single bookmark by its id."""
    chat_id = str(update.effective_chat.id)
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_html("ℹ️ Usage: <code>/unbookmark &lt;id&gt;</code>")
        return
    db.remove_bookmark(chat_id, int(context.args[0]))
    await update.message.reply_html(f"🗑 Removed bookmark #{context.args[0]} (if it existed).")


async def cmd_clearbookmarks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Ask for confirmation before clearing all bookmarks."""
    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ Yes", callback_data="clearbookmarks_confirm"),
            InlineKeyboardButton("❌ No", callback_data="clearbookmarks_cancel"),
        ]]
    )
    await update.message.reply_html(
        "⚠️ Clear <b>all</b> your bookmarks? This cannot be undone.",
        reply_markup=keyboard,
    )


# --- callbacks ---------------------------------------------------------------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route all inline-button callbacks."""
    query = update.callback_query
    data = query.data or ""
    chat_id = str(query.message.chat.id)

    if data.startswith("bookmark:"):
        token = data.split(":", 1)[1]
        item = resolve_bookmark(token)
        if item is None:
            await query.answer("⚠️ This bookmark link expired.", show_alert=False)
            return
        db.add_bookmark(chat_id, item["url"], item["title"],
                        item["feed_name"], item["category"])
        await query.answer("⭐ Bookmarked!", show_alert=False)
        try:
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("✅ Saved", callback_data="noop")]]
                )
            )
        except Exception:  # noqa: BLE001 - markup may be unchanged
            pass
        return

    if data.startswith("filter_toggle:"):
        cat = data.split(":", 1)[1]
        status = db.get_filter_status(chat_id)
        new_state = not status.get(cat, False)
        db.toggle_category(chat_id, cat, new_state)
        await query.answer(f"{cat}: {'on' if new_state else 'off'}")
        try:
            await query.edit_message_text(
                _filter_text(chat_id),
                parse_mode=ParseMode.HTML,
                reply_markup=_filter_keyboard(chat_id),
            )
        except Exception:  # noqa: BLE001
            pass
        return

    if data == "clearbookmarks_confirm":
        db.clear_bookmarks(chat_id)
        await query.answer("Cleared")
        await query.edit_message_text("🗑 All bookmarks cleared.")
        return

    if data == "clearbookmarks_cancel":
        await query.answer("Cancelled")
        await query.edit_message_text("👍 Kept your bookmarks.")
        return

    # Inert buttons (e.g. the "Saved" badge).
    await query.answer()


# --- error handler -----------------------------------------------------------
async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Global error handler so the bot never crashes on an exception."""
    logger.error("Unhandled exception: %s", context.error, exc_info=context.error)


# --- startup -----------------------------------------------------------------
async def post_init(application: Application) -> None:
    """Initialise the DB and start the scheduler once the app is up."""
    db.init_db()
    application.bot_data["scheduler"] = jobs.setup_scheduler(application.bot)
    logger.info("CyberNews bot ready. Target chat: %s", CHAT_ID)


def build_application() -> Application:
    """Construct the telegram Application with all handlers registered."""
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN is not set. Fill in your .env file.")
    if not CHAT_ID:
        raise RuntimeError("CHAT_ID is not set. Fill in your .env file.")

    app = Application.builder().token(TELEGRAM_TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("latest", cmd_latest))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("feeds", cmd_feeds))
    app.add_handler(CommandHandler("digest", cmd_digest))
    app.add_handler(CommandHandler("poc", cmd_poc))
    app.add_handler(CommandHandler("filter", cmd_filter))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CommandHandler("bookmarks", cmd_bookmarks))
    app.add_handler(CommandHandler("unbookmark", cmd_unbookmark))
    app.add_handler(CommandHandler("clearbookmarks", cmd_clearbookmarks))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    """Build and run the bot until interrupted."""
    app = build_application()
    logger.info("Starting CyberNews bot (polling)…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
