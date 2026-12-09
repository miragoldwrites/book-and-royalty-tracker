"""Update check: compares this copy's VERSION file with the newest one on GitHub, so people who installed
from a ZIP (and so don't get updates from start.sh / start.bat) know when to download again.
Bump VERSION (YYYY.MM.DD.N) with every release that users should pick up."""
from __future__ import annotations

import re
import time
from pathlib import Path

import httpx

REPO = "miragoldwrites/book-and-royalty-tracker"
ROOT = Path(__file__).resolve().parent.parent
REMOTE_VERSION = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
_cache: dict = {"at": 0.0, "data": None}
CACHE_SECONDS = 6 * 3600


def local_version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def _key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")) or (0,)


def check() -> dict:
    """{current, latest, update, git, repo_url, zip_url}. Never raises: offline just means no banner."""
    now = time.time()
    if _cache["data"] and now - _cache["at"] < CACHE_SECONDS:
        return _cache["data"]
    current, latest = local_version(), None
    try:
        r = httpx.get(REMOTE_VERSION, timeout=5, follow_redirects=True)
        if r.status_code == 200 and re.fullmatch(r"[\d.]+", r.text.strip()):
            latest = r.text.strip()
    except Exception:
        pass
    data = {
        "current": current,
        "latest": latest,
        "update": bool(latest and _key(latest) > _key(current)),
        "git": (ROOT / ".git").exists(),
        "repo_url": f"https://github.com/{REPO}",
        "zip_url": f"https://github.com/{REPO}/archive/refs/heads/main.zip",
    }
    _cache.update(at=now, data=data)
    return data
