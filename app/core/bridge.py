"""Thread-safe bridge between the Qt GUI thread and the engine thread (own asyncio loop).

 * Engine -> UI : `Bridge.emit_event(dict)` (any thread) -> Qt signal `event` (queued to the GUI thread)
 * UI -> Engine : `Bridge.submit(coro, callback)` / `Bridge.call(fn, *args, callback=...)`
                  (asyncio.run_coroutine_threadsafe); callbacks run back in the GUI thread.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from concurrent.futures import Future
from typing import Any, Awaitable, Callable, Coroutine, Optional

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)
Callback = Callable[[Any, Optional[BaseException]], None]


def _boost_thread() -> None:
    """Keep the Combo timeline steady while the UI is busy: short GIL hand-over interval and, on Windows, a slightly
    higher priority for the engine thread. Best effort - failures are ignored."""
    try:
        sys.setswitchinterval(0.001)          # default 5 ms: the UI thread could hold the GIL that long
    except Exception:  # noqa: BLE001
        pass
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentThread.restype = ctypes.c_void_p
            k32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            k32.SetThreadPriority(k32.GetCurrentThread(), 1)      # THREAD_PRIORITY_ABOVE_NORMAL
        except Exception as exc:  # noqa: BLE001
            log.debug("thread priority not changed: %s", exc)


class EngineLoop:
    """A background thread running its own asyncio event loop."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="combo-engine", daemon=True)

    def start(self) -> None:
        self.thread.start()
        self._ready.wait(5)

    def _run(self) -> None:
        _boost_thread()
        asyncio.set_event_loop(self.loop)
        self.loop.call_soon(self._ready.set)
        try:
            self.loop.run_forever()
        finally:
            try:
                pending = asyncio.all_tasks(self.loop)
                for t in pending:
                    t.cancel()
                if pending:
                    self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            except Exception:  # noqa: BLE001
                log.debug("loop cleanup", exc_info=True)
            self.loop.close()

    def stop(self, timeout: float = 6.0) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout)


class Bridge(QObject):
    event = Signal(object)
    _done = Signal(object, object, object)

    def __init__(self) -> None:
        super().__init__()
        self.engine_loop = EngineLoop()
        self._closed = False
        self._done.connect(self._run_callback)

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self.engine_loop.loop

    def start(self) -> None:
        self.engine_loop.start()

    # engine -> UI
    def emit_event(self, ev: dict) -> None:
        if not self._closed:
            self.event.emit(ev)

    # UI -> engine
    def submit(self, coro: Coroutine[Any, Any, Any], callback: Optional[Callback] = None) -> "Future[Any]":
        if self._closed or self.loop.is_closed() or not self.loop.is_running():
            coro.close()                       # the engine loop is gone (app is closing): drop silently
            done: "Future[Any]" = Future()
            done.set_result(None)
            return done
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        if callback is not None:
            def _finished(f: "Future[Any]") -> None:
                if self._closed:
                    return
                try:
                    self._done.emit(callback, f.result(), None)
                except BaseException as exc:  # noqa: BLE001
                    self._done.emit(callback, None, exc)
            fut.add_done_callback(_finished)
        else:
            def _log(f: "Future[Any]") -> None:
                try:
                    exc = f.exception()
                except BaseException:  # noqa: BLE001 - cancelled
                    return
                if exc is not None:
                    log.error("engine task failed", exc_info=exc)
            fut.add_done_callback(_log)
        return fut

    def call(self, fn: Callable[..., Any], *args: Any, callback: Optional[Callback] = None) -> "Future[Any]":
        async def _wrapper() -> Any:
            return fn(*args)
        return self.submit(_wrapper(), callback)

    def _run_callback(self, cb: Callback, value: Any, err: Optional[BaseException]) -> None:
        try:
            cb(value, err)
        except Exception:  # noqa: BLE001
            log.exception("bridge callback failed")

    def shutdown(self, coro: Optional[Awaitable[Any]] = None, timeout: float = 10.0) -> None:
        """Run a final coroutine (graceful close of all clients), then stop the loop."""
        if coro is not None and self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001
                log.warning("shutdown coroutine: %s", exc)
        self._closed = True
        self.engine_loop.stop()
