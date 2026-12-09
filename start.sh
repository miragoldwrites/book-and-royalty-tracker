#!/usr/bin/env bash
# Book & Royalty Tracker: one-command setup + launch on macOS.
# First run creates a Python environment; later runs just start.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${BOOKTRACKER_PORT:-8795}"   # Manuscript Editor uses 8790, so both can run at once
say() { printf "\033[1;33m▸\033[0m %s\n" "$*"; }

# An older copy of this app still running (e.g. its Terminal window was closed)? Stop it, so the new
# version takes its place on the same address and a browser refresh shows it.
for pid in $(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null); do
  if ps -o command= -p "$pid" 2>/dev/null | grep -q "app.main:app"; then
    say "Stopping the copy that was already running…"
    kill "$pid" 2>/dev/null; sleep 1; kill -9 "$pid" 2>/dev/null || true
  fi
done
# If that address is taken by a different app, use the next free one
while lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; do PORT=$((PORT + 1)); done

# --- Get the latest version from GitHub (skipped quietly if offline or not a git checkout)
if [ -d .git ] && command -v git >/dev/null 2>&1; then
  say "Checking for updates…"
  if GIT_TERMINAL_PROMPT=0 git pull --ff-only -q 2>/dev/null; then
    say "Up to date ($(git log -1 --format=%cd --date=format:'%b %-d, %-I:%M %p'))."
  else
    say "Couldn't check for updates, so starting the version you have."
  fi
fi

PY="$(command -v python3.12 || command -v python3.13 || command -v python3.11 || command -v python3 || true)"
if [ -z "$PY" ]; then
  say "Python 3 isn't installed. Get it from https://www.python.org/downloads/ and run this again."
  exit 1
fi
if [ ! -d .venv ]; then
  say "First run: creating Python environment (about a minute)…"
  "$PY" -m venv .venv
fi
if [ ! -f .venv/.deps-ok ] || [ requirements.txt -nt .venv/.deps-ok ]; then
  say "Installing packages…"
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
  touch .venv/.deps-ok
fi

say "Book & Royalty Tracker → http://localhost:$PORT  (leave this window open while you work)"
# open the browser only once the app is actually answering
( for i in $(seq 1 60); do
    if curl -s -o /dev/null "http://127.0.0.1:$PORT/api/meta"; then open "http://localhost:$PORT" >/dev/null 2>&1; exit 0; fi
    sleep 0.5
  done
  echo "The app didn't start. Scroll up for the error and send a screenshot." ) &
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
