#!/bin/sh
# Idol Arcade Launcher - start script for macOS. Double-click it in Finder.
# (First time: right-click > Open, because the file is not signed.)
cd "$(dirname "$0")" || exit 1

PY=""
for cand in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
        PY="$cand"; break
    fi
done

if [ -z "$PY" ]; then
    msg="Idol Arcade Launcher needs Python 3.8+ with Tkinter.
Easiest: install Python from https://www.python.org/downloads/macos/
Homebrew users: brew install python python-tk"
    echo "$msg" >&2
    osascript -e "display dialog \"$msg\" buttons {\"OK\"} with icon caution with title \"Idol Arcade Launcher\"" >/dev/null 2>&1
    exit 1
fi

exec "$PY" -m idolarcade "$@"
