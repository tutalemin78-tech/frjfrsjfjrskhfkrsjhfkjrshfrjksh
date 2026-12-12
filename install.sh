#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
  python3 install.py "$@"
elif command -v python >/dev/null 2>&1; then
  python install.py "$@"
else
  echo "Python 3.10+ not found. Install it first." >&2
  exit 1
fi
