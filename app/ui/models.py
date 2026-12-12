"""QAbstractListModel classes used by the QML UI (virtualised lists)."""
from __future__ import annotations

import html as _html
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence

from PySide6.QtCore import Property, QAbstractListModel, QModelIndex, Qt, QUrl, Signal, Slot, QTimer

from ..core import folders as fo
from ..i18n import tr


def file_url(path: str) -> str:
    """Local path -> URL usable in QML Image.source."""
    if not path:
        return ""
    if path.startswith(("file:", "qrc:", "http")):
        return path
    return QUrl.fromLocalFile(path).toString()


PALETTE = ["#e17076", "#faa774", "#a695e7", "#7bc862", "#6ec9cb", "#65aadd", "#ee7aae"]
_URL_RE = re.compile(r"(https?://[^\s<>\"]+|www\.[^\s<>\"]+|@[A-Za-z0-9_]{4,}|#[\w]{2,})")


def color_for(key: Any) -> str:
    try:
        return PALETTE[abs(int(key)) % len(PALETTE)]
    except (TypeError, ValueError):
        return PALETTE[0]


def initials_of(name: str) -> str:
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    if not parts:
        return "?"
    letters = [next((c for c in p if c.isalnum()), "") for p in parts[:2]]
    return "".join(letters).upper() or "?"


def format_time(ts: float) -> str:
    if not ts:
        return ""
    lt = time.localtime(ts)
    now = time.localtime()
    today = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
    if ts >= today:
        return time.strftime("%H:%M", lt)
    if ts >= today - 6 * 86400:
        return tr(time.strftime("%a", lt))
    return time.strftime("%d.%m.%y", lt)


def _linkify(escaped: str) -> str:
    def repl(m: "re.Match[str]") -> str:
        s = m.group(0)
        if s.startswith(("http", "www")):
            href = s if s.startswith("http") else "https://" + s
            return f'<a href="{href}">{s}</a>'
        if s.startswith("@"):
            return f'<a href="https://t.me/{s[1:]}">{s}</a>'
        return f"<b>{s}</b>"
    return _URL_RE.sub(repl, escaped)


def to_html(text: str, query: str = "") -> str:
    if not text:
        return ""
    parts: List[str]
    if query:
        pieces = re.split("(" + re.escape(query) + ")", text, flags=re.IGNORECASE)
        parts = []
        for i, piece in enumerate(pieces):
            esc = _html.escape(piece)
            if i % 2 == 1:
                parts.append(f'<span style="background-color:#ffd54f;color:#000000">{esc}</span>')
            else:
                parts.append(_linkify(esc))
        body = "".join(parts)
    else:
        body = _linkify(_html.escape(text))
    return body.replace("\n", "<br>")


class DictListModel(QAbstractListModel):
    countChanged = Signal()

    def __init__(self, keys: Sequence[str], parent: Any = None) -> None:
        super().__init__(parent)
        self._keys = list(keys)
        self._roles: Dict[int, str] = {int(Qt.ItemDataRole.UserRole) + 1 + i: k for i, k in enumerate(self._keys)}
        self.items: List[Dict[str, Any]] = []

    def roleNames(self) -> Dict[int, bytes]:  # type: ignore[override]
        return {r: k.encode() for r, k in self._roles.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        return 0 if parent.isValid() else len(self.items)

    def data(self, index: QModelIndex, role: int = 0) -> Any:  # type: ignore[override]
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        key = self._roles.get(role)
        if key is None:
            return None
        return self.value(self.items[index.row()], key, index.row())

    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        return item.get(key)

    def _count_changed(self) -> None:
        self.countChanged.emit()

    @Property(int, notify=countChanged)
    def count(self) -> int:  # type: ignore[override]
        return len(self.items)

    def set_items(self, items: Iterable[Dict[str, Any]]) -> None:
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()
        self._count_changed()

    def touch(self, row: int, *roles: str) -> None:
        idx = self.index(row)
        ids = [r for r, k in self._roles.items() if k in roles] if roles else []
        self.dataChanged.emit(idx, idx, ids)

    def touch_range(self, first: int, last: int) -> None:
        if not self.items:
            return
        first = max(0, first)
        last = min(len(self.items) - 1, last)
        if first <= last:
            self.dataChanged.emit(self.index(first), self.index(last), [])

    def find(self, key: str, value: Any) -> int:
        for i, it in enumerate(self.items):
            if it.get(key) == value:
                return i
        return -1


# ----------------------------------------------------------------------------- accounts
class AccountModel(DictListModel):
    def __init__(self, parent: Any = None) -> None:
        super().__init__(["slot", "name", "phone", "avatar", "unread", "state", "initials", "avatarColor"], parent)

    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        if key == "initials":
            return initials_of(item.get("name", ""))
        if key == "avatar":
            return file_url(item.get("avatar", ""))
        if key == "avatarColor":
            return color_for(item.get("slot", 0))
        if key in ("unread", "slot"):
            return int(item.get(key, 0) or 0)
        return item.get(key, "")


# ----------------------------------------------------------------------------- chat list
class ChatListModel(DictListModel):
    KEYS = ["chatId", "title", "kind", "unread", "muted", "pinned", "lastText", "timeText", "avatar",
            "typing", "outStatus", "initials", "avatarColor", "subtitle", "archived", "folders"]
    MAP = {"title": "title", "kind": "kind", "lastText": "last_text", "avatar": "avatar", "typing": "typing",
           "subtitle": "subtitle"}

    def __init__(self, parent: Any = None) -> None:
        super().__init__(self.KEYS, parent)
        self._all_dialogs: List[Dict[str, Any]] = []
        self._folder: int = fo.ALL

    def set_folder(self, folder_id: int) -> None:
        if self._folder != folder_id:
            self._folder = folder_id
            self._reapply_filter()

    def _reapply_filter(self) -> None:
        filtered = [d for d in self._all_dialogs if fo.matches_selection(self._folder, d)]
        self.set_items(sorted(filtered, key=self._key))

    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        if key == "chatId":
            return float(item["id"])
        if key == "avatar":
            return file_url(item.get("avatar", ""))
        if key in self.MAP:
            return item.get(self.MAP[key], "") or ""
        if key == "unread":
            return int(item.get("unread", 0) or 0)
        if key in ("muted", "pinned", "archived"):
            return bool(item.get(key, False))
        if key == "folders":
            return [int(x) for x in (item.get("folders") or [])]
        if key == "timeText":
            return format_time(item.get("last_date", 0))
        if key == "outStatus":
            return int(item.get("last_status", 1)) if item.get("last_out") else 0
        if key == "initials":
            return initials_of(item.get("title", ""))
        if key == "avatarColor":
            return color_for(item["id"])
        return None

    @staticmethod
    def _key(it: Dict[str, Any]) -> Any:
        return (0 if it.get("pinned") else 1, -float(it.get("last_date", 0) or 0))

    def set_dialogs(self, dialogs: List[Dict[str, Any]]) -> None:
        self._all_dialogs = [dict(d, typing="") for d in dialogs]
        self._reapply_filter()

    def row_of(self, chat_id: int) -> int:
        return self.find("id", chat_id)

    def get(self, chat_id: int) -> Optional[Dict[str, Any]]:
        for d in self._all_dialogs:
            if d.get("id") == chat_id:
                return d
        return None

    def upsert(self, dialog: Dict[str, Any], full: bool = False) -> None:
        cid = dialog["id"]
        idx = next((i for i, d in enumerate(self._all_dialogs) if d["id"] == cid), -1)
        if idx >= 0:
            self._all_dialogs[idx].update({k: v for k, v in dialog.items() if k != "typing"})
        elif full:
            self._all_dialogs.append(dict(dialog, typing=""))
        if not getattr(self, "_refilter_pending", False):
            self._refilter_pending = True
            QTimer.singleShot(120, self._flush_refilter)

    def _flush_refilter(self) -> None:
        self._refilter_pending = False
        self._reapply_filter()

    def patch_chat(self, chat_id: int, **fields: Any) -> None:
        for d in self._all_dialogs:
            if d.get("id") == chat_id:
                d.update(fields)
                break
        row = self.row_of(chat_id)
        if row >= 0:
            self.items[row].update(fields)
            self.touch(row)

    def unread_total(self) -> int:
        return sum(int(i.get("unread", 0) or 0) for i in self._all_dialogs if not i.get("muted"))


# ----------------------------------------------------------------------------- messages
class MessageModel(DictListModel):
    KEYS = ["msgId", "text", "html", "outgoing", "sender", "senderColor", "timeText",
            "showSender", "replyTo", "replyText", "replySender", "fwd", "mediaType", "mediaPath", "mediaName",
            "mediaSize", "mediaDuration", "mediaW", "mediaH", "mediaEmoji", "reactions", "repliesCount", "status",
            "edited", "service", "progress", "isLocal"]

    def __init__(self, parent: Any = None) -> None:
        super().__init__(self.KEYS, parent)
        self.group = False
        self.query = ""

    # items are stored NEWEST FIRST (ListView.BottomToTop keeps the view anchored to the bottom)
    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        media = item.get("media") or {}
        if key == "msgId":
            return item["id"]
        if key == "text":
            return item.get("text", "")
        if key == "html":
            return to_html(item.get("text", ""), self.query)
        if key == "outgoing":
            return bool(item.get("out"))
        if key == "sender":
            return item.get("sender", "")
        if key == "senderColor":
            return color_for(item.get("sender_id", 0))
        if key == "timeText":
            return time.strftime("%H:%M", time.localtime(item.get("date", 0)))
        if key == "showSender":
            if not self.group or item.get("out") or item.get("service"):
                return False
            older = self.items[row + 1] if row + 1 < len(self.items) else None
            return older is None or bool(older.get("service")) or older.get("sender_id") != item.get("sender_id")
        if key == "replyTo":
            return item.get("reply_to") or 0
        if key == "replyText":
            return item.get("reply_text", "")
        if key == "replySender":
            return item.get("reply_sender", "")
        if key == "fwd":
            return item.get("fwd", "")
        if key == "mediaType":
            return media.get("type", "")
        if key == "mediaPath":
            return file_url(media.get("path", ""))
        if key == "mediaName":
            return media.get("name", "")
        if key == "mediaSize":
            return int(media.get("size", 0) or 0)
        if key == "mediaDuration":
            return int(media.get("duration", 0) or 0)
        if key == "mediaW":
            return int(media.get("w", 0) or 0)
        if key == "mediaH":
            return int(media.get("h", 0) or 0)
        if key == "mediaEmoji":
            return media.get("emoji", "")
        if key == "reactions":
            return item.get("reactions", [])
        if key == "repliesCount":
            return int(item.get("replies", 0) or 0)
        if key == "status":
            return int(item.get("status", 0))
        if key == "edited":
            return bool(item.get("edited"))
        if key == "service":
            return bool(item.get("service"))
        if key == "progress":
            return float(item.get("progress", 0.0))
        if key == "isLocal":
            return bool(item.get("local"))
        return None

    # ---- lookups
    def find_id(self, msg_id: int) -> int:
        for i, it in enumerate(self.items):
            if it["id"] == msg_id and not it.get("local"):
                return i
        return -1

    def find_local(self, local_id: int) -> int:
        for i, it in enumerate(self.items):
            if it.get("local") and it.get("local_id") == local_id:
                return i
        return -1

    def oldest_id(self) -> int:
        for it in reversed(self.items):
            if not it.get("local"):
                return it["id"]
        return 0

    def newest_id(self) -> int:
        for it in self.items:
            if not it.get("local"):
                return it["id"]
        return 0

    def get(self, row: int) -> Optional[Dict[str, Any]]:
        return self.items[row] if 0 <= row < len(self.items) else None

    # ---- bulk
    def reset(self, msgs: List[Dict[str, Any]]) -> None:
        self.set_items(sorted(msgs, key=lambda m: -m["id"]))

    def append_older(self, msgs: List[Dict[str, Any]]) -> None:
        have = {m["id"] for m in self.items if not m.get("local")}
        fresh = sorted((m for m in msgs if m["id"] not in have), key=lambda m: -m["id"])
        if not fresh:
            return
        start = len(self.items)
        self.beginInsertRows(QModelIndex(), start, start + len(fresh) - 1)
        self.items.extend(fresh)
        self.endInsertRows()
        self.touch_range(start - 1, start)
        self._count_changed()

    # ---- single
    def insert_real(self, msg: Dict[str, Any]) -> bool:
        if self.find_id(msg["id"]) >= 0:
            return False
        k = 0
        while k < len(self.items) and self.items[k].get("local"):
            k += 1
        while k < len(self.items) and self.items[k]["id"] > msg["id"] and not self.items[k].get("local"):
            k += 1
        self.beginInsertRows(QModelIndex(), k, k)
        self.items.insert(k, msg)
        self.endInsertRows()
        self.touch_range(k - 1, k + 1)
        self._count_changed()
        return True

    def add_echo(self, msg: Dict[str, Any]) -> None:
        self.beginInsertRows(QModelIndex(), 0, 0)
        self.items.insert(0, msg)
        self.endInsertRows()
        self.touch_range(1, 1)
        self._count_changed()

    def convert_echo(self, local_id: int, real: Dict[str, Any]) -> None:
        row = self.find_local(local_id)
        if row < 0:
            self.insert_real(real)
            return
        if self.find_id(real["id"]) >= 0:
            self.remove_row(row)
            return
        old = self.items[row]
        real = dict(real)
        if old.get("media") and real.get("media") and old["media"].get("path") and not real["media"].get("path"):
            real["media"]["path"] = old["media"]["path"]
        self.items[row] = real
        self.touch(row)
        self.touch_range(row - 1, row + 1)

    def remove_row(self, row: int) -> None:
        self.beginRemoveRows(QModelIndex(), row, row)
        self.items.pop(row)
        self.endRemoveRows()
        self.touch_range(row - 1, row)
        self._count_changed()

    def remove_local(self, local_id: int) -> None:
        row = self.find_local(local_id)
        if row >= 0:
            self.remove_row(row)

    def remove_ids(self, ids: Iterable[int]) -> None:
        for mid in ids:
            row = self.find_id(mid)
            if row >= 0:
                self.remove_row(row)

    def update_message(self, msg: Dict[str, Any]) -> None:
        row = self.find_id(msg["id"])
        if row < 0:
            return
        old = self.items[row]
        keep_media = (old.get("media") or {}).get("path")
        for k in ("text", "edited", "reactions", "replies", "media", "status", "reply_text", "reply_sender"):
            if k in msg and not (k in ("reply_text", "reply_sender") and not msg[k]):
                old[k] = msg[k]
        if keep_media and old.get("media") and not old["media"].get("path"):
            old["media"]["path"] = keep_media
        self.touch(row)

    def patch_local(self, local_id: int, **fields: Any) -> None:
        row = self.find_local(local_id)
        if row >= 0:
            self.items[row].update(fields)
            self.touch(row)

    def set_media_path(self, msg_id: int, path: str) -> None:
        row = self.find_id(msg_id)
        if row >= 0 and self.items[row].get("media") is not None:
            self.items[row]["media"]["path"] = path
            self.touch(row)

    def bump_replies(self, parent_id: int, delta: int = 1) -> None:
        row = self.find_id(parent_id)
        if row >= 0:
            self.items[row]["replies"] = int(self.items[row].get("replies", 0) or 0) + delta
            self.touch(row)

    def mark_read(self, max_id: int) -> None:
        changed = [i for i, it in enumerate(self.items)
                   if it.get("out") and not it.get("local") and it["id"] <= max_id and it.get("status", 0) < 2]
        for i in changed:
            self.items[i]["status"] = 2
            self.touch(i)

    def set_query(self, q: str) -> None:
        self.query = q
        self.touch_range(0, len(self.items) - 1)

    def clear(self) -> None:
        self.set_items([])


# ----------------------------------------------------------------------------- search results
class SearchModel(DictListModel):
    def __init__(self, parent: Any = None) -> None:
        super().__init__(["kind", "header", "title", "subtitle", "chatId", "msgId", "avatar", "initials",
                          "avatarColor", "timeText"], parent)

    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        if key == "chatId":
            return float(item.get("chat_id", 0))
        if key == "msgId":
            return int(item.get("msg_id", 0) or 0)
        if key == "initials":
            return initials_of(item.get("title", ""))
        if key == "avatarColor":
            return color_for(item.get("chat_id", 0))
        if key == "timeText":
            return format_time(item.get("date", 0))
        if key == "avatar":
            return file_url(item.get("avatar", ""))
        return item.get(key, "")


class SimpleModel(DictListModel):
    """Generic model with plain keys (queue panel etc.)."""

    def value(self, item: Dict[str, Any], key: str, row: int) -> Any:
        return item.get(key, "")
