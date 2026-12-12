#!/usr/bin/env python3
"""Combogram entry point.

    python run.py                    # start the GUI
    python run.py --selftest         # precision self-test of the Combo engine (no network)
    python run.py --selftest --quick # same, with 40 words per scenario (about 1-2 minutes)
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv" / "Scripts" / "python.exe"
    return ROOT / ".venv" / "bin" / "python"


def _maybe_reexec_in_venv() -> None:
    """If the project venv exists and we are not inside it, relaunch inside it."""
    if getattr(sys, "frozen", False) or os.environ.get("COMBOGRAM_NO_REEXEC") == "1":
        return
    vp = _venv_python()
    if vp.exists() and sys.prefix == sys.base_prefix:
        env = dict(os.environ, COMBOGRAM_NO_REEXEC="1")
        raise SystemExit(subprocess.call([str(vp), str(ROOT / "run.py"), *sys.argv[1:]], env=env))


def main() -> int:
    ap = argparse.ArgumentParser(description="Combogram - Telegram client with Combo mode")
    ap.add_argument("--selftest", action="store_true", help="run the Combo engine precision self-test")
    ap.add_argument("--quick", action="store_true", help="self-test with 40 words instead of 200")
    ap.add_argument("--words", type=int, default=0, help="self-test: custom number of words")
    ap.add_argument("--debug", action="store_true", help="verbose logging")
    args = ap.parse_args()

    _maybe_reexec_in_venv()
    try:
        if args.selftest:
            from app.core.selftest import run_selftest_cli
            words = args.words or (40 if args.quick else 200)
            return run_selftest_cli(words)
        from app.main import main as gui_main
        return gui_main(debug=args.debug)
    except ImportError as exc:
        print(f"\nA required library is missing: {exc}\n"
              "Run the installer first:  python install.py   (Windows: install.bat)\n", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
