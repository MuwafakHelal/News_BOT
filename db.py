"""SQLite persistence layer: deduplication, filters, bookmarks, and PoC repos.

A single module-level connection is used. The bot runs in one event loop /
thread, and SQLite calls here are short, so ``check_same_thread=False`` plus a
lock keeps things safe even if APScheduler invokes from a worker.
"""

import logging
import sqlite3
import threading
from typing import Optional

from config import DB_PATH, all_categories

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None


def get_conn() -> sqlite3.Connection:
    """Return the shared SQLite connection, creating it on first use."""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
    return _conn


def init_db() -> None:
    """Create all tables if they do not already exist."""
    conn = get_conn()
    with _lock:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen_items (
                url          TEXT PRIMARY KEY,
                title        TEXT,
                summary      TEXT,
                feed_name    TEXT,
                category     TEXT,
                published_at TEXT,
                fetched_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS poc_repos (
                url        TEXT PRIMARY KEY,
                cve_id     TEXT,
                repo_name  TEXT,
                stars      INTEGER,
                fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS user_filters (
                chat_id  TEXT,
                category TEXT,
                enabled  INTEGER DEFAULT 1,
                PRIMARY KEY (chat_id, category)
            );

            CREATE TABLE IF NOT EXISTS bookmarks (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id   TEXT,
                url       TEXT,
                title     TEXT,
                feed_name TEXT,
                category  TEXT,
                saved_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(chat_id, url)
            );
            """
        )
        conn.commit()
    logger.info("Database initialised at %s", DB_PATH)


# --- seen_items --------------------------------------------------------------
def is_seen(url: str) -> bool:
    """Return True if the article URL has already been recorded."""
    conn = get_conn()
    with _lock:
        cur = conn.execute("SELECT 1 FROM seen_items WHERE url = ?", (url,))
        return cur.fetchone() is not None


def mark_seen(
    url: str,
    title: str,
    summary: str,
    feed_name: str,
    category: str,
    published_at: str,
) -> None:
    """Record an article so it is never sent twice."""
    conn = get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO seen_items
               (url, title, summary, feed_name, category, published_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (url, title, summary, feed_name, category, published_at),
        )
        conn.commit()


def search_articles(query: str, limit: int = 10) -> list[dict]:
    """AND-logic multi-word LIKE search over title, summary, and feed_name.

    Each whitespace-separated term must appear (case-insensitively) in at least
    one of the searchable columns. Results are ordered newest first.
    """
    terms = [t for t in query.split() if t]
    if not terms:
        return []
    clauses = []
    params: list[str] = []
    for term in terms:
        clauses.append("(title LIKE ? OR summary LIKE ? OR feed_name LIKE ?)")
        like = f"%{term}%"
        params.extend([like, like, like])
    where = " AND ".join(clauses)
    params.append(str(limit))
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            f"""SELECT url, title, summary, feed_name, category, published_at, fetched_at
                FROM seen_items
                WHERE {where}
                ORDER BY fetched_at DESC
                LIMIT ?""",
            params,
        )
        return [dict(row) for row in cur.fetchall()]


def count_today() -> int:
    """Return the number of articles fetched today (UTC date)."""
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            "SELECT COUNT(*) AS n FROM seen_items WHERE date(fetched_at) = date('now')"
        )
        return int(cur.fetchone()["n"])


def digest_counts() -> list[dict]:
    """Return per-category counts of articles fetched today."""
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            """SELECT category, COUNT(*) AS n
               FROM seen_items
               WHERE date(fetched_at) = date('now')
               GROUP BY category
               ORDER BY n DESC"""
        )
        return [dict(row) for row in cur.fetchall()]


# --- user_filters ------------------------------------------------------------
def get_user_categories(chat_id: str) -> list[str]:
    """Return the enabled categories for a user, or all categories if unset."""
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            "SELECT category, enabled FROM user_filters WHERE chat_id = ?",
            (str(chat_id),),
        )
        rows = cur.fetchall()
    if not rows:
        return all_categories()
    return [row["category"] for row in rows if row["enabled"]]


def set_user_categories(chat_id: str, categories: list[str]) -> None:
    """Replace a user's filter preferences so only ``categories`` are enabled."""
    chat_id = str(chat_id)
    enabled = set(categories)
    conn = get_conn()
    with _lock:
        for cat in all_categories():
            conn.execute(
                """INSERT INTO user_filters (chat_id, category, enabled)
                   VALUES (?, ?, ?)
                   ON CONFLICT(chat_id, category) DO UPDATE SET enabled = excluded.enabled""",
                (chat_id, cat, 1 if cat in enabled else 0),
            )
        conn.commit()


def toggle_category(chat_id: str, category: str, enabled: bool) -> None:
    """Enable or disable a single category for a user."""
    conn = get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO user_filters (chat_id, category, enabled)
               VALUES (?, ?, ?)
               ON CONFLICT(chat_id, category) DO UPDATE SET enabled = excluded.enabled""",
            (str(chat_id), category, 1 if enabled else 0),
        )
        conn.commit()


def get_filter_status(chat_id: str) -> dict[str, bool]:
    """Return {category: enabled} for every known category for a user."""
    enabled = set(get_user_categories(chat_id))
    return {cat: (cat in enabled) for cat in all_categories()}


# --- bookmarks ---------------------------------------------------------------
def add_bookmark(chat_id: str, url: str, title: str, feed_name: str, category: str) -> None:
    """Save a bookmark for a user; duplicates are silently ignored."""
    conn = get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO bookmarks (chat_id, url, title, feed_name, category)
               VALUES (?, ?, ?, ?, ?)""",
            (str(chat_id), url, title, feed_name, category),
        )
        conn.commit()


def get_bookmarks(chat_id: str) -> list[dict]:
    """Return a user's bookmarks, newest first."""
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            """SELECT id, url, title, feed_name, category, saved_at
               FROM bookmarks WHERE chat_id = ?
               ORDER BY saved_at DESC""",
            (str(chat_id),),
        )
        return [dict(row) for row in cur.fetchall()]


def remove_bookmark(chat_id: str, bookmark_id: int) -> None:
    """Remove a single bookmark by its row id for a given user."""
    conn = get_conn()
    with _lock:
        conn.execute(
            "DELETE FROM bookmarks WHERE chat_id = ? AND id = ?",
            (str(chat_id), int(bookmark_id)),
        )
        conn.commit()


def clear_bookmarks(chat_id: str) -> None:
    """Delete all bookmarks for a user."""
    conn = get_conn()
    with _lock:
        conn.execute("DELETE FROM bookmarks WHERE chat_id = ?", (str(chat_id),))
        conn.commit()


# --- poc_repos ---------------------------------------------------------------
def add_poc_repo(url: str, cve_id: str, repo_name: str, stars: int) -> None:
    """Record a discovered PoC exploit repository."""
    conn = get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO poc_repos (url, cve_id, repo_name, stars)
               VALUES (?, ?, ?, ?)""",
            (url, cve_id, repo_name, int(stars)),
        )
        conn.commit()


def is_poc_seen(url: str) -> bool:
    """Return True if a PoC repo URL has already been recorded."""
    conn = get_conn()
    with _lock:
        cur = conn.execute("SELECT 1 FROM poc_repos WHERE url = ?", (url,))
        return cur.fetchone() is not None


def get_recent_poc(limit: int = 5) -> list[dict]:
    """Return the most recently discovered PoC repos, newest first."""
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            """SELECT url, cve_id, repo_name, stars, fetched_at
               FROM poc_repos ORDER BY fetched_at DESC LIMIT ?""",
            (int(limit),),
        )
        return [dict(row) for row in cur.fetchall()]
