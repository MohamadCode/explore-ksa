#!/bin/bash
# Explore Kingdom of Saudi Arabia — start the local demo server (macOS / Linux)
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found. Install it from https://www.python.org/downloads/ and run this again."; read -r; exit 1
fi
[ -d .venv ] || { echo "Creating a private Python environment…"; python3 -m venv .venv; }
source .venv/bin/activate
python -m pip install -q --disable-pip-version-check -r requirements.txt
( sleep 2; (command -v open >/dev/null && open http://localhost:5000) || xdg-open http://localhost:5000 ) >/dev/null 2>&1 &
python app.py
