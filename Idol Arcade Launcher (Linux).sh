#!/bin/sh
# Idol Arcade Launcher - start script for Linux (any distribution).
# Double-click it (choose "Run") or run it from a terminal.
cd "$(dirname "$0")" || exit 1

PY=""
for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
        PY="$cand"; break
    fi
done

show_error() {
    echo "$1" >&2
    if command -v zenity >/dev/null 2>&1; then zenity --error --no-wrap --text="$1" 2>/dev/null
    elif command -v kdialog >/dev/null 2>&1; then kdialog --error "$1" 2>/dev/null
    elif command -v notify-send >/dev/null 2>&1; then notify-send "Idol Arcade Launcher" "$1"
    fi
}

tk_hint() {
    if   command -v dnf     >/dev/null 2>&1; then echo "sudo dnf install python3-tkinter"
    elif command -v apt-get >/dev/null 2>&1; then echo "sudo apt install python3-tk"
    elif command -v pacman  >/dev/null 2>&1; then echo "sudo pacman -S tk"
    elif command -v zypper  >/dev/null 2>&1; then echo "sudo zypper install python3-tk"
    elif command -v xbps-install >/dev/null 2>&1; then echo "sudo xbps-install python3-tkinter"
    elif command -v apk     >/dev/null 2>&1; then echo "sudo apk add python3-tkinter"
    elif command -v emerge  >/dev/null 2>&1; then echo "sudo emerge dev-lang/python[tk]"
    elif command -v nix-env >/dev/null 2>&1; then echo "nix-shell -p python3Packages.tkinter"
    elif command -v eopkg   >/dev/null 2>&1; then echo "sudo eopkg install python3-tkinter"
    else echo "install the Tkinter package for Python 3 with your package manager"
    fi
}

if [ -z "$PY" ]; then
    show_error "Idol Arcade Launcher needs Python 3.8 or newer. Install the 'python3' package with your package manager."
    exit 1
fi

if [ "$#" -eq 0 ] && ! "$PY" -c 'import tkinter' 2>/dev/null; then
    show_error "Idol Arcade Launcher needs Tkinter (Python's GUI toolkit). Install it with:
    $(tk_hint)"
    exit 1
fi

exec "$PY" -m idolarcade "$@"
