#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -x ".venv/bin/python" ]; then
  echo "Virtual environment not found - running the installer first..."
  bash ./install.sh
fi
exec .venv/bin/python run.py "$@"
