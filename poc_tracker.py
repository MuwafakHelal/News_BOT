"""GitHub proof-of-concept exploit tracker.

Searches GitHub for newly created repositories that look like CVE PoCs,
de-duplicates against the local DB, and returns the freshly discovered ones.
"""

import asyncio
import logging
import re
from typing import Optional

import aiohttp

import db
from config import GITHUB_TOKEN

logger = logging.getLogger(__name__)

SEARCH_URL = "https://api.github.com/search/repositories"
CVE_REGEX = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)
MAX_PAGES = 3
PER_PAGE = 30
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)

QUERIES = [
    "CVE-2024 OR CVE-2025 in:name,description",
    "proof-of-concept exploit CVE",
]


def _headers() -> dict:
    """Build request headers, adding auth if a GITHUB_TOKEN is configured."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "CyberNewsBot/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


def _extract_cve(*texts: Optional[str]) -> Optional[str]:
    """Return the first CVE id found across the given texts, upper-cased."""
    for text in texts:
        if not text:
            continue
        match = CVE_REGEX.search(text)
        if match:
            return match.group(0).upper()
    return None


async def _search(session: aiohttp.ClientSession, query: str) -> list[dict]:
    """Run one GitHub search query across up to MAX_PAGES pages."""
    found: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        params = {
            "q": query,
            "sort": "created",
            "order": "desc",
            "per_page": str(PER_PAGE),
            "page": str(page),
        }
        try:
            async with session.get(SEARCH_URL, params=params, headers=_headers()) as resp:
                if resp.status == 403:
                    logger.warning("GitHub rate limit hit; skipping until next cycle")
                    break
                if resp.status != 200:
                    logger.warning("GitHub search returned HTTP %s", resp.status)
                    break
                data = await resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("GitHub search error: %s", exc)
            break

        items = data.get("items", [])
        if not items:
            break
        for repo in items:
            found.append(
                {
                    "full_name": repo.get("full_name", ""),
                    "html_url": repo.get("html_url", ""),
                    "description": repo.get("description") or "",
                    "stargazers_count": repo.get("stargazers_count", 0),
                    "created_at": repo.get("created_at", ""),
                    "topics": repo.get("topics", []) or [],
                }
            )
        if len(items) < PER_PAGE:
            break
    return found


async def find_new_poc() -> list[dict]:
    """Search GitHub, drop already-seen repos, record and return new PoC repos."""
    async with aiohttp.ClientSession(timeout=REQUEST_TIMEOUT) as session:
        results = await asyncio.gather(*[_search(session, q) for q in QUERIES])

    seen_urls: set[str] = set()
    new_repos: list[dict] = []
    for chunk in results:
        for repo in chunk:
            url = repo["html_url"]
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            if db.is_poc_seen(url):
                continue
            cve = _extract_cve(repo["full_name"], repo["description"])
            repo["cve_id"] = cve
            db.add_poc_repo(url, cve or "", repo["full_name"], repo["stargazers_count"])
            new_repos.append(repo)

    logger.info("Discovered %d new PoC repos", len(new_repos))
    return new_repos
