#!/usr/bin/env python3
"""Combogram installer.

Usage:
    python install.py            # full install
    python install.py --check    # only verify the installation
    python install.py --upgrade  # upgrade all dependencies
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import venv
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
REQ = ROOT / "requirements.txt"
ENV_FILE = ROOT / ".env"
DIRS = ["sessions", "sessions/backup", "cache", "cache/avatars", "cache/media",
        "cache/downloads", "cache/outgoing", "cache/qr", "data", "logs"]
OPTIONAL_PACKAGES = ["cryptg"]          # speeds up encryption; failure is fine
DEV_PACKAGES = ["pytest"]               # for running the unit tests
IMPORT_CHECKS: List[Tuple[str, str]] = [
    ("telethon", "Telethon"),
    ("PySide6.QtCore", "PySide6 (QtCore)"),
    ("PySide6.QtQml", "PySide6 (QtQml)"),
    ("PySide6.QtQuick", "PySide6 (QtQuick)"),
    ("PySide6.QtWidgets", "PySide6 (QtWidgets)"),
    ("pymorphy3", "pymorphy3"),
    ("pymorphy3_dicts_ru", "pymorphy3-dicts-ru"),
    ("pymorphy3_dicts_uk", "pymorphy3-dicts-uk"),
    ("regex", "regex"),
    ("segno", "segno"),
]
NETWORK_HINTS = ("could not find a version", "connection", "temporary failure", "getaddrinfo",
                 "timed out", "no matching distribution", "network", "max retries", "ssl")


def info(msg: str) -> None:
    print(f"[install] {msg}", flush=True)


def fail(msg: str, code: int = 1) -> None:
    print(f"\n[install] ERROR: {msg}\n", file=sys.stderr, flush=True)
    raise SystemExit(code)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def check_python() -> None:
    if sys.version_info < (3, 10):
        fail(f"Python 3.10+ is required, you have {sys.version.split()[0]}. "
             "Download a newer one from https://www.python.org/downloads/")
    info(f"Python {sys.version.split()[0]} - OK")


def run(cmd: Sequence[str], retries: int = 1, what: str = "") -> Tuple[bool, str]:
    last = ""
    for attempt in range(1, retries + 1):
        proc = subprocess.run(list(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            return True, proc.stdout
        last = proc.stdout or ""
        if attempt < retries:
            wait = 3 * attempt
            info(f"{what or 'command'} failed (attempt {attempt}/{retries}), retrying in {wait}s...")
            time.sleep(wait)
    return False, last


def explain_pip_failure(output: str) -> str:
    low = output.lower()
    if any(h in low for h in NETWORK_HINTS):
        return ("pip could not reach the Python Package Index. Check your internet connection / "
                "proxy / VPN and run the installer again.")
    if "microsoft visual c++" in low:
        return "A package needs the Microsoft C++ Build Tools. Install them and retry."
    return "pip failed. Last output:\n" + "\n".join(output.strip().splitlines()[-15:])


def create_venv() -> None:
    py = venv_python()
    if py.exists():
        info(".venv already exists - OK")
        return
    info("Creating virtual environment .venv ...")
    try:
        venv.EnvBuilder(with_pip=True, clear=False).create(str(VENV))
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not create a virtual environment: {exc}\n"
             "On Debian/Ubuntu run: sudo apt install python3-venv")
    if not py.exists():
        fail("Virtual environment was created but python executable is missing.")


def install_requirements(upgrade: bool) -> None:
    py = str(venv_python())
    info("Upgrading pip ...")
    ok, out = run([py, "-m", "pip", "install", "--upgrade", "pip"], retries=3, what="pip upgrade")
    if not ok:
        info("pip upgrade failed (continuing): " + explain_pip_failure(out).splitlines()[0])
    info("Installing dependencies from requirements.txt (this can take a few minutes) ...")
    cmd = [py, "-m", "pip", "install", "-r", str(REQ)]
    if upgrade:
        cmd.insert(4, "--upgrade")
    ok, out = run(cmd, retries=3, what="pip install")
    if not ok:
        fail(explain_pip_failure(out))
    info("Dependencies installed - OK")
    for pkg in OPTIONAL_PACKAGES + DEV_PACKAGES:
        try:
            ok, out = run([py, "-m", "pip", "install", "--upgrade" if upgrade else "--quiet", pkg]
                          if upgrade else [py, "-m", "pip", "install", "--quiet", pkg],
                          retries=2, what=pkg)
            info(f"Optional package {pkg}: {'OK' if ok else 'skipped (not available, this is fine)'}")
        except Exception as exc:  # noqa: BLE001
            info(f"Optional package {pkg} skipped: {exc}")


def verify_imports() -> bool:
    py = str(venv_python())
    all_ok = True
    for module, label in IMPORT_CHECKS:
        ok, out = run([py, "-c", f"import {module}"])
        print(f"  {'OK  ' if ok else 'FAIL'} {label}")
        if not ok:
            all_ok = False
            tail = out.strip().splitlines()[-1:] or [""]
            print(f"       {tail[0]}")
    return all_ok


def create_dirs() -> None:
    for d in DIRS:
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    info("Folders sessions/ cache/ data/ logs/ - OK")


def read_env() -> dict:
    out = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def ask_credentials() -> None:
    env = read_env()
    if env.get("TG_API_ID") and env.get("TG_API_HASH"):
        info(".env already contains api_id / api_hash - OK")
        return
    print("\nTelegram API credentials (get them at https://my.telegram.org -> API development tools).")
    print("You can press Enter to skip and type them later in the application window.\n")
    if not sys.stdin or not sys.stdin.isatty():
        info("Non-interactive mode: skipping api_id / api_hash.")
        return
    api_id = input("api_id   : ").strip()
    if not api_id:
        info("Skipped. The app will ask for the keys on first launch.")
        return
    if not api_id.isdigit():
        info("api_id must be a number - skipped.")
        return
    api_hash = input("api_hash : ").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        info("api_hash must be 32 hex characters - skipped.")
        return
    env.update({"TG_API_ID": api_id, "TG_API_HASH": api_hash})
    ENV_FILE.write_text("\n".join(f"{k}={v}" for k, v in env.items()) + "\n", encoding="utf-8")
    info(".env written - OK")


def final_report(ok: bool) -> None:
    print("\n" + "=" * 60)
    if ok:
        print(" Installation finished successfully.")
        print(" Run the app:")
        print("   Windows : run.bat            (or  .venv\\Scripts\\python run.py)")
        print("   Linux/macOS : ./run.sh       (or  .venv/bin/python run.py)")
        print(" Self-test of the Combo engine:  run.bat --selftest --quick")
        print(" Unit tests:  .venv\\Scripts\\python -m pytest")
    else:
        print(" Installation finished WITH PROBLEMS - see messages above.")
    print("=" * 60)


def main() -> int:
    ap = argparse.ArgumentParser(description="Combogram installer")
    ap.add_argument("--check", action="store_true", help="only verify the installation")
    ap.add_argument("--upgrade", action="store_true", help="upgrade dependencies")
    args = ap.parse_args()

    check_python()
    if args.check:
        if not venv_python().exists():
            fail(".venv is missing. Run: python install.py")
        ok = verify_imports()
        create_dirs()
        final_report(ok)
        return 0 if ok else 1

    if not REQ.exists():
        fail("requirements.txt not found next to install.py")
    create_venv()
    install_requirements(args.upgrade)
    info("Verifying imports ...")
    ok = verify_imports()
    create_dirs()
    ask_credentials()
    final_report(ok)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        raise SystemExit(130)
