"""Book & Royalty Tracker as a desktop app: starts the app's local server inside this program and shows it in its own
window. Used for the downloadable Mac (.dmg) and Windows installers. Running from source with start.sh /
start.bat is unchanged.

    python desktop.py            open the app in a window
    python desktop.py --selftest start the server, check it answers, exit (used by the automatic builds)
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

TITLE = "Book & Royalty Tracker"
PREFERRED_PORT = 8795


def _free_port(preferred: int) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(port: int):
    import uvicorn
    from app.main import app
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server


def _wait_until_up(url: str, seconds: float = 30) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/api/meta", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _data_dir() -> Path:
    return Path(os.environ.get("BOOKTRACKER_DATA") or Path.home() / "BookTracker Data").expanduser()


def main() -> int:
    selftest = "--selftest" in sys.argv
    port = _free_port(PREFERRED_PORT)
    url = f"http://127.0.0.1:{port}"
    server = _start_server(port)
    if not _wait_until_up(url):
        print(f"{TITLE} didn't start.", file=sys.stderr)
        return 1
    if selftest:
        with urllib.request.urlopen(url + "/", timeout=5) as r:
            page = r.read().decode("utf-8", "replace")
        ok = "<html" in page.lower()
        print(f"selftest: server up on {url}, home page {'ok' if ok else 'MISSING'}")
        server.should_exit = True
        return 0 if ok else 1

    try:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        store = _data_dir() / ".window"
        store.mkdir(parents=True, exist_ok=True)
        webview.create_window(TITLE, url, width=1360, height=900, min_size=(900, 600), text_select=True)
        webview.start(private_mode=False, storage_path=str(store))
    except Exception as e:  # no window available: fall back to the normal browser
        print(f"Couldn't open the app window ({e}); opening your browser instead.", file=sys.stderr)
        import webbrowser
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    server.should_exit = True
    return 0


if __name__ == "__main__":
    sys.exit(main())
