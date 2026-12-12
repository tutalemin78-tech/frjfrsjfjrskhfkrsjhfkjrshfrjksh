"""Logging setup: logs/app.log, logs/errors.log, uncaught exception hooks."""
from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler

from .config import LOGS_DIR


def setup_logging(debug: bool = False) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    app_h = RotatingFileHandler(LOGS_DIR / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    app_h.setFormatter(fmt)
    err_h = RotatingFileHandler(LOGS_DIR / "errors.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    err_h.setFormatter(fmt)
    err_h.setLevel(logging.ERROR)
    con_h = logging.StreamHandler(sys.stderr)
    con_h.setFormatter(fmt)
    con_h.setLevel(logging.WARNING)
    for h in (app_h, err_h, con_h):
        root.addHandler(h)

    logging.getLogger("telethon").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    def _hook(exc_type, exc, tb):  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger("uncaught").critical("Uncaught exception", exc_info=(exc_type, exc, tb))

    def _thread_hook(args):  # type: ignore[no-untyped-def]
        logging.getLogger("uncaught").critical(
            "Uncaught exception in thread %s", getattr(args.thread, "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _hook
    threading.excepthook = _thread_hook
