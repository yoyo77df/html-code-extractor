#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"

# Install the project's Telegram framework and all other pinned dependencies
# in the same Python environment that runs the bot.
"$PYTHON" -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt

# Fail with a clear message before starting the worker if the import is unavailable.
"$PYTHON" -c 'from telegram.ext import Application; print("python-telegram-bot is installed")'
exec "$PYTHON" bot.py
