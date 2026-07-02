"""Configuration: environment variables, feed list, and runtime settings."""

import os
from dotenv import load_dotenv

load_dotenv()

# --- Secrets / environment ---------------------------------------------------
TELEGRAM_TOKEN: str = os.getenv("TELEGRAM_TOKEN", "")
CHAT_ID: str = os.getenv("CHAT_ID", "")
GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")  # optional

# --- Database ----------------------------------------------------------------
DB_PATH: str = os.getenv("DB_PATH", "cyberbot.db")

# --- RSS feed list -----------------------------------------------------------
FEEDS = [
    # CVE / Exploits
    {"name": "NVD CVE Feed",         "url": "https://nvd.nist.gov/feeds/xml/cve/misc/nvd-rss.xml",               "emoji": "🔴", "category": "cve"},
    {"name": "Exploit-DB",           "url": "https://www.exploit-db.com/rss.xml",                                  "emoji": "💥", "category": "exploit"},

    # Bug Bounty
    {"name": "HackerOne Hacktivity", "url": "https://hackerone.com/hacktivity.rss",                               "emoji": "🎯", "category": "bugbounty"},
    {"name": "Bugcrowd Blog",        "url": "https://www.bugcrowd.com/blog/feed/",                                 "emoji": "🐛", "category": "bugbounty"},
    {"name": "Intigriti Blog",       "url": "https://blog.intigriti.com/feed/",                                    "emoji": "🔍", "category": "bugbounty"},

    # Hacking & News
    {"name": "The Hacker News",      "url": "https://feeds.feedburner.com/TheHackersNews",                         "emoji": "📰", "category": "hacking"},
    {"name": "Krebs on Security",    "url": "https://krebsonsecurity.com/feed/",                                   "emoji": "🕵️", "category": "hacking"},
    {"name": "Darknet.org.uk",       "url": "https://www.darknet.org.uk/feed/",                                    "emoji": "🌑", "category": "hacking"},

    # Pentest / Offensive
    {"name": "Offensive Security",   "url": "https://www.offensive-security.com/feed/",                            "emoji": "⚔️", "category": "pentest"},
    {"name": "PentestMonkey",        "url": "https://pentestmonkey.net/feed",                                      "emoji": "🐒", "category": "pentest"},

    # Defensive / Blue Team
    {"name": "SANS ISC",             "url": "https://isc.sans.edu/rssfeed.xml",                                    "emoji": "🛡️", "category": "defensive"},
    {"name": "Schneier on Security", "url": "https://www.schneier.com/feed/atom/",                                 "emoji": "🔒", "category": "defensive"},

    # Malware
    {"name": "Bleeping Computer",    "url": "https://www.bleepingcomputer.com/feed/",                              "emoji": "💻", "category": "malware"},
    {"name": "Malwarebytes Labs",    "url": "https://blog.malwarebytes.com/feed/",                                 "emoji": "🦠", "category": "malware"},

    # Threat Intel
    {"name": "Threatpost",           "url": "https://threatpost.com/feed/",                                        "emoji": "⚠️", "category": "threat"},
    {"name": "Dark Reading",         "url": "https://www.darkreading.com/rss.xml",                                 "emoji": "📖", "category": "threat"},
    {"name": "SecurityWeek",         "url": "https://feeds.feedburner.com/securityweek",                           "emoji": "📅", "category": "news"},

    # Research & Tools
    {"name": "Google Project Zero",  "url": "https://googleprojectzero.blogspot.com/feeds/posts/default",          "emoji": "🧪", "category": "research"},
    {"name": "PortSwigger Research", "url": "https://portswigger.net/research/rss",                                "emoji": "🕷️", "category": "research"},
    {"name": "Rapid7 Blog",          "url": "https://blog.rapid7.com/rss/",                                        "emoji": "🚀", "category": "research"},
    {"name": "Troy Hunt Blog",       "url": "https://www.troyhunt.com/rss/",                                       "emoji": "🔐", "category": "research"},
]

# --- Runtime tuning ----------------------------------------------------------
FETCH_INTERVAL_MINUTES = 5   # How often to poll feeds
POC_INTERVAL_MINUTES   = 120  # How often to poll GitHub for PoC repos
MAX_ITEMS_PER_FEED     = 5    # Max new items to send per feed per cycle
SEND_DELAY_SECONDS     = 1.5  # Delay between Telegram messages to avoid flood limits
DIGEST_HOUR_UTC        = 8    # Hour (UTC) for the daily digest


def all_categories() -> list[str]:
    """Return the de-duplicated, order-preserving list of all feed categories."""
    seen: set[str] = set()
    cats: list[str] = []
    for feed in FEEDS:
        cat = feed["category"]
        if cat not in seen:
            seen.add(cat)
            cats.append(cat)
    return cats


def category_emoji(category: str) -> str:
    """Return the emoji associated with the first feed in a category, or a default."""
    for feed in FEEDS:
        if feed["category"] == category:
            return feed["emoji"]
    return "📡"
