"""Telethon layer: one TelegramAccount per slot (own client, session, Combo engine).

Everything here runs inside the dedicated engine thread / asyncio loop. Results are sent to the UI
as plain dict events through `sink` (see bridge.py).
"""
from __future__ import annotations

import asyncio
import glob
import logging
import os
import platform
import random
import re
import shutil
import sqlite3
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from telethon import TelegramClient, errors, events, functions, types, utils

from ..config import (AVATAR_DIR, BACKUP_DIR, DOWNLOAD_DIR, MEDIA_DIR, QR_DIR, SESSIONS_DIR)
from ..i18n import tr
from .avatar_round import round_avatar
from .combo import ComboEngine, FloodWait, QueueItem, SentInfo
from .folders import Folder, parse_filters

log = logging.getLogger(__name__)

try:  # without cryptg Telethon encrypts in pure Python: one photo can freeze the app for seconds
    import cryptg  # noqa: F401
    FAST_CRYPTO = True
except Exception:  # noqa: BLE001
    FAST_CRYPTO = False
STEALTH: Dict[str, bool] = {"hide_online": True}      # set from the settings (UI) - read by every account

if not FAST_CRYPTO:
    log.warning("cryptg is NOT installed: Telegram encryption is slow (run install.bat or: pip install cryptg)")
Sink = Callable[[Dict[str, Any]], None]

FloodError: Any = getattr(errors, "FloodError", errors.FloodWaitError)

_ERROR_TEXT: Dict[str, str] = {
    "PhoneNumberInvalidError": "Invalid phone number.",
    "PhoneCodeInvalidError": "The code is wrong. Check it and try again.",
    "PhoneCodeExpiredError": "The code has expired. Request a new one.",
    "PhoneCodeEmptyError": "Enter the code.",
    "PasswordHashInvalidError": "Wrong 2FA password.",
    "PhoneNumberBannedError": "This phone number is banned by Telegram.",
    "PhoneNumberFloodError": "Too many attempts for this number. Try again later.",
    "ApiIdInvalidError": "Invalid api_id / api_hash. Check them at my.telegram.org.",
    "AuthKeyUnregisteredError": "The session was terminated. Please log in again.",
    "SessionRevokedError": "The session was terminated. Please log in again.",
    "SessionExpiredError": "The session has expired. Please log in again.",
    "UserDeactivatedError": "This account was deactivated.",
    "UserDeactivatedBanError": "This account was banned.",
    "ChatWriteForbiddenError": "You can't write in this chat.",
    "UserIsBlockedError": "You were blocked by this user.",
    "MessageNotModifiedError": "The message was not changed.",
    "MessageIdInvalidError": "The message no longer exists.",
    "ChatAdminRequiredError": "Admin rights are required.",
    "MessageAuthorRequiredError": "You can only do this with your own messages.",
    "PeerIdInvalidError": "This chat is no longer available. If it was a group, it was probably upgraded to a supergroup: open the new group with the same name.",
    "ChannelPrivateError": "This chat is private or you were removed from it.",
    "UserBannedInChannelError": "You are banned from writing in this chat.",
    "ChatRestrictedError": "You can't send messages in this chat.",
    "MessageEmptyError": "The message is empty.",
    "MessageTooLongError": "The message is too long.",
    "InputUserDeactivatedError": "This user's account was deleted.",
    "PeerFloodError": "Telegram limited messages to new contacts. Try again later.",
}


def explain_error(e: BaseException) -> str:
    for cls in type(e).__mro__:
        if cls.__name__ in _ERROR_TEXT:
            return tr(_ERROR_TEXT[cls.__name__])
    if isinstance(e, FloodError):
        return tr("Too many requests. Wait {n} seconds.").format(n=getattr(e, "seconds", "?"))
    if isinstance(e, (ConnectionError, OSError, asyncio.TimeoutError)):
        return tr("Network error. Check your internet connection.")
    return f"{type(e).__name__}: {e}"


# ----------------------------------------------------------------------------- formatting helpers
def fmt_dt(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    local = dt.astimezone() if dt.tzinfo else dt
    now = datetime.now(local.tzinfo)
    days = (now.date() - local.date()).days
    if days == 0:
        return tr("today at") + local.strftime(" %H:%M")
    if days == 1:
        return tr("yesterday at") + local.strftime(" %H:%M")
    return local.strftime("%d.%m.%y")


def kind_of(ent: Any) -> str:
    if isinstance(ent, types.User):
        if getattr(ent, "is_self", False):
            return "saved"
        return "bot" if ent.bot else "user"
    if isinstance(ent, types.Channel):
        return "group" if ent.megagroup else "channel"
    return "group"


def subtitle_for(ent: Any) -> str:
    try:
        if isinstance(ent, types.User):
            if ent.bot:
                return tr("bot")
            if getattr(ent, "is_self", False):
                return ""
            st = ent.status
            if isinstance(st, types.UserStatusOnline):
                return tr("online")
            if isinstance(st, types.UserStatusOffline):
                return tr("last seen") + " " + fmt_dt(st.was_online)
            if isinstance(st, types.UserStatusRecently):
                return tr("last seen recently")
            if isinstance(st, types.UserStatusLastWeek):
                return tr("last seen within a week")
            if isinstance(st, types.UserStatusLastMonth):
                return tr("last seen within a month")
            return tr("last seen a long time ago")
        n = getattr(ent, "participants_count", None)
        if isinstance(ent, types.Channel):
            if n:
                return f"{n} " + (tr("members") if ent.megagroup else tr("subscribers"))
            return tr("group") if ent.megagroup else tr("channel")
        if n:
            return f"{n} " + tr("members")
    except Exception:  # noqa: BLE001
        pass
    return ""


def service_text(m: Any) -> str:
    name = type(m.action).__name__.replace("MessageAction", "")
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", name).lower()
    return words or tr("Service message")


def media_label(media: Optional[Dict[str, Any]]) -> str:
    if not media:
        return ""
    t = media.get("type")
    if t == "photo":
        return "\U0001F5BC " + tr("Photo")
    if t == "voice":
        return "\U0001F3A4 " + tr("Voice message")
    if t == "sticker":
        return (media.get("emoji") or "") + " " + tr("Sticker")
    if t == "video":
        return "\U0001F39E " + tr("Video")
    return "\U0001F4CE " + (media.get("name") or tr("File"))


def preview_text(m: Any) -> str:
    if m is None:
        return ""
    if getattr(m, "action", None):
        return service_text(m)
    if m.message:
        return m.message.replace("\n", " ")[:120]
    return media_label(media_info(m)) or tr("Message")


def media_info(m: Any) -> Optional[Dict[str, Any]]:
    try:
        if m.photo:
            w = h = 0
            for s in reversed(getattr(m.photo, "sizes", []) or []):
                if getattr(s, "w", 0):
                    w, h = s.w, s.h
                    break
            return {"type": "photo", "w": w, "h": h}
        f = m.file
        if m.voice:
            return {"type": "voice", "duration": int(getattr(f, "duration", 0) or 0)}
        if m.sticker:
            return {"type": "sticker", "emoji": getattr(f, "emoji", "") or "", "w": getattr(f, "width", 0) or 0,
                    "h": getattr(f, "height", 0) or 0}
        if m.video or m.video_note or m.gif:
            return {"type": "video", "duration": int(getattr(f, "duration", 0) or 0),
                    "w": getattr(f, "width", 0) or 0, "h": getattr(f, "height", 0) or 0}
        if m.document:
            return {"type": "file", "name": getattr(f, "name", None) or tr("File"), "size": int(getattr(f, "size", 0) or 0)}
    except Exception:  # noqa: BLE001
        pass
    return None


# ----------------------------------------------------------------------------- transport
class TelethonTransport:
    def __init__(self, acc: "TelegramAccount") -> None:
        self.acc = acc

    async def send(self, item: QueueItem) -> SentInfo:
        acc = self.acc
        client = acc.client
        if client is None:
            raise ConnectionError("not connected")
        ent = await acc.entity(item.chat_id)
        try:
            if item.media:
                last = [0.0]

                def progress(sent: int, total: int) -> None:
                    now = time.monotonic()
                    if now - last[0] > 0.15 or sent >= total:
                        last[0] = now
                        acc.emit("upload_progress", chat_id=item.chat_id, local_id=item.id,
                                 progress=(sent / total) if total else 0.0)

                files: Any = item.media.paths if len(item.media.paths) > 1 else item.media.paths[0]
                res = await client.send_file(ent, files, caption=item.text or None, reply_to=item.reply_to,
                                             progress_callback=progress, parse_mode=None)
                msg = res[0] if isinstance(res, list) else res
            else:
                msg = await client.send_message(ent, item.text, reply_to=item.reply_to, parse_mode=None)   # exactly as typed
        except FloodError as exc:
            raise FloodWait(getattr(exc, "seconds", 30)) from exc
        except (ConnectionError, OSError, asyncio.TimeoutError):
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(explain_error(exc)) from exc
        acc.schedule_offline()                       # sending can flip the status to online: say we are offline
        acc.remember(msg)
        payload = acc.msg_to_dict(msg, item.chat_id)
        return SentInfo(msg.id, msg.date.timestamp() if msg.date else time.time(), payload)


# ----------------------------------------------------------------------------- account
class TelegramAccount:
    def __init__(self, slot: int, api_id: int, api_hash: str, sink: Sink, lang: str = "en",
                 had_session: bool = False) -> None:
        self.slot = slot
        self.api_id = api_id
        self.api_hash = api_hash
        self._sink = sink
        self.lang = lang
        self.had_session = had_session
        self.client: Optional[TelegramClient] = None
        self.me: Any = None
        self.state = "new"
        self.entities: Dict[int, Any] = {}
        self.dialogs: Dict[int, Dict[str, Any]] = {}
        self.read_outbox: Dict[int, int] = {}
        self._lag_max = 0.0                  # worst event-loop delay since the last health report, ms
        self._last_offline = 0.0
        self.folder_defs: List[Folder] = []
        self.msg_cache: "OrderedDict[Tuple[int, int], Any]" = OrderedDict()
        self.engine = ComboEngine(slot, TelethonTransport(self), sink)
        self._avatar_sem = asyncio.Semaphore(4)
        self._media_sem = asyncio.Semaphore(3)
        self._avatar_done: set = set()
        self._media_busy: set = set()
        self._qr_task: Optional["asyncio.Task[None]"] = None
        self._watchdog: Optional["asyncio.Task[None]"] = None
        self._phone = ""
        self._hash = ""
        self._qr_counter = 0
        self.session_name = str(SESSIONS_DIR / f"acc{slot}")

    # ---- helpers
    def emit(self, type_: str, **kw: Any) -> None:
        try:
            self._sink({"type": type_, "slot": self.slot, **kw})
        except Exception:  # noqa: BLE001
            log.exception("sink failed")

    def remember(self, m: Any) -> None:
        try:
            key = (utils.get_peer_id(m.peer_id), m.id)
        except Exception:  # noqa: BLE001
            return
        self.msg_cache[key] = m
        self.msg_cache.move_to_end(key)
        while len(self.msg_cache) > 4000:
            self.msg_cache.popitem(last=False)

    def avatar_path(self, chat_id: int) -> Path:
        return AVATAR_DIR / f"a{self.slot}_{chat_id}.jpg"

    def avatar_round_path(self, chat_id: int) -> Path:
        return AVATAR_DIR / f"a{self.slot}_{chat_id}_r.png"

    def _avatar_if_exists(self, chat_id: int) -> str:
        """The ROUND avatar if it is ready (the UI shows the initials until ensure_avatar bakes it)."""
        p = self.avatar_round_path(chat_id)
        return str(p) if p.exists() and p.stat().st_size > 0 else ""

    async def _guard(self, fn: Callable[..., Awaitable[Any]], *a: Any, default: Any = None, quiet: bool = False,
                     **kw: Any) -> Any:
        """Run a Telegram call; FloodWait / network / RPC errors never crash the app."""
        try:
            return await fn(*a, **kw)
        except asyncio.CancelledError:
            raise
        except FloodError as exc:
            sec = getattr(exc, "seconds", 0)
            log.warning("FloodWait %s s on %s", sec, getattr(fn, "__name__", fn))
            if not quiet:
                self.emit("toast", text=tr("Telegram asks to slow down: wait {n} s.").format(n=sec))
        except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
            log.warning("network error: %s", exc)
            if not quiet:
                self.emit("toast", text=explain_error(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("Telegram call failed")
            if not quiet:
                self.emit("toast", text=explain_error(exc))
        return default

    async def entity(self, chat_id: int) -> Any:
        ent = self.entities.get(chat_id)
        if ent is not None:
            return ent
        assert self.client is not None
        ent = await self.client.get_entity(chat_id)
        self.entities[chat_id] = ent
        return ent

    # ---- session / startup
    def backup_session(self) -> None:
        src = Path(self.session_name + ".session")
        if not src.exists():
            return
        try:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            dst = BACKUP_DIR / f"acc{self.slot}_{time.strftime('%Y%m%d')}.session"
            if not dst.exists():
                shutil.copy2(src, dst)
            for old in sorted(BACKUP_DIR.glob(f"acc{self.slot}_*.session"))[:-3]:
                old.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("session backup failed: %s", exc)

    async def _make_client(self) -> TelegramClient:
        last: Optional[Exception] = None
        for attempt in range(6):
            try:
                client = TelegramClient(
                    self.session_name, self.api_id, self.api_hash,
                    flood_sleep_threshold=0, auto_reconnect=True, connection_retries=-1, retry_delay=2,
                    request_retries=3, device_model="Combogram Desktop",
                    system_version=f"{platform.system()} {platform.release()}", app_version="1.0.0",
                    lang_code=self.lang, system_lang_code=self.lang)
                client.parse_mode = None
                return client
            except sqlite3.OperationalError as exc:
                last = exc
                log.warning("session database locked (%s), retry %d", exc, attempt + 1)
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(tr("The session database is locked. Close other instances of the app.")) from last

    async def _connect(self) -> None:
        assert self.client is not None
        for attempt in range(5):
            try:
                await self.client.connect()
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower():
                    raise
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(tr("The session database is locked. Close other instances of the app."))

    async def start(self) -> None:
        try:
            self.backup_session()
            self.client = await self._make_client()
            self.state = "connecting"
            self.emit("connection", state="connecting")
            await self._connect()
            if await self.client.is_user_authorized():
                await self._on_authorized()
            else:
                self.state = "login"
                if self.had_session:
                    self.emit("login", state="invalid",
                              message=tr("Account {n}: the session is no longer valid. Please log in again.").format(n=self.slot))
                else:
                    self.emit("login", state="phone")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("account %s start failed", self.slot)
            self.state = "error"
            self.emit("login", state="phone", error=explain_error(exc))

    async def _on_authorized(self) -> None:
        assert self.client is not None
        self.me = await self.client.get_me()
        self.state = "ready"
        name = utils.get_display_name(self.me)
        phone = ("+" + self.me.phone) if getattr(self.me, "phone", None) else ""
        self.emit("ready", name=name, phone=phone, user_id=self.me.id)
        self._register_handlers()
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.ensure_future(self._watch_connection())
        self.engine.spawn(self._post_login())

    async def _post_login(self) -> None:
        await self.load_dialogs()
        await self.ensure_self_avatar()

    @property
    def hide_online(self) -> bool:
        return bool(STEALTH.get("hide_online", True))

    async def quiet(self, timeout: float = 20.0) -> None:
        """Without cryptg a download decrypts in pure Python and FREEZES this loop (typing, sending, everything).
        So avatars / thumbnails wait while messages are being typed or sent. With cryptg this is not needed."""
        if FAST_CRYPTO:
            return
        end = time.monotonic() + timeout
        while self.engine.busy() and time.monotonic() < end:
            await asyncio.sleep(0.15)

    async def _lag_probe(self) -> None:
        """How late does this event loop wake up? A loop blocked by heavy work delays EVERY send."""
        while True:
            t0 = time.perf_counter()
            await asyncio.sleep(0.05)
            lag = (time.perf_counter() - t0 - 0.05) * 1000.0
            if lag > self._lag_max:
                self._lag_max = lag

    async def _go_offline(self) -> None:
        """Telegram marks an account online while an app is active; tell it we are offline (throttled)."""
        now = time.monotonic()
        if self.client is None or now - self._last_offline < 4.0:
            return
        self._last_offline = now
        try:
            await asyncio.wait_for(self.client(functions.account.UpdateStatusRequest(offline=True)), 8)  # type: ignore[misc]
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.debug("offline status failed: %s", exc)

    def schedule_offline(self) -> None:
        """Called after every send: sending can flip the status to online."""
        if self.hide_online and self.client is not None:
            asyncio.ensure_future(self._go_offline())

    async def _health_tick(self) -> None:
        """Every 3 s while connected: an MTProto ping (it also keeps the connection warm), the loop lag, stay offline."""
        ping = -1.0
        try:
            t0 = time.perf_counter()
            await asyncio.wait_for(self.client(functions.PingRequest(ping_id=random.getrandbits(62))), 8)  # type: ignore[misc]
            ping = (time.perf_counter() - t0) * 1000.0
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.debug("ping failed: %s", exc)
        if ping > 0:
            self.engine.latency_hint(ping)
        lag, self._lag_max = self._lag_max, 0.0
        if self.hide_online:
            await self._go_offline()
        self.emit("health", ping=round(ping, 1), lag=round(lag, 1), crypto=FAST_CRYPTO,
                  rtt=round(self.engine.last_rtt_ms, 1), comp=round(self.engine.comp_ns / 1e6, 1))

    async def _watch_connection(self) -> None:
        last: Optional[bool] = None
        down_since = 0.0
        lag_task = asyncio.ensure_future(self._lag_probe())
        try:
            await self._watch_loop(last, down_since)
        finally:
            lag_task.cancel()

    async def _watch_loop(self, last: Optional[bool], down_since: float) -> None:
        while True:
            await asyncio.sleep(3)
            try:
                ok = bool(self.client and self.client.is_connected())
            except Exception:  # noqa: BLE001
                ok = False
            if ok != last:
                last = ok
                self.emit("connection", state="online" if ok else "connecting")
            if not ok:
                down_since = down_since or time.monotonic()
                if time.monotonic() - down_since > 12 and self.client is not None:
                    down_since = time.monotonic()
                    try:
                        await asyncio.wait_for(self.client.connect(), 20)
                    except Exception as exc:  # noqa: BLE001
                        log.info("reconnect attempt failed: %s", exc)
            else:
                down_since = 0.0
                await self._health_tick()

    # ---- login: phone
    @staticmethod
    def _norm_phone(phone: str) -> str:
        digits = re.sub(r"[^\d+]", "", phone)
        return digits if digits.startswith("+") else "+" + digits

    async def send_code(self, phone: str) -> None:
        if self.client is None:
            self.client = await self._make_client()
        try:
            if not self.client.is_connected():
                await self._connect()
            self._phone = self._norm_phone(phone)
            sent = await self.client.send_code_request(self._phone)
            self._hash = sent.phone_code_hash
            self.emit("login", state="code", phone=self._phone)
        except Exception as exc:  # noqa: BLE001
            log.warning("send_code failed: %s", exc)
            self.emit("login", state="phone", error=explain_error(exc))

    async def submit_code(self, code: str) -> None:
        assert self.client is not None
        try:
            await self.client.sign_in(phone=self._phone, code=code.strip(), phone_code_hash=self._hash)
        except errors.SessionPasswordNeededError:
            self.emit("login", state="password")
            return
        except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError) as exc:
            self.emit("login", state="code", error=explain_error(exc))
            return
        except errors.PhoneCodeExpiredError as exc:
            self.emit("login", state="phone", error=explain_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("sign_in failed: %s", exc)
            self.emit("login", state="code", error=explain_error(exc))
            return
        await self._on_authorized()

    async def submit_password(self, password: str) -> None:
        assert self.client is not None
        try:
            await self.client.sign_in(password=password)
        except Exception as exc:  # noqa: BLE001
            self.emit("login", state="password", error=explain_error(exc))
            return
        await self._on_authorized()

    # ---- login: QR
    async def start_qr(self) -> None:
        await self.cancel_qr()
        if self.client is None:
            self.client = await self._make_client()
        if not self.client.is_connected():
            try:
                await self._connect()
            except Exception as exc:  # noqa: BLE001
                self.emit("login", state="phone", error=explain_error(exc))
                return
        self._qr_task = asyncio.ensure_future(self._qr_loop())

    async def cancel_qr(self) -> None:
        task, self._qr_task = self._qr_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _make_qr_png(self, url: str) -> str:
        import segno
        QR_DIR.mkdir(parents=True, exist_ok=True)
        for old in QR_DIR.glob(f"qr_{self.slot}_*.png"):
            old.unlink(missing_ok=True)
        self._qr_counter += 1
        path = QR_DIR / f"qr_{self.slot}_{self._qr_counter}.png"
        segno.make(url, error="m").save(str(path), kind="png", scale=8, border=2, dark="#000000", light="#ffffff")
        return str(path)

    async def _qr_loop(self) -> None:
        assert self.client is not None
        try:
            qr = await self.client.qr_login()
            while True:
                self.emit("login", state="qr", qr_path=self._make_qr_png(qr.url))
                remaining = (qr.expires - datetime.now(timezone.utc)).total_seconds()
                try:
                    await qr.wait(timeout=max(3.0, remaining - 2.0))
                    await self._on_authorized()
                    return
                except asyncio.TimeoutError:
                    await qr.recreate()                 # renew the token before it expires
                except errors.SessionPasswordNeededError:
                    self.emit("login", state="password", via="qr")
                    return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("QR login failed: %s", exc)
            self.emit("login", state="phone", error=explain_error(exc))

    # ---- logout / close
    async def logout(self) -> None:
        try:
            await self.cancel_qr()
            await self.engine.shutdown()
            if self._watchdog:
                self._watchdog.cancel()
            if self.client is not None:
                try:
                    if self.client.is_connected():
                        await asyncio.wait_for(self.client.log_out(), 15)
                except Exception as exc:  # noqa: BLE001
                    log.warning("log_out failed: %s", exc)
                try:
                    await self.client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self.client = None
            for f in glob.glob(self.session_name + ".session*"):
                try:
                    os.remove(f)
                except OSError:
                    pass
            self.state = "new"

    async def close(self) -> None:
        try:
            await self.cancel_qr()
            await self.engine.shutdown()
            if self._watchdog:
                self._watchdog.cancel()
            if self.client is not None:
                await asyncio.wait_for(self.client.disconnect(), 8)   # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001
            log.info("close: %s", exc)

    # ---- conversion
    def _sender_name(self, m: Any) -> str:
        if m.out:
            return tr("You")
        try:
            s = m.sender
            if s is not None:
                return utils.get_display_name(s)
            c = m.chat
            if c is not None:
                return utils.get_display_name(c)
        except Exception:  # noqa: BLE001
            pass
        return ""

    def msg_to_dict(self, m: Any, chat_id: Optional[int] = None) -> Dict[str, Any]:
        cid = chat_id if chat_id is not None else utils.get_peer_id(m.peer_id)
        d: Dict[str, Any] = {
            "id": m.id, "chat_id": cid, "out": bool(m.out), "sender_id": m.sender_id or 0,
            "sender": self._sender_name(m), "text": m.message or "",
            "date": m.date.timestamp() if m.date else time.time(), "edited": bool(m.edit_date),
            "reply_to": None, "reply_text": "", "reply_sender": "", "fwd": "", "media": None,
            "reactions": [], "replies": 0, "comments": False, "service": False, "grouped_id": m.grouped_id or 0,
            "status": 0, "local": False,
        }
        if getattr(m, "action", None):
            d["service"] = True
            d["text"] = service_text(m)
        if m.out:
            d["status"] = 2 if m.id <= self.read_outbox.get(cid, 0) else 1
        try:
            if m.reply_to is not None and getattr(m.reply_to, "reply_to_msg_id", None):
                d["reply_to"] = m.reply_to.reply_to_msg_id
            if m.fwd_from is not None:
                name = m.fwd_from.from_name or ""
                if not name and m.forward is not None:
                    name = utils.get_display_name(m.forward.chat or m.forward.sender) if (m.forward.chat or m.forward.sender) else ""
                d["fwd"] = name or tr("Unknown")
            if m.replies is not None:
                d["replies"] = int(m.replies.replies or 0)
                d["comments"] = bool(getattr(m.replies, "channel_id", None))
            if m.reactions is not None:
                for r in m.reactions.results or []:
                    emo = getattr(r.reaction, "emoticon", None)
                    if emo:
                        d["reactions"].append({"emoji": emo, "count": r.count,
                                               "chosen": getattr(r, "chosen_order", None) is not None})
        except Exception:  # noqa: BLE001
            log.debug("partial message conversion", exc_info=True)
        d["media"] = media_info(m)
        if d["media"]:
            cached = self._cached_media(cid, m.id, d["media"]["type"])
            if cached:
                d["media"]["path"] = cached
        return d

    def _cached_media(self, chat_id: int, msg_id: int, kind: str) -> str:
        k = "photo" if kind == "photo" else ("thumb" if kind in ("sticker", "video") else kind)
        for f in glob.glob(glob.escape(str(MEDIA_DIR / f"a{self.slot}_{chat_id}_{msg_id}_{k}")) + ".*"):
            if os.path.getsize(f) > 0:
                return f
        return ""

    async def _fill_replies(self, chat_id: int, dicts: List[Dict[str, Any]]) -> None:
        by_id = {d["id"]: d for d in dicts}
        missing = {d["reply_to"] for d in dicts if d.get("reply_to") and d["reply_to"] not in by_id}
        fetched: Dict[int, Any] = {}
        if missing and self.client is not None:
            try:
                ent = await self.entity(chat_id)
                res = await self.client.get_messages(ent, ids=list(missing)[:40])
                for mm in res:
                    if mm:
                        fetched[mm.id] = mm
            except Exception as exc:  # noqa: BLE001
                log.debug("reply preview fetch failed: %s", exc)
        for d in dicts:
            r = d.get("reply_to")
            if not r:
                continue
            if r in by_id:
                src = by_id[r]
                d["reply_text"] = (src["text"] or media_label(src.get("media")))[:120].replace("\n", " ")
                d["reply_sender"] = src["sender"]
            elif r in fetched:
                d["reply_text"] = preview_text(fetched[r])
                d["reply_sender"] = self._sender_name(fetched[r])
            else:
                d["reply_text"] = tr("Message")

    def dialog_dict(self, d: Any, archived: bool = False) -> Dict[str, Any]:
        ent = d.entity
        cid = d.id
        self.entities[cid] = ent
        kind = kind_of(ent)
        title = tr("Saved Messages") if kind == "saved" else (d.name or tr("Deleted account"))
        m = d.message
        ro = getattr(d.dialog, "read_outbox_max_id", 0) or 0
        self.read_outbox[cid] = ro
        archived = bool(getattr(d, "archived", False) or archived)
        muted = False
        mu = getattr(getattr(d.dialog, "notify_settings", None), "mute_until", None)
        if mu:
            try:
                muted = (mu.timestamp() if hasattr(mu, "timestamp") else float(mu)) > time.time()
            except Exception:  # noqa: BLE001
                muted = False
        out = bool(m and m.out)
        info = {
            "id": cid, "title": title, "kind": kind, "unread": int(d.unread_count or 0), "muted": muted,
            "pinned": bool(d.pinned), "last_text": preview_text(m),
            "last_date": m.date.timestamp() if m is not None and m.date else 0.0, "last_out": out,
            "last_status": (2 if m.id <= ro else 1) if out and m is not None else 0,
            "avatar": self._avatar_if_exists(cid), "subtitle": subtitle_for(ent),
            "forum": bool(getattr(ent, "forum", False)),
            "contact": bool(getattr(ent, "contact", False)), "archived": archived,
        }
        self.dialogs[cid] = info
        return info

    # ---- dialogs / history
    async def load_dialogs(self) -> None:
        if self.client is None:
            return
        out: List[Dict[str, Any]] = []

        async def _go() -> None:
            # the main list AND the Archive (folder 1); old, upgraded groups are hidden
            for folder, limit in ((0, 600), (1, 300)):
                try:
                    async for d in self.client.iter_dialogs(limit=limit, folder=folder, ignore_migrated=True):  # type: ignore[union-attr]
                        try:
                            out.append(self.dialog_dict(d, archived=(folder == 1)))
                        except Exception:  # noqa: BLE001
                            log.debug("dialog skipped", exc_info=True)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    if folder == 0:
                        raise
                    log.info("archive could not be loaded: %s", exc)

        await self._guard(_go)
        folders: List[Folder] = []
        try:                                                   # Telegram's own folders ("Chat folders")
            res = await asyncio.wait_for(self.client(functions.messages.GetDialogFiltersRequest()), 15)  # type: ignore[misc]
            folders = parse_filters(res, utils.get_peer_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.info("folders could not be loaded: %s", exc)
        self.folder_defs = folders
        self.emit("dialogs", dialogs=out, folders=folders)

    async def ensure_dialog(self, chat_id: int) -> None:
        info = self.dialogs.get(chat_id)
        if info is None:
            ent = await self._guard(self.entity, chat_id)
            if ent is None:
                return
            info = {"id": chat_id, "title": utils.get_display_name(ent) or str(chat_id), "kind": kind_of(ent),
                    "unread": 0, "muted": False, "pinned": False, "last_text": "", "last_date": 0.0,
                    "last_out": False, "last_status": 0, "avatar": self._avatar_if_exists(chat_id),
                    "subtitle": subtitle_for(ent), "forum": False}
            self.dialogs[chat_id] = info
        self.emit("dialog_update", dialog=info, full=True)

    async def load_history(self, chat_id: int, offset_id: int = 0, limit: int = 40, kind: str = "initial") -> None:
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id)
        if ent is None:
            self.emit("history", chat_id=chat_id, kind=kind, messages=[], exhausted=True, failed=True)
            return
        msgs = await self._guard(self.client.get_messages, ent, limit=limit, offset_id=offset_id)
        if msgs is None:
            self.emit("history", chat_id=chat_id, kind=kind, messages=[], exhausted=False, failed=True)
            return
        dicts = []
        for m in msgs:
            self.remember(m)
            dicts.append(self.msg_to_dict(m, chat_id))
        await self._fill_replies(chat_id, dicts)
        self.emit("history", chat_id=chat_id, kind=kind, messages=dicts, exhausted=len(msgs) < limit, failed=False)

    async def load_around(self, chat_id: int, msg_id: int) -> None:
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id)
        if ent is None:
            return
        msgs = await self._guard(self.client.get_messages, ent, limit=40, offset_id=msg_id + 1, add_offset=-20)
        if not msgs:
            return
        dicts = []
        for m in msgs:
            self.remember(m)
            dicts.append(self.msg_to_dict(m, chat_id))
        dicts.sort(key=lambda x: -x["id"])
        await self._fill_replies(chat_id, dicts)
        self.emit("history", chat_id=chat_id, kind="around", messages=dicts, exhausted=False, target=msg_id,
                  has_newer=True, failed=False)

    async def load_newer(self, chat_id: int, min_id: int) -> None:
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id)
        if ent is None:
            return
        msgs = await self._guard(self.client.get_messages, ent, limit=40, min_id=min_id, reverse=True)
        if msgs is None:
            return
        dicts = []
        for m in msgs:
            self.remember(m)
            dicts.append(self.msg_to_dict(m, chat_id))
        dicts.sort(key=lambda x: -x["id"])
        await self._fill_replies(chat_id, dicts)
        self.emit("history", chat_id=chat_id, kind="newer", messages=dicts, exhausted=False,
                  has_newer=len(msgs) >= 40, failed=False)

    async def mark_read(self, chat_id: int) -> None:
        info = self.dialogs.get(chat_id)
        if info is not None:
            info["unread"] = 0
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id, quiet=True)
        if ent is not None:
            await self._guard(self.client.send_read_acknowledge, ent, quiet=True)

    # ---- avatars / media
    async def ensure_avatar(self, chat_id: int) -> None:
        if chat_id in self._avatar_done or self.client is None:
            return
        self._avatar_done.add(chat_id)
        rp = self.avatar_round_path(chat_id)
        if rp.exists() and rp.stat().st_size > 0:
            self.emit("avatar", chat_id=chat_id, path=str(rp))
            return
        path = self.avatar_path(chat_id)
        if not (path.exists() and path.stat().st_size > 0):
            ent = self.entities.get(chat_id)
            if ent is None:
                return
            await self.quiet()
            async with self._avatar_sem:
                try:
                    await self.client.download_profile_photo(ent, file=str(path), download_big=False)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.debug("avatar %s failed: %s", chat_id, exc)
                    self._avatar_done.discard(chat_id)
                    return
        if path.exists() and path.stat().st_size > 0:
            out = await asyncio.get_running_loop().run_in_executor(None, round_avatar, path, rp)
            self.emit("avatar", chat_id=chat_id, path=str(out))

    async def ensure_self_avatar(self) -> None:
        if self.me is None or self.client is None:
            return
        path = AVATAR_DIR / f"a{self.slot}_me.jpg"
        try:
            if not path.exists():
                await self.client.download_profile_photo(self.me, file=str(path), download_big=False)
            if path.exists() and path.stat().st_size > 0:
                out = await asyncio.get_running_loop().run_in_executor(
                    None, round_avatar, path, AVATAR_DIR / f"a{self.slot}_me_r.png")
                self.emit("self_avatar", path=str(out))
        except Exception as exc:  # noqa: BLE001
            log.debug("self avatar failed: %s", exc)

    async def ensure_media(self, chat_id: int, msg_id: int, kind: str) -> None:
        key = (chat_id, msg_id, kind)
        if key in self._media_busy or self.client is None:
            return
        self._media_busy.add(key)
        try:
            await self.quiet()
            async with self._media_sem:
                m = self.msg_cache.get((chat_id, msg_id))
                if m is None:
                    ent = await self.entity(chat_id)
                    m = await self.client.get_messages(ent, ids=msg_id)
                    if m is None:
                        return
                    self.remember(m)
                k = "photo" if kind == "photo" else ("thumb" if kind in ("sticker", "video") else kind)
                base = str(MEDIA_DIR / f"a{self.slot}_{chat_id}_{msg_id}_{k}")
                path: Any = None
                if kind == "photo":
                    path = await self.client.download_media(m, file=base + ".jpg")
                elif kind == "sticker":
                    if getattr(m.file, "mime_type", "") == "image/webp":
                        path = await self.client.download_media(m, file=base + ".webp")
                    else:
                        path = await self.client.download_media(m, file=base + ".jpg", thumb=-1)
                elif kind == "video":
                    path = await self.client.download_media(m, file=base + ".jpg", thumb=-1)
                elif kind == "voice":
                    path = await self.client.download_media(m, file=base + ".ogg")
                else:
                    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
                    path = await self.client.download_media(m, file=str(DOWNLOAD_DIR) + os.sep)
                if path:
                    self.emit("media", chat_id=chat_id, msg_id=msg_id, kind=kind, path=str(path))
        except asyncio.CancelledError:
            raise
        except FloodError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.debug("media download failed: %s", exc)
            self.emit("media", chat_id=chat_id, msg_id=msg_id, kind=kind, path="", failed=True)
        finally:
            self._media_busy.discard(key)

    # ---- search
    async def search_global(self, q: str) -> None:
        if self.client is None:
            return
        people: List[Dict[str, Any]] = []
        msgs: List[Dict[str, Any]] = []
        res = await self._guard(self.client, functions.contacts.SearchRequest(q=q, limit=12), quiet=True)
        if res is not None:
            for ent in list(res.users) + list(res.chats):
                try:
                    cid = utils.get_peer_id(ent)
                    self.entities[cid] = ent
                    uname = getattr(ent, "username", None)
                    people.append({"id": cid, "title": utils.get_display_name(ent), "kind": kind_of(ent),
                                   "subtitle": ("@" + uname) if uname else "", "avatar": self._avatar_if_exists(cid)})
                except Exception:  # noqa: BLE001
                    continue

        async def _msgs() -> None:
            async for m in self.client.iter_messages(None, search=q, limit=25):  # type: ignore[union-attr]
                try:
                    cid = utils.get_peer_id(m.peer_id)
                    if m.chat is not None:
                        self.entities[cid] = m.chat
                    self.remember(m)
                    msgs.append({"chat_id": cid, "msg_id": m.id,
                                 "title": utils.get_display_name(m.chat) if m.chat is not None else str(cid),
                                 "snippet": (m.message or media_label(media_info(m)))[:120].replace("\n", " "),
                                 "date": m.date.timestamp() if m.date else 0, "avatar": self._avatar_if_exists(cid)})
                except Exception:  # noqa: BLE001
                    continue

        await self._guard(_msgs, quiet=True)
        self.emit("search_results", query=q, people=people, messages=msgs)

    async def search_in_chat(self, chat_id: int, q: str) -> None:
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id)
        if ent is None:
            return
        ids: List[int] = []

        async def _go() -> None:
            async for m in self.client.iter_messages(ent, search=q, limit=300):  # type: ignore[union-attr]
                ids.append(m.id)

        await self._guard(_go)
        self.emit("chat_search", chat_id=chat_id, query=q, ids=ids)

    # ---- threads
    async def open_thread(self, chat_id: int, root_id: int) -> None:
        if self.client is None:
            return
        ent = await self._guard(self.entity, chat_id)
        if ent is None:
            return
        root = await self._guard(self.client.get_messages, ent, ids=root_id)
        if not root:
            self.emit("toast", text=tr("The message no longer exists."))
            return
        self.remember(root)
        root_d = self.msg_to_dict(root, chat_id)
        send_chat, reply_id, mode = chat_id, root_id, "local"
        replies: List[Any] = []
        is_broadcast = isinstance(ent, types.Channel) and bool(ent.broadcast)
        try:
            if is_broadcast and root.replies is not None and getattr(root.replies, "channel_id", None):
                res = await self.client(functions.messages.GetDiscussionMessageRequest(peer=ent, msg_id=root_id))
                for ch in res.chats:
                    self.entities[utils.get_peer_id(ch)] = ch
                disc = res.messages[0]
                send_chat = utils.get_peer_id(disc.peer_id)
                reply_id = disc.id
                disc_ent = await self.entity(send_chat)
                replies = [m async for m in self.client.iter_messages(disc_ent, reply_to=disc.id, limit=300)]
                mode = "discussion"
            elif isinstance(ent, types.Channel) and not is_broadcast:
                replies = [m async for m in self.client.iter_messages(ent, reply_to=root_id, limit=300)]
                mode = "native"
        except FloodError as exc:
            self.emit("toast", text=tr("Telegram asks to slow down: wait {n} s.").format(n=getattr(exc, "seconds", "?")))
            return
        except Exception as exc:  # noqa: BLE001
            log.info("native replies unavailable (%s) - building a local index", exc)
            mode = "local"
            replies = []
        if mode == "local":
            history = await self._guard(self.client.get_messages, ent, limit=400, default=[])
            children = {root_id}
            replies = []
            for m in sorted(history or [], key=lambda x: x.id):       # oldest -> newest
                rt = m.reply_to.reply_to_msg_id if m.reply_to is not None else None
                if rt in children:
                    children.add(m.id)
                    replies.append(m)
            replies.reverse()
        dicts = []
        for m in replies:
            self.remember(m)
            dicts.append(self.msg_to_dict(m, send_chat))
        dicts.sort(key=lambda x: -x["id"])
        if mode == "discussion" and dicts:
            for d in dicts:
                if d.get("reply_to") == reply_id:
                    d["reply_to"] = None              # the quote of the root is redundant inside the thread
        await self._fill_replies(send_chat, dicts)
        self.emit("thread", chat_id=chat_id, root=root_d, replies=dicts, mode=mode, send_chat_id=send_chat,
                  reply_to_id=reply_id)

    # ---- message actions
    async def edit_message(self, chat_id: int, msg_id: int, text: str) -> None:
        ent = await self._guard(self.entity, chat_id)
        if ent is None or self.client is None:
            return
        m = await self._guard(self.client.edit_message, ent, msg_id, text)
        if m is not None:
            self.remember(m)
            self.emit("message_edited", chat_id=chat_id, message=self.msg_to_dict(m, chat_id))

    async def delete_messages(self, chat_id: int, ids: List[int]) -> None:
        ent = await self._guard(self.entity, chat_id)
        if ent is None or self.client is None:
            return
        res = await self._guard(self.client.delete_messages, ent, ids, revoke=True)
        if res is not None:
            self.emit("messages_deleted", chat_id=chat_id, ids=ids)

    async def forward_message(self, from_chat: int, msg_id: int, to_chat: int) -> None:
        if self.client is None:
            return
        src = await self._guard(self.entity, from_chat)
        dst = await self._guard(self.entity, to_chat)
        if src is None or dst is None:
            return
        res = await self._guard(self.client.forward_messages, dst, msg_id, src)
        if res is not None:
            self.emit("toast", text=tr("Message forwarded."))

    async def pin_message(self, chat_id: int, msg_id: int) -> None:
        ent = await self._guard(self.entity, chat_id)
        if ent is None or self.client is None:
            return
        res = await self._guard(self.client.pin_message, ent, msg_id)
        if res is not None:
            self.emit("toast", text=tr("Message pinned."))

    async def react(self, chat_id: int, msg_id: int, emoji: str) -> None:
        ent = await self._guard(self.entity, chat_id)
        if ent is None or self.client is None:
            return
        res = await self._guard(self.client, functions.messages.SendReactionRequest(
            peer=ent, msg_id=msg_id, reaction=[types.ReactionEmoji(emoticon=emoji)]))
        if res is not None:
            m = await self._guard(self.client.get_messages, ent, ids=msg_id, quiet=True)
            if m:
                self.remember(m)
                self.emit("message_edited", chat_id=chat_id, message=self.msg_to_dict(m, chat_id))

    # ---- live updates
    def _register_handlers(self) -> None:
        c = self.client
        assert c is not None
        c.add_event_handler(self._on_new, events.NewMessage())
        c.add_event_handler(self._on_edit, events.MessageEdited())
        c.add_event_handler(self._on_deleted, events.MessageDeleted())
        c.add_event_handler(self._on_read, events.MessageRead())
        c.add_event_handler(self._on_user, events.UserUpdate())

    async def _on_new(self, ev: Any) -> None:
        try:
            m = ev.message
            cid = ev.chat_id
            if cid is None:
                return
            if cid not in self.dialogs:
                await self.ensure_dialog(cid)
            try:
                await m.get_sender()
            except Exception:  # noqa: BLE001
                pass
            self.remember(m)
            d = self.msg_to_dict(m, cid)
            if d.get("reply_to"):
                await self._fill_replies(cid, [d])
            info = self.dialogs.setdefault(cid, {"id": cid, "title": str(cid), "kind": "user", "unread": 0})
            if not m.out:
                info["unread"] = int(info.get("unread", 0)) + 1
            info.update({"last_text": preview_text(m), "last_date": d["date"], "last_out": bool(m.out),
                         "last_status": 1 if m.out else 0})
            self.emit("new_message", chat_id=cid, message=d, muted=bool(info.get("muted")),
                      title=info.get("title", ""))
            self.emit("dialog_update", dialog={k: info[k] for k in ("id", "last_text", "last_date", "last_out",
                                                                     "last_status", "unread") if k in info})
        except Exception:  # noqa: BLE001
            log.exception("new message handler failed")

    async def _on_edit(self, ev: Any) -> None:
        try:
            cid = ev.chat_id
            if cid is None:
                return
            self.remember(ev.message)
            self.emit("message_edited", chat_id=cid, message=self.msg_to_dict(ev.message, cid))
        except Exception:  # noqa: BLE001
            log.exception("edit handler failed")

    async def _on_deleted(self, ev: Any) -> None:
        try:
            self.emit("messages_deleted", chat_id=getattr(ev, "chat_id", None), ids=list(ev.deleted_ids))
        except Exception:  # noqa: BLE001
            log.exception("delete handler failed")

    async def _on_read(self, ev: Any) -> None:
        try:
            cid = ev.chat_id
            if cid is None:
                return
            self.read_outbox[cid] = max(self.read_outbox.get(cid, 0), ev.max_id)
            self.emit("read_outbox", chat_id=cid, max_id=ev.max_id)
        except Exception:  # noqa: BLE001
            log.debug("read handler", exc_info=True)

    async def _on_user(self, ev: Any) -> None:
        try:
            cid = ev.chat_id
            if cid is None:
                return
            if ev.typing:
                name = ""
                try:
                    u = await ev.get_user()
                    name = utils.get_display_name(u) if u is not None else ""
                except Exception:  # noqa: BLE001
                    pass
                self.emit("typing", chat_id=cid, name=name)
            elif ev.online is not None:
                if ev.online:
                    sub = tr("online")
                else:
                    sub = tr("last seen") + " " + (fmt_dt(ev.last_seen) if ev.last_seen else tr("recently"))
                info = self.dialogs.get(cid)
                if info is not None:
                    info["subtitle"] = sub
                self.emit("presence", chat_id=cid, subtitle=sub, online=bool(ev.online))
        except Exception:  # noqa: BLE001
            log.debug("user update handler", exc_info=True)
