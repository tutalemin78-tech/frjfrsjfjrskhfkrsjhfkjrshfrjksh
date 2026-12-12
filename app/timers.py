"""High-resolution time helpers.

All Combo timing is integer nanoseconds from time.perf_counter_ns().
sleep_until_ns() sleeps until an ABSOLUTE deadline (errors never accumulate):
    asyncio.sleep until (deadline - 2 ms), then a short cooperative spin.
"""
from __future__ import annotations

import asyncio
import atexit
import logging
import sys
import time
from typing import Optional

log = logging.getLogger(__name__)

SPIN_NS = 300_000          # final 0.3 ms are waited actively
_timer_enabled = False


def now_ns() -> int:
    return time.perf_counter_ns()


def enable_high_res_timer() -> bool:
    """Windows: request 1 ms system timer resolution (released at exit)."""
    global _timer_enabled
    if sys.platform != "win32" or _timer_enabled:
        return False
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)  # type: ignore[attr-defined]
        _timer_enabled = True
        atexit.register(disable_high_res_timer)
        log.info("Windows 1 ms timer resolution enabled")
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("timeBeginPeriod failed: %s", exc)
        return False


def disable_high_res_timer() -> None:
    global _timer_enabled
    if sys.platform == "win32" and _timer_enabled:
        try:
            import ctypes
            ctypes.windll.winmm.timeEndPeriod(1)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        _timer_enabled = False


async def sleep_until_ns(deadline_ns: int, interrupt: Optional[asyncio.Event] = None) -> bool:
    """Sleep until an absolute perf_counter_ns deadline.

    Returns True when the deadline was reached, False if `interrupt` was set first.
    """
    while True:
        rem = deadline_ns - time.perf_counter_ns()
        if rem <= SPIN_NS:
            break
        if interrupt is not None and interrupt.is_set():
            return False
        delay = (rem - SPIN_NS) / 1e9
        if interrupt is None:
            await asyncio.sleep(delay)
        else:
            try:
                await asyncio.wait_for(interrupt.wait(), delay)
                return False
            except asyncio.TimeoutError:
                pass
    while time.perf_counter_ns() < deadline_ns:
        if interrupt is not None and interrupt.is_set():
            return False
        await asyncio.sleep(0)
    return True
