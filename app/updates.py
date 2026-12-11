"""Updates.

check():   is there a newer version? Source copies compare VERSION with the one on GitHub's main branch;
           the downloadable desktop app compares with the latest GitHub Release.
install(): desktop app only. Downloads the new release for this computer, closes the app, swaps in the
           new version and reopens it. Source copies update through start.sh / start.bat (git pull).
Bump VERSION (YYYY.MM.DD.N) and tag the release vYYYY.MM.DD.N for every update users should get."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import httpx

REPO = "miragoldwrites/book-and-royalty-tracker"
FILE = "BookRoyaltyTracker"
ROOT = Path(__file__).resolve().parent.parent
REMOTE_VERSION = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
LATEST_RELEASE = f"https://api.github.com/repos/{REPO}/releases/latest"
PACKAGED = bool(getattr(sys, "frozen", False))
_cache: dict = {"at": 0.0, "data": None}
CACHE_SECONDS = 6 * 3600
STATE: dict = {"status": "idle", "message": ""}


def local_version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def _key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")) or (0,)


def _asset_name() -> str | None:
    if sys.platform == "darwin":
        return f"{FILE}-mac-{'apple-silicon' if platform.machine() == 'arm64' else 'intel'}.dmg"
    if sys.platform.startswith("win"):
        return f"{FILE}-windows-setup.exe"
    return None


def _mac_bundle() -> Path | None:
    exe = Path(sys.executable).resolve()
    for p in exe.parents:
        if p.suffix == ".app":
            return p
    return None


def _can_self_install() -> bool:
    if not PACKAGED:
        return False
    if sys.platform == "darwin":
        b = _mac_bundle()
        return bool(b and not str(b).startswith("/Volumes/") and os.access(b.parent, os.W_OK))
    return sys.platform.startswith("win")


def _latest_release() -> dict | None:
    try:
        r = httpx.get(LATEST_RELEASE, timeout=8, follow_redirects=True,
                      headers={"Accept": "application/vnd.github+json", "User-Agent": FILE})
        if r.status_code != 200:
            return None
        d = r.json()
        want = _asset_name()
        asset = next((a for a in d.get("assets", []) if a.get("name") == want), None)
        return {"version": (d.get("tag_name") or "").lstrip("vV"), "asset_url": asset and asset.get("browser_download_url"),
                "asset_name": want, "page": d.get("html_url")}
    except Exception:
        return None


def check(force: bool = False) -> dict:
    """Never raises: offline just means no banner."""
    now = time.time()
    if _cache["data"] and not force and now - _cache["at"] < CACHE_SECONDS:
        return {**_cache["data"], "install": dict(STATE)}
    current, latest, rel = local_version(), None, None
    if PACKAGED:
        rel = _latest_release()
        latest = rel and rel["version"] or None
    else:
        try:
            r = httpx.get(REMOTE_VERSION, timeout=5, follow_redirects=True)
            if r.status_code == 200 and re.fullmatch(r"[\d.]+", r.text.strip()):
                latest = r.text.strip()
        except Exception:
            pass
    update = bool(latest and _key(latest) > _key(current))
    data = {
        "current": current,
        "latest": latest,
        "update": update,
        "git": (ROOT / ".git").exists(),
        "packaged": PACKAGED,
        "can_install": bool(update and rel and rel.get("asset_url") and _can_self_install()),
        "repo_url": f"https://github.com/{REPO}",
        "zip_url": f"https://github.com/{REPO}/archive/refs/heads/main.zip",
        "download_url": f"https://github.com/{REPO}/releases/latest",
    }
    _cache.update(at=now, data=data, release=rel)
    return {**data, "install": dict(STATE)}


# ------------------------------------------------------------------ self-install (desktop app only)

def _set(status: str, message: str = "") -> None:
    STATE.update(status=status, message=message)


def _download(url: str, dest: Path) -> None:
    with httpx.stream("GET", url, timeout=120, follow_redirects=True, headers={"User-Agent": FILE}) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        got = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                got += len(chunk)
                if total:
                    _set("downloading", f"Downloading… {got * 100 // total}%")


def _quit_soon() -> None:
    time.sleep(1.5)  # let the page show "restarting"
    os._exit(0)


def _install_mac(dmg: Path) -> None:
    bundle = _mac_bundle()
    mount = Path(tempfile.mkdtemp(prefix="upd-mnt-"))
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(dmg)],
                   check=True, capture_output=True)
    try:
        src = next(mount.glob("*.app"))
        staged = bundle.parent / f".{bundle.name}.new"
        if staged.exists():
            shutil.rmtree(staged)
        subprocess.run(["ditto", str(src), str(staged)], check=True, capture_output=True)
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], capture_output=True)
    script = Path(tempfile.mkdtemp(prefix="upd-")) / "swap.sh"
    script.write_text(f"""#!/bin/bash
while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.3; done
OLD={json.dumps(str(bundle))}; NEW={json.dumps(str(staged))}; BAK="$OLD.old"
rm -rf "$BAK"
if mv "$OLD" "$BAK" && mv "$NEW" "$OLD"; then rm -rf "$BAK"; else [ -d "$BAK" ] && [ ! -d "$OLD" ] && mv "$BAK" "$OLD"; fi
open "$OLD"
""")
    script.chmod(0o755)
    subprocess.Popen(["/bin/bash", str(script)], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def _install_windows(setup: Path) -> None:
    ps = (f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; "
          f"Start-Process -FilePath '{setup}' -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CLOSEAPPLICATIONS' -Wait")
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                     creationflags=flags, close_fds=True)


def _run_install() -> None:
    try:
        info = check(force=True)
        rel = _cache.get("release") or {}
        if not info.get("can_install"):
            _set("error", "This copy can't update itself. Download the new version from the Releases page.")
            return
        _set("downloading", "Downloading…")
        tmp = Path(tempfile.mkdtemp(prefix="upd-"))
        dest = tmp / rel["asset_name"]
        _download(rel["asset_url"], dest)
        _set("installing", "Installing… the app will close and reopen in a moment.")
        if sys.platform == "darwin":
            _install_mac(dest)
        else:
            _install_windows(dest)
        _set("restarting", "Restarting with the new version…")
        threading.Thread(target=_quit_soon, daemon=True).start()
    except Exception as e:
        _set("error", f"The update didn't finish ({e}). Your current version still works. "
                      "You can download the new one from the Releases page instead.")


def install() -> dict:
    if STATE["status"] in ("downloading", "installing", "restarting"):
        return dict(STATE)
    _set("downloading", "Starting download…")
    threading.Thread(target=_run_install, daemon=True).start()
    return dict(STATE)


def status() -> dict:
    return dict(STATE)
