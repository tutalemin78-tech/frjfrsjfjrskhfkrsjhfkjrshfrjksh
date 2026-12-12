"""AppController: the object exposed to QML as `backend`. Lives in the GUI thread.

It owns the Qt models, reacts to engine events (Bridge.event) and forwards user actions to the
engine thread. Chat ids are passed to/from QML as floats (JS numbers) to avoid 32-bit overflow.
"""
from __future__ import annotations
from ..core import segmenter

import difflib
import logging
import math
import random
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog, QSystemTrayIcon

from .. import i18n
from ..config import (OUTGOING_DIR, Settings, get_api_credentials, sanitize_combo, write_env)
from ..core import autocorrect as ac
from ..core import folders as fo
from ..core.accounts import AccountManager
from ..core.autocorrect import RuleBook, corrector
from ..core.autotyper import AutoTyperEngine
from ..core.bridge import Bridge
from ..core.combo import ComboParams, auto_range
from ..core.guard import guard_config
from ..core.segmenter import MANDATORY_RULES
from ..core.telegram_service import STEALTH
from ..core.triggers import MODES as TRIGGER_MODES
from ..core.triggers import TriggerBook, pick_delay
from ..i18n import tr
from .models import (AccountModel, ChatListModel, MessageModel, SearchModel, SimpleModel, color_for, initials_of)

log = logging.getLogger(__name__)
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
MAX_ATTACH = 10


def _now_ms() -> float:
    return time.perf_counter_ns() / 1e6


def fuzzy_score(query: str, text: str) -> float:
    q, t = query.lower(), text.lower()
    if not q:
        return 0.0
    idx = t.find(q)
    if idx >= 0:
        return 100.0 - idx
    it = iter(t)
    if all(ch in it for ch in q) and len(q) >= 2:
        return 50.0
    best = max((difflib.SequenceMatcher(None, q, w).ratio() for w in t.split()), default=0.0)
    return best * 40.0 if best > 0.75 else 0.0


class AppController(QObject):
    uiChanged = Signal()
    comboChanged = Signal()
    floodChanged = Signal()
    typingChunkChanged = Signal()
    queueChanged = Signal()
    metricsChanged = Signal()
    modelsChanged = Signal()
    dictionaryChanged = Signal()
    toast = Signal(str)
    floodShake = Signal()
    scrollBottom = Signal()
    jumpRow = Signal(int)
    voiceReady = Signal(int, str)
    focusInput = Signal()
    chatOpened = Signal()
    accountSwitched = Signal()
    forwardRequested = Signal(int)
    settingsRequested = Signal(int)
    photoRequested = Signal(str, str)
    correctionsChanged = Signal()
    foldersChanged = Signal()
    healthChanged = Signal()
    triggersChanged = Signal()
    autotyperChanged = Signal()
    legitChanged = Signal()

    def __init__(self, bridge: Bridge, settings: Settings, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self.settings = settings
        if self.settings.get("bound_words") is not None:
            segmenter.set_bound_words(self.settings.get("bound_words"))
        # typo auto-correction: the rule book lives here, the engine reads the shared `corrector`
        self._rulebook = RuleBook.from_json(settings.get("autocorrect"))
        corrector.set_map(self._rulebook.build_map())
        guard_config.update(**settings.guard())
        self._corr_filter = ""
        self.corrections_model = SimpleModel(["wrong", "right", "realIndex"], self)
        self._open_photo_after: set = set()
        # folders (Telegram's own + Archive), connection health, stealth, triggers
        self._folder_defs: Dict[int, List[fo.Folder]] = {}
        self._folder_sel = fo.ALL
        self._tabs: List[Dict[str, Any]] = [{"id": fo.ALL, "title": "", "emoji": "", "unread": 0}]
        self._tabs_timer = QTimer(self)
        self._tabs_timer.setSingleShot(True)
        self._tabs_timer.setInterval(150)
        self._tabs_timer.timeout.connect(self._recompute_tabs)
        self._health: Dict[str, Any] = {"ping": -1.0, "lag": 0.0, "crypto": True, "rtt": 0.0, "comp": 0.0}
        STEALTH["hide_online"] = bool(settings.get("hide_online", True))
        self._triggerbook = TriggerBook.from_json(settings.get("triggers"))
        self.triggers_model = SimpleModel(["trigger", "reply", "repliesCount", "mode", "wpm", "delayS", "realIndex"], self)
        self._trigger_last: Dict[Any, float] = {}
        self.autotyper_engine = AutoTyperEngine(
            send_fn=self._autotyper_send,
            get_queue_len_fn=self._autotyper_queue_len,
        )
        self._autotyper_timer = QTimer(self)
        self._autotyper_timer.setSingleShot(True)
        self._autotyper_timer.timeout.connect(self._on_autotyper_tick)
        self.manager: Optional[AccountManager] = None
        self.tray: Optional[QSystemTrayIcon] = None
        self.accounts_model = AccountModel(self)
        self.messages = MessageModel(self)
        self.thread_messages = MessageModel(self)
        self.search_model = SearchModel(self)
        self._chat_models: Dict[int, ChatListModel] = {}
        self._acc_info: Dict[int, Dict[str, Any]] = {}
        self._login_slot: Optional[int] = None
        self._active = int(settings.get("active_slot", 1) or 1)
        self._cur: Optional[int] = None
        self._thread: Optional[Dict[str, Any]] = None
        self._reply: Optional[Dict[str, Any]] = None
        self._attachments: List[Dict[str, Any]] = []
        self._echoes: Dict[Tuple[int, int], Dict[int, Dict[str, Any]]] = {}
        self._queues: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self._chunks: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self._metrics: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self._stats: Dict[int, Dict[str, Any]] = {}
        self._flood_until: Dict[int, float] = {}
        self._conn: Dict[int, str] = {}
        self._children: Dict[Tuple[int, int], Dict[int, set]] = {}
        self._partner_typing: Dict[Tuple[int, int], float] = {}
        self._loading = False
        self._exhausted = False
        self._has_newer = False
        self._pending_jump = 0
        self._pending_open: Optional[int] = None
        self._open_file_after: set = set()
        self._chat_search_ids: List[int] = []
        self._search_people: List[Dict[str, Any]] = []
        self._search_msgs: List[Dict[str, Any]] = []
        self._search_token = ""

        self._ui: Dict[str, Any] = {
            "screen": "setup", "loginState": "phone", "loginError": "", "loginMessage": "", "loginPhone": "",
            "qrSource": "", "loginBusy": False, "addingAccount": False, "hasAccountsReady": False,
            "activeSlot": self._active, "darkTheme": settings.get("theme") == "dark",
            "language": settings.get("language", "en"), "sound": bool(settings.get("sound", True)),
            "notifications": bool(settings.get("notifications", True)), "debug": bool(settings.get("debug", False)),
            "connection": "online", "chatOpen": False, "currentChatId": 0.0, "currentTitle": "",
            "currentSubtitle": "", "currentAvatar": "", "currentKind": "user", "currentInitials": "",
            "currentColor": "#65aadd", "partnerTyping": "", "inThread": False, "threadTitle": "", "threadCount": 0,
            "replyTarget": {}, "hasReply": False, "editTarget": 0, "attachments": [], "hasNewer": False,
            "highlightId": 0, "searchQuery": "", "chatSearchOpen": False, "chatSearchCount": 0,
            "chatSearchIndex": 0, "statsText": "", "apiError": "", "loadingHistory": False, "chatQuery": "",
            "otherUnread": 0,
        }
        self._combo: Dict[str, Any] = {}
        self._flood: Dict[str, Any] = {"active": False, "remaining": 0, "total": 0}
        self._chunk: Dict[str, Any] = {"active": False, "paused": False, "text": "", "startMs": 0.0, "durMs": 0.0,
                                       "index": 0, "total": 0}
        self._queue: Dict[str, Any] = {"groups": [], "paused": False, "lag": 0, "count": 0}
        self._metrics_map: Dict[str, Any] = {"targetWpm": 0, "typingWpm": 0, "deliveryWpm": 0, "deviationMs": 0,
                                             "lastErrorMs": 0, "method": "words"}

        i18n.set_language(str(self._ui["language"]))
        bridge.event.connect(self.on_event)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.settings.save)
        self._flood_timer = QTimer(self)
        self._flood_timer.setInterval(100)
        self._flood_timer.timeout.connect(self._tick_flood)
        self._typing_timer = QTimer(self)
        self._typing_timer.setInterval(1000)
        self._typing_timer.timeout.connect(self._expire_typing)
        self._typing_timer.start()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(450)
        self._search_timer.timeout.connect(self._run_global_search)
        self._hl_timer = QTimer(self)
        self._hl_timer.setSingleShot(True)
        self._hl_timer.setInterval(1800)
        self._hl_timer.timeout.connect(lambda: self._set(highlightId=0))
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(30000)
        self._stats_timer.timeout.connect(self.settings.save)
        self._stats_timer.start()
        self._rebuild_corrections()
        self._rebuild_triggers()
        self._refresh_combo()

    # ------------------------------------------------------------------ properties
    @Property("QVariantMap", notify=uiChanged)  # type: ignore[operator]
    def ui(self) -> Dict[str, Any]:
        return self._ui

    @Property("QVariantMap", notify=comboChanged)  # type: ignore[operator]
    def combo(self) -> Dict[str, Any]:
        return self._combo

    @Property("QVariantMap", notify=floodChanged)  # type: ignore[operator]
    def flood(self) -> Dict[str, Any]:
        return self._flood

    @Property("QVariantMap", notify=typingChunkChanged)  # type: ignore[operator]
    def typingChunk(self) -> Dict[str, Any]:
        return self._chunk

    @Property("QVariantMap", notify=queueChanged)  # type: ignore[operator]
    def queue(self) -> Dict[str, Any]:
        return self._queue

    @Property("QVariantMap", notify=metricsChanged)  # type: ignore[operator]
    def metrics(self) -> Dict[str, Any]:
        return self._metrics_map

    @Property("QVariantMap", notify=dictionaryChanged)  # type: ignore[operator]
    def dictionary(self) -> Dict[str, str]:
        return i18n.dictionary()

    # ---- folders / archive
    @Property("QVariantList", notify=foldersChanged)  # type: ignore[operator]
    def folderTabs(self) -> List[Dict[str, Any]]:
        out = []
        for t in self._tabs:
            title = t["title"] or (tr("All chats") if t["id"] == fo.ALL else tr("Archive"))
            out.append({"id": t["id"], "title": title, "emoji": t.get("emoji", ""), "unread": t["unread"]})
        return out

    @Property(int, notify=foldersChanged)  # type: ignore[operator]
    def folderSel(self) -> int:
        return self._folder_sel

    @Slot(int)
    def setFolder(self, folder_id: int) -> None:
        if folder_id != self._folder_sel:
            self._folder_sel = int(folder_id)
            self._chat_model(self._active).set_folder(self._folder_sel)
            self.foldersChanged.emit()

    def _recompute_tabs(self) -> None:
        model = self._chat_model(self._active)
        items = getattr(model, "_all_dialogs", None) or model.items
        has_archive = any(d.get("archived") for d in items)
        self._tabs = fo.tabs(self._folder_defs.get(self._active, []), items, has_archive)
        if self._folder_sel not in [t["id"] for t in self._tabs]:
            self._folder_sel = fo.ALL                       # the folder / archive disappeared: back to "All chats"
            model.set_folder(self._folder_sel)
        self.foldersChanged.emit()

    # ---- connection health ("ping")
    @Property("QVariantMap", notify=healthChanged)  # type: ignore[operator]
    def health(self) -> Dict[str, Any]:
        return dict(self._health)

    # ---- stealth + triggers settings
    @Property("QVariantMap", notify=triggersChanged)  # type: ignore[operator]
    def extras(self) -> Dict[str, Any]:
        lo, hi = self._trigger_range()
        return {"hideOnline": bool(self.settings.get("hide_online", True)),
                "triggersEnabled": bool(self.settings.get("triggers_enabled", True)),
                "delayLo": lo, "delayHi": hi, "total": len(self._triggerbook),
                "shown": self.triggers_model.rowCount()}

    @Property(QObject, constant=True)  # type: ignore[operator]
    def triggersModel(self) -> QObject:
        return self.triggers_model

    @Slot(bool)
    def setHideOnline(self, value: bool) -> None:
        self.settings.set("hide_online", bool(value))
        STEALTH["hide_online"] = bool(value)
        self._save_later()
        self.triggersChanged.emit()

    # ---- autotyper
    def _autotyper_send(self, text: str) -> None:
        if self._cur is not None:
            self._send(text, immediate=False, auto=True)

    def _autotyper_queue_len(self) -> int:
        return int(self._queue.get("count", 0) or 0)

    def _autotyper_is_busy(self) -> bool:
        q_cnt = int(self._queue.get("count", 0) or 0)
        q_lag = int(self._queue.get("lag", 0) or 0)
        chunk_active = bool(self._chunk.get("active", False))
        return q_cnt > 0 or q_lag > 0 or chunk_active

    def _stop_autotyper(self) -> None:
        was_running = self.autotyper_engine.running
        self._autotyper_timer.stop()
        if was_running:
            self.autotyper_engine.stop()
            self.autotyperChanged.emit()

    def _on_autotyper_tick(self) -> None:
        if not self.autotyper_engine.running:
            return
        if self._cur is None:
            self._stop_autotyper()
            return
        is_race = bool(self.settings.legit().get("race_mode", False))
        if not self._acc_ready() or self._flood_active() or self._autotyper_is_busy():
            self._autotyper_timer.start(40 if is_race else 150)
            return
        combo_wpm = int(self.settings.combo_for(self._active, self._cur).get("wpm", 120) or 120)
        self.autotyper_engine.config.wpm = combo_wpm
        line = self.autotyper_engine.next_line_with_typos()
        if line:
            self._send(line, immediate=False, auto=True)
            delay = 0.05 if is_race else max(0.4, float(self.autotyper_engine.config.line_delay_s))
            self._autotyper_timer.start(int(delay * 1000))
        else:
            self._autotyper_timer.start(150 if is_race else 300)

    @Property("QVariantMap", notify=autotyperChanged)  # type: ignore[operator]
    def autotyper(self) -> Dict[str, Any]:
        cfg = self.autotyper_engine.config
        return {
            "enabled": self.autotyper_engine.running,
            "file": cfg.file,
            "order": cfg.order,
            "wpm": cfg.wpm,
            "historyMin": cfg.history_window_min,
            "historyMax": cfg.history_window_max,
            "fuzzyThreshold": cfg.fuzzy_threshold,
            "lineDelayS": cfg.line_delay_s,
            "linesCount": len(self.autotyper_engine.templates),
            "typosOn": cfg.typos_on,
            "typoChance": cfg.typo_chance,
            "maxWord": cfg.max_word,
            "maxMsg": cfg.max_msg,
            "hurry": cfg.hurry,
            "onNeighbor": cfg.on_neighbor,
            "wNeighbor": cfg.w_neighbor,
            "onSwap": cfg.on_swap,
            "wSwap": cfg.w_swap,
            "onSkip": cfg.on_skip,
            "wSkip": cfg.w_skip,
            "onExtra": cfg.on_extra,
            "wExtra": cfg.w_extra,
            "onDouble": cfg.on_double,
            "wDouble": cfg.w_double,
            "onShift": cfg.on_shift,
            "wShift": cfg.w_shift,
            "onDrop": cfg.on_drop,
            "wDrop": cfg.w_drop,
        }

    @Slot()
    def toggleAutotyper(self) -> None:
        if self.autotyper_engine.running:
            self._stop_autotyper()
            self.toast.emit(tr("AutoTyper stopped (F1)"))
            return
        if self._cur is None:
            self.toast.emit(tr("Open a chat first"))
            return
        if not self._acc_ready():
            self.toast.emit(tr("Account is not ready"))
            return
        if not self.autotyper_engine.templates:
            self.autotyper_engine.reload_templates()
        if not self.autotyper_engine.templates:
            self.toast.emit(tr("No templates loaded"))
            return
        # Ensure Combo is enabled so the script chunks/splits the autotyper text
        combo = self.settings.combo_for(self._active, self._cur)
        if not combo.get("enabled"):
            self.setCombo("enabled", True)
        if self.autotyper_engine.start():
            self._autotyper_timer.start(0)
            self.toast.emit(tr("AutoTyper started (F1)"))
        self.autotyperChanged.emit()

    @Slot(str, "QVariant")
    def setAutotyper(self, key: str, value: Any) -> None:
        cfg = self.autotyper_engine.config
        prop_map = {
            "file": ("file", str),
            "order": ("order", str),
            "wpm": ("wpm", int),
            "historyMin": ("history_window_min", int),
            "historyMax": ("history_window_max", int),
            "fuzzyThreshold": ("fuzzy_threshold", float),
            "lineDelayS": ("line_delay_s", float),
            "typosOn": ("typos_on", bool),
            "typoChance": ("typo_chance", int),
            "maxWord": ("max_word", int),
            "maxMsg": ("max_msg", int),
            "hurry": ("hurry", bool),
            "onNeighbor": ("on_neighbor", bool),
            "wNeighbor": ("w_neighbor", int),
            "onSwap": ("on_swap", bool),
            "wSwap": ("w_swap", int),
            "onSkip": ("on_skip", bool),
            "wSkip": ("w_skip", int),
            "onExtra": ("on_extra", bool),
            "wExtra": ("w_extra", int),
            "onDouble": ("on_double", bool),
            "wDouble": ("w_double", int),
            "onShift": ("on_shift", bool),
            "wShift": ("w_shift", int),
            "onDrop": ("on_drop", bool),
            "wDrop": ("w_drop", int),
        }
        if key in prop_map:
            field, typ = prop_map[key]
            try:
                setattr(cfg, field, typ(value))
                self.autotyper_engine.save_settings()
                if field == "file":
                    self.autotyper_engine.reload_templates()
                self.autotyperChanged.emit()
            except Exception as e:
                log.warning("setAutotyper error: %s", e)

    @Slot()
    def reloadAutotyperTemplates(self) -> None:
        cnt = self.autotyper_engine.reload_templates()
        self.toast.emit(tr("Loaded {n} templates").replace("{n}", str(cnt)))
        self.autotyperChanged.emit()

    @Slot(str)
    def recordManualInput(self, text: str) -> None:
        self.autotyper_engine.record_manual_input(text)

    # ---- legit / humanization
    @Property("QVariantMap", notify=legitChanged)  # type: ignore[operator]
    def legit(self) -> Dict[str, Any]:
        d = self.settings.legit()
        return {
            "enabled": bool(d.get("enabled", False)),
            "raceMode": bool(d.get("race_mode", False)),
            "race_mode": bool(d.get("race_mode", False)),
            "intensityPct": int(d.get("intensity_pct", 20)),
            "intensity_pct": int(d.get("intensity_pct", 20)),
            "reactionDelayS": float(d.get("reaction_delay_s", 0.4)),
            "reaction_delay_s": float(d.get("reaction_delay_s", 0.4)),
            "punctuationPause": bool(d.get("punctuation_pause", True)),
            "punctuation_pause": bool(d.get("punctuation_pause", True)),
            "complexWordDelay": bool(d.get("complex_word_delay", True)),
            "complex_word_delay": bool(d.get("complex_word_delay", True)),
            "burstCadence": bool(d.get("burst_cadence", True)),
            "burst_cadence": bool(d.get("burst_cadence", True)),
            "microJitter": bool(d.get("micro_jitter", True)),
            "micro_jitter": bool(d.get("micro_jitter", True)),
        }

    @Slot()
    def toggleHumanize(self) -> None:
        cur = self.settings.legit()
        new_val = not bool(cur.get("enabled", False))
        self.settings.set_legit("enabled", new_val)
        self.setCombo("humanize", new_val)
        self._save_later()
        self.legitChanged.emit()
        self.comboChanged.emit()
        if new_val:
            self.toast.emit(tr("Humanize (Legit) enabled"))
        else:
            self.toast.emit(tr("Humanize (Legit) disabled"))

    @Slot()
    def toggleRaceMode(self) -> None:
        cur = self.settings.legit()
        new_val = not bool(cur.get("race_mode", False))
        self.settings.set_legit("race_mode", new_val)
        self._save_later()
        self.legitChanged.emit()
        self.comboChanged.emit()
        if new_val:
            self.toast.emit(tr("Race mode enabled: maximum speed!"))
        else:
            self.toast.emit(tr("Race mode disabled"))

    @Slot(str, "QVariant")
    def setLegit(self, key: str, value: Any) -> None:
        self.settings.set_legit(key, value)
        if key == "enabled":
            self.setCombo("humanize", bool(value))
        self._save_later()
        self.legitChanged.emit()

    @Property(QObject, constant=True)  # type: ignore[operator]
    def correctionsModel(self) -> QObject:
        return self.corrections_model

    @Property("QVariantMap", notify=correctionsChanged)  # type: ignore[operator]
    def correctionsInfo(self) -> Dict[str, Any]:
        return {"total": len(self._rulebook), "shown": self.corrections_model.rowCount(),
                "filter": self._corr_filter}

    @Property("QVariantList", notify=dictionaryChanged)  # type: ignore[operator]
    def rules(self) -> List[Dict[str, Any]]:
        """Mandatory rules: READ-ONLY. There is deliberately no slot and no settings key to change them."""
        titles = {"no_lone_ya": tr("Never send a lone “я” and never end a chunk with “я”")}
        return [{"id": rid, "title": titles.get(rid, rid), "enabled": True, "locked": True}
                for rid in MANDATORY_RULES]

    @Property(QObject, notify=modelsChanged)  # type: ignore[operator]
    def chatModel(self) -> QObject:
        return self._chat_model(self._active)

    @Property(QObject, constant=True)  # type: ignore[operator]
    def accountModel(self) -> QObject:
        return self.accounts_model

    @Property(QObject, constant=True)  # type: ignore[operator]
    def messageModel(self) -> QObject:
        return self.messages

    @Property(QObject, constant=True)  # type: ignore[operator]
    def threadModel(self) -> QObject:
        return self.thread_messages

    @Property(QObject, constant=True)  # type: ignore[operator]
    def searchModel(self) -> QObject:
        return self.search_model

    def _set(self, **kw: Any) -> None:
        changed = False
        for k, v in kw.items():
            if self._ui.get(k) != v:
                self._ui[k] = v
                changed = True
        if changed:
            self.uiChanged.emit()

    # ------------------------------------------------------------------ helpers
    def _chat_model(self, slot: int) -> ChatListModel:
        m = self._chat_models.get(slot)
        if m is None:
            m = self._chat_models[slot] = ChatListModel(self)
        return m

    def _cur_model(self) -> MessageModel:
        return self.thread_messages if self._thread else self.messages

    def _save_later(self) -> None:
        self._save_timer.start()

    async def _acc_call(self, slot: int, name: str, *a: Any, **kw: Any) -> Any:
        if self.manager is None:
            return None
        acc = self.manager.accounts.get(slot)
        if acc is None:
            return None
        return await getattr(acc, name)(*a, **kw)

    def _call(self, name: str, *a: Any, slot: Optional[int] = None, **kw: Any) -> None:
        self.bridge.submit(self._acc_call(self._active if slot is None else slot, name, *a, **kw))

    async def _engine_call(self, slot: int, name: str, *a: Any) -> Any:
        if self.manager is None:
            return None
        acc = self.manager.accounts.get(slot)
        if acc is None:
            return None
        return getattr(acc.engine, name)(*a)

    def _engine(self, name: str, *a: Any, slot: Optional[int] = None) -> None:
        self.bridge.submit(self._engine_call(self._active if slot is None else slot, name, *a))

    def _acc_ready(self, slot: Optional[int] = None) -> bool:
        return self._acc_info.get(self._active if slot is None else slot, {}).get("state") == "ready"

    def _key(self) -> Optional[Tuple[int, int]]:
        return (self._active, self._cur) if self._cur is not None else None

    def _flood_active(self) -> bool:
        return self._flood_until.get(self._active, 0) > _now_ms()

    # ------------------------------------------------------------------ startup
    def start(self) -> None:
        creds = get_api_credentials()
        if creds is None:
            self._set(screen="setup")
            return
        self._start_manager(*creds)

    def _start_manager(self, api_id: int, api_hash: str) -> None:
        self.manager = AccountManager(self.bridge.emit_event, api_id, api_hash, str(self._ui["language"]))
        self._set(screen="login", loginState="phone", loginBusy=True)
        self.bridge.submit(self.manager.start_all())

    @Slot(str, str)
    def submitApi(self, api_id: str, api_hash: str) -> None:
        api_id, api_hash = api_id.strip(), api_hash.strip()
        if not api_id.isdigit() or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
            self._set(apiError=tr("api_id must be a number and api_hash must be 32 hex characters."))
            return
        try:
            write_env({"TG_API_ID": api_id, "TG_API_HASH": api_hash})
        except OSError as exc:
            self._set(apiError=str(exc))
            return
        self._set(apiError="")
        self._start_manager(int(api_id), api_hash)

    @Slot()
    def shutdown(self) -> None:
        self._stop_autotyper()
        for t in (self._save_timer, self._flood_timer, self._typing_timer, self._search_timer, self._stats_timer):
            t.stop()
        for slot, st in self._stats.items():
            self.settings.data.setdefault("stats", {})[str(slot)] = st
        self.settings.save()
        self.bridge.shutdown(self.manager.shutdown() if self.manager else None)

    # ------------------------------------------------------------------ event dispatch
    @Slot(object)
    def on_event(self, ev: Dict[str, Any]) -> None:
        handler = getattr(self, "_ev_" + str(ev.get("type")), None)
        if handler is None:
            return
        try:
            handler(ev)
        except Exception:  # noqa: BLE001
            log.exception("event handler %s failed", ev.get("type"))

    # ---- accounts / login
    def _sync_accounts(self) -> None:
        items = []
        for slot in sorted(self._acc_info):
            info = dict(self._acc_info[slot])
            info["unread"] = self._chat_model(slot).unread_total()
            items.append(info)
        self.accounts_model.set_items(items)
        other = sum(int(i["unread"]) for i in items if i["slot"] != self._active)
        self._set(hasAccountsReady=any(i.get("state") == "ready" for i in self._acc_info.values()),
                  otherUnread=other)

    def _ev_accounts_init(self, ev: Dict[str, Any]) -> None:
        for s in ev["slots"]:
            self._acc_info[s["slot"]] = {"slot": s["slot"], "name": s.get("name", ""), "phone": s.get("phone", ""),
                                         "avatar": "", "state": "loading"}
        slots = [s["slot"] for s in ev["slots"]]
        if self._active not in slots and slots:
            self._active = slots[0]
        self._set(activeSlot=self._active, screen="main", loginBusy=False)
        self._sync_accounts()
        self.modelsChanged.emit()

    def _ev_no_accounts(self, ev: Dict[str, Any]) -> None:
        self._login_slot = 1
        self._set(screen="login", loginState="phone", loginBusy=True, addingAccount=False)
        if self.manager:
            self.bridge.submit(self.manager.begin_login(1))

    def _ev_login(self, ev: Dict[str, Any]) -> None:
        slot, state = ev["slot"], ev["state"]
        if state == "invalid":
            self._acc_info.setdefault(slot, {"slot": slot, "name": "", "phone": "", "avatar": ""})["state"] = "invalid"
            self._sync_accounts()
            if slot == self._active and not self._acc_ready():
                self._login_slot = slot
                self._set(screen="login", loginState="phone", loginError=ev.get("message", ""), loginBusy=False)
            else:
                self.toast.emit(ev.get("message", ""))
            return
        if slot != self._login_slot:
            if slot == self._active and self._login_slot is None and state in ("phone", "qr"):
                self._login_slot = slot
            else:
                return
        upd: Dict[str, Any] = {"screen": "login", "loginState": state, "loginBusy": False,
                               "loginError": ev.get("error", "") or ""}
        if state == "qr" and ev.get("qr_path"):
            upd["qrSource"] = QUrl.fromLocalFile(ev["qr_path"]).toString()
        if ev.get("phone"):
            upd["loginPhone"] = ev["phone"]
        if ev.get("message"):
            upd["loginMessage"] = ev["message"]
        self._set(**upd)

    def _ev_ready(self, ev: Dict[str, Any]) -> None:
        slot = ev["slot"]
        info = self._acc_info.setdefault(slot, {"slot": slot, "avatar": ""})
        info.update({"name": ev.get("name", ""), "phone": ev.get("phone", ""), "state": "ready"})
        if self._login_slot == slot or not self._acc_ready(self._active):
            self._active = slot
            self._login_slot = None
            self.settings.set("active_slot", slot)
            self._save_later()
            self._cur = None
            self._set(screen="main", addingAccount=False, loginError="", activeSlot=slot, chatOpen=False,
                      loginBusy=False)
            self._refresh_combo()
            self.modelsChanged.emit()
        self._sync_accounts()
        st = self.settings.data.get("stats", {}).get(str(slot))
        if st:
            self._stats[slot] = st
            self.bridge.submit(self._load_stats(slot, st))

    async def _load_stats(self, slot: int, st: Dict[str, Any]) -> None:
        if self.manager and slot in self.manager.accounts:
            self.manager.accounts[slot].engine.stats.load(st)

    def _ev_self_avatar(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] in self._acc_info:
            self._acc_info[ev["slot"]]["avatar"] = ev["path"]
            self._sync_accounts()

    def _ev_logged_out(self, ev: Dict[str, Any]) -> None:
        slot = ev["slot"]
        self._acc_info.pop(slot, None)
        self._chat_models.pop(slot, None)
        self._sync_accounts()
        if slot == self._active:
            self._stop_autotyper()
            remaining = [s for s, i in self._acc_info.items() if i.get("state") == "ready"]
            self._cur = None
            self._close_thread()
            self.messages.clear()
            if remaining:
                self.switchAccount(remaining[0])
            else:
                self._login_slot = slot
                self._set(screen="login", loginState="phone", chatOpen=False, loginBusy=True, addingAccount=False)
                if self.manager:
                    self.bridge.submit(self.manager.begin_login(slot))
            self.modelsChanged.emit()

    def _ev_connection(self, ev: Dict[str, Any]) -> None:
        self._conn[ev["slot"]] = ev["state"]
        if ev["slot"] == self._active:
            self._set(connection=ev["state"])

    def _ev_toast(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] == self._active and ev.get("text"):
            self.toast.emit(ev["text"])

    # ---- dialogs
    def _tag(self, slot: int, d: Dict[str, Any]) -> Dict[str, Any]:
        """Which Telegram folders does this chat belong to? (a copy: the dict belongs to the network thread)"""
        d = dict(d)
        d["folders"] = fo.folder_ids_for(self._folder_defs.get(slot, []), d)
        return d

    def _ev_dialogs(self, ev: Dict[str, Any]) -> None:
        slot = ev["slot"]
        if "folders" in ev:
            self._folder_defs[slot] = list(ev["folders"] or [])
        self._chat_model(slot).set_dialogs([self._tag(slot, d) for d in ev["dialogs"]])
        self._sync_accounts()
        if slot == self._active:
            self.modelsChanged.emit()
            self._refresh_header()
            self._tabs_timer.start()

    def _ev_dialog_update(self, ev: Dict[str, Any]) -> None:
        d = self._tag(ev["slot"], ev["dialog"])
        model = self._chat_model(ev["slot"])
        model.upsert(d, full=bool(ev.get("full")))
        if ev["slot"] == self._active:
            self._tabs_timer.start()
        if ev["slot"] != self._active:
            self._sync_accounts()
            return
        if ev.get("full") and self._pending_open == d["id"]:
            self._pending_open = None
            self.openChat(float(d["id"]))
        elif d["id"] == self._cur:
            self._refresh_header()

    def _ev_health(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active:
            return
        self._health = {"ping": ev.get("ping", -1.0), "lag": ev.get("lag", 0.0), "crypto": bool(ev.get("crypto", True)),
                        "rtt": ev.get("rtt", 0.0), "comp": ev.get("comp", 0.0)}
        self.healthChanged.emit()

    def _ev_avatar(self, ev: Dict[str, Any]) -> None:
        model = self._chat_model(ev["slot"])
        model.patch_chat(ev["chat_id"], avatar=ev["path"])
        if ev["slot"] == self._active and ev["chat_id"] == self._cur:
            self._set(currentAvatar=QUrl.fromLocalFile(ev["path"]).toString())

    def _ev_presence(self, ev: Dict[str, Any]) -> None:
        self._chat_model(ev["slot"]).patch_chat(ev["chat_id"], subtitle=ev["subtitle"])
        if ev["slot"] == self._active and ev["chat_id"] == self._cur:
            self._set(currentSubtitle=ev["subtitle"])

    def _ev_typing(self, ev: Dict[str, Any]) -> None:
        slot, cid = ev["slot"], ev["chat_id"]
        model = self._chat_model(slot)
        d = model.get(cid)
        if d is None:
            return
        if d.get("kind") in ("group", "channel") and ev.get("name"):
            text = f"{ev['name']} " + tr("is typing…")
        else:
            text = tr("typing…")
        self._partner_typing[(slot, cid)] = time.monotonic() + 6.0
        model.patch_chat(cid, typing=text)
        if slot == self._active and cid == self._cur:
            self._set(partnerTyping=text)

    def _expire_typing(self) -> None:
        now = time.monotonic()
        for key, until in list(self._partner_typing.items()):
            if until <= now:
                self._partner_typing.pop(key, None)
                self._chat_model(key[0]).patch_chat(key[1], typing="")
                if key == self._key():
                    self._set(partnerTyping="")

    # ---- history / messages
    def _apply_reply_counts(self, slot: int, chat: int, msgs: List[Dict[str, Any]]) -> None:
        idx = self._children.setdefault((slot, chat), {})
        touched = set()
        for m in msgs:
            p = m.get("reply_to")
            if p:
                idx.setdefault(p, set()).add(m["id"])
                touched.add(p)
        for m in msgs:
            kids = idx.get(m["id"])
            if kids and len(kids) > int(m.get("replies", 0) or 0):
                m["replies"] = len(kids)
        if slot == self._active and chat == self._cur:
            for p in touched:
                row = self.messages.find_id(p)
                if row >= 0:
                    it = self.messages.items[row]
                    n = len(idx[p])
                    if n > int(it.get("replies", 0) or 0):
                        it["replies"] = n
                        self.messages.touch(row)

    def _ev_history(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active or ev["chat_id"] != self._cur:
            return
        kind, msgs = ev["kind"], ev["messages"]
        self._apply_reply_counts(ev["slot"], ev["chat_id"], msgs)
        self._loading = False
        self._set(loadingHistory=False)
        if kind == "initial":
            self.messages.reset(msgs)
            self._exhausted = bool(ev.get("exhausted"))
            self._has_newer = False
            for d in sorted(self._echoes.get(ev_key(ev), {}).values(), key=lambda x: x["local_id"]):
                self.messages.add_echo(d)
            self._set(hasNewer=False)
            if self._pending_jump:
                jump, self._pending_jump = self._pending_jump, 0
                self.jumpTo(jump)
            else:
                self.scrollBottom.emit()
        elif kind == "older":
            self.messages.append_older(msgs)
            self._exhausted = bool(ev.get("exhausted"))
        elif kind == "around":
            self.messages.reset(msgs)
            self._has_newer = True
            self._exhausted = False
            self._set(hasNewer=True)
            target = int(ev.get("target", 0))
            QTimer.singleShot(60, lambda: self._finish_jump(target))
        elif kind == "newer":
            for m in sorted(msgs, key=lambda x: x["id"]):
                self.messages.insert_real(m)
            self._has_newer = bool(ev.get("has_newer"))
            self._set(hasNewer=self._has_newer)

    def _finish_jump(self, msg_id: int) -> None:
        row = self.messages.find_id(msg_id)
        if row >= 0:
            self._highlight(msg_id)
            self.jumpRow.emit(row)

    def _highlight(self, msg_id: int) -> None:
        self._set(highlightId=int(msg_id))
        self._hl_timer.start()

    def _ev_new_message(self, ev: Dict[str, Any]) -> None:
        slot, cid, m = ev["slot"], ev["chat_id"], ev["message"]
        self._apply_reply_counts(slot, cid, [m])
        is_current = slot == self._active and cid == self._cur
        if is_current and not self._has_newer:
            if self.messages.insert_real(m) and not m["out"]:
                self._call("mark_read", cid)
                self._chat_model(slot).patch_chat(cid, unread=0)
        if slot == self._active and self._thread and cid == self._thread["send_chat"]:
            chain = {self._thread["reply_id"]} | {x["id"] for x in self.thread_messages.items}
            if m.get("reply_to") in chain:
                if self.thread_messages.insert_real(m):
                    self._set(threadCount=len(self.thread_messages.items) - 1)
        if not m["out"]:
            self._maybe_trigger(slot, cid, m)
        if not m["out"] and not ev.get("muted"):
            focused = QGuiApplication.applicationState().name == "ApplicationActive"
            if not (is_current and focused):
                body = m.get("text") or tr("Message")
                self._notify(ev.get("title") or m.get("sender") or "Telegram", body[:140])
        if slot != self._active:
            self._sync_accounts()

    def _notify(self, title: str, text: str) -> None:
        now = time.monotonic()
        if now - getattr(self, "_last_notify", 0.0) < 2.0:
            return
        self._last_notify = now
        if self.settings.get("notifications") and self.tray is not None:
            self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, 4000)
        if self.settings.get("sound"):
            QApplication.beep()

    def _ev_message_edited(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active:
            return
        m = ev["message"]
        if ev["chat_id"] == self._cur:
            self.messages.update_message(m)
        if self._thread:
            self.thread_messages.update_message(m)

    def _ev_messages_deleted(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active:
            return
        cid = ev.get("chat_id")
        if cid is None or cid == self._cur:
            self.messages.remove_ids(ev["ids"])
        if self._thread:
            self.thread_messages.remove_ids(ev["ids"])

    def _ev_read_outbox(self, ev: Dict[str, Any]) -> None:
        slot, cid = ev["slot"], ev["chat_id"]
        model = self._chat_model(slot)
        d = model.get(cid)
        if d is not None and d.get("last_out"):
            model.patch_chat(cid, last_status=2)
        if slot == self._active and cid == self._cur:
            self.messages.mark_read(ev["max_id"])
            self.thread_messages.mark_read(ev["max_id"])

    def _ev_media(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active:
            return
        path, mid = ev.get("path", ""), ev["msg_id"]
        if ev.get("failed"):
            return
        self.messages.set_media_path(mid, path)
        self.thread_messages.set_media_path(mid, path)
        key = (ev["chat_id"], mid)
        if ev["kind"] == "voice":
            self.voiceReady.emit(mid, QUrl.fromLocalFile(path).toString())
        elif ev["kind"] == "photo" and key in self._open_photo_after:
            self._open_photo_after.discard(key)
            self.photoRequested.emit(QUrl.fromLocalFile(path).toString(), Path(path).name)
        elif ev["kind"] == "file" and key in self._open_file_after:
            self._open_file_after.discard(key)
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _ev_upload_progress(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] == self._active:
            self.messages.patch_local(ev["local_id"], progress=ev["progress"])
            self.thread_messages.patch_local(ev["local_id"], progress=ev["progress"])

    # ---- Combo events
    def _ev_echo(self, ev: Dict[str, Any]) -> None:
        slot, cid, lid = ev["slot"], ev["chat_id"], ev["local_id"]
        media = None
        if ev.get("media"):
            p = ev["media"][0]
            if Path(p).suffix.lower() in IMAGE_EXT:
                media = {"type": "photo", "path": QUrl.fromLocalFile(p).toString(), "w": 0, "h": 0}
            else:
                media = {"type": "file", "name": Path(p).name, "size": 0, "path": ""}
        d: Dict[str, Any] = {
            "id": -lid, "local_id": lid, "local": True, "chat_id": cid, "out": True, "sender": tr("You"),
            "sender_id": 0, "text": ev.get("text", ""), "date": time.time(), "status": 0, "edited": False,
            "reply_to": ev.get("reply_to"), "reply_text": "", "reply_sender": "", "fwd": "", "media": media,
            "reactions": [], "replies": 0, "service": False, "progress": 0.0}
        if d["reply_to"]:
            for model in (self.messages, self.thread_messages):
                row = model.find_id(d["reply_to"])
                if row >= 0:
                    src = model.items[row]
                    d["reply_text"] = (src.get("text") or "")[:120]
                    d["reply_sender"] = src.get("sender", "")
                    break
        self._echoes.setdefault((slot, cid), {})[lid] = d
        if slot == self._active and cid == self._cur:
            self.messages.add_echo(d)
        if slot == self._active and self._thread and cid == self._thread["send_chat"] and \
                ev.get("thread_root") == self._thread["reply_id"]:
            self.thread_messages.add_echo(d)
        # dialog list preview
        model = self._chat_model(slot)
        model.upsert({"id": cid, "last_text": ev.get("text") or "\U0001F4CE", "last_date": time.time(),
                      "last_out": True, "last_status": 0})

    def _ev_echo_merge(self, ev: Dict[str, Any]) -> None:
        """The endurance guard merged already-typed chunks into one message: drop the absorbed local bubbles."""
        slot, cid, keep = ev["slot"], ev["chat_id"], ev["keep_id"]
        echoes = self._echoes.setdefault((slot, cid), {})
        for lid in ev["drop_ids"]:
            echoes.pop(lid, None)
            if slot == self._active:
                self.messages.remove_local(lid)
                self.thread_messages.remove_local(lid)
        if keep in echoes:
            echoes[keep]["text"] = ev["text"]
        if slot == self._active:
            self.messages.patch_local(keep, text=ev["text"])
            self.thread_messages.patch_local(keep, text=ev["text"])
        self._chat_model(slot).upsert({"id": cid, "last_text": ev["text"], "last_date": time.time(),
                                       "last_out": True, "last_status": 0})

    def _ev_guard_tuned(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] == self._active:
            self.toast.emit(tr("Endurance: Telegram asked to slow down, the limit is now {n} messages/min").format(
                n=ev.get("per_minute", 0)))

    def _ev_delivered(self, ev: Dict[str, Any]) -> None:
        slot, cid, lid = ev["slot"], ev["chat_id"], ev["local_id"]
        self._echoes.get((slot, cid), {}).pop(lid, None)
        if slot != self._active:
            return
        real = ev.get("message")
        for model in (self.messages, self.thread_messages):
            if model.find_local(lid) >= 0:
                if real:
                    model.convert_echo(lid, dict(real))
                else:
                    model.patch_local(lid, status=1)
        if real:
            self._apply_reply_counts(slot, cid, [real])
        self._chat_model(slot).patch_chat(cid, last_status=1)

    def _ev_send_failed(self, ev: Dict[str, Any]) -> None:
        slot, cid, lid = ev["slot"], ev["chat_id"], ev["local_id"]
        self._echoes.get((slot, cid), {}).pop(lid, None)
        if slot == self._active:
            self.messages.remove_local(lid)              # never leave a "stuck" bubble in the chat
            self.thread_messages.remove_local(lid)
            if "FloodWait" not in str(ev.get("error", "")):
                self.toast.emit(tr("Not sent") + ": " + str(ev.get("error", "")))

    def _ev_send_cancelled(self, ev: Dict[str, Any]) -> None:
        slot, cid, lid = ev["slot"], ev["chat_id"], ev["local_id"]
        self._echoes.get((slot, cid), {}).pop(lid, None)
        if slot == self._active:
            self.messages.remove_local(lid)
            self.thread_messages.remove_local(lid)

    def _ev_typing_start(self, ev: Dict[str, Any]) -> None:
        key = (ev["slot"], ev["chat_id"])
        self._chunks[key] = {"active": True, "paused": False, "text": ev["text"], "startMs": ev["t_start_ns"] / 1e6,
                             "durMs": ev["duration_ns"] / 1e6, "index": ev["index"] + 1, "total": ev["total"]}
        if key == self._key():
            self._chunk = dict(self._chunks[key])
            self.typingChunkChanged.emit()

    def _ev_typing_pause(self, ev: Dict[str, Any]) -> None:
        key = (ev["slot"], ev["chat_id"])
        if key in self._chunks:
            self._chunks[key]["paused"] = True
            self._chunks[key]["pausedAt"] = _now_ms()
        if key == self._key() and key in self._chunks:
            self._chunk = dict(self._chunks[key])
            self.typingChunkChanged.emit()

    def _ev_typing_end(self, ev: Dict[str, Any]) -> None:
        key = (ev["slot"], ev["chat_id"])
        self._chunks[key] = {"active": False, "paused": False, "text": "", "startMs": 0.0, "durMs": 0.0,
                             "index": 0, "total": 0}
        if key == self._key():
            self._chunk = dict(self._chunks[key])
            self.typingChunkChanged.emit()

    def _ev_queue(self, ev: Dict[str, Any]) -> None:
        key = (ev["slot"], ev["chat_id"])
        self._queues[key] = {"groups": ev["groups"], "paused": ev["paused"], "lag": ev["lag"], "count": ev["count"]}
        if key == self._key():
            self._queue = dict(self._queues[key])
            self.queueChanged.emit()
        if ev["count"] == 0 and ev["lag"] == 0:
            self._reap_echoes(*key)

    def _reap_echoes(self, slot: int, cid: int) -> None:
        """Safety net: the engine has nothing left for this chat, so no local bubble can still be waiting for delivery.
        Anything still marked as pending is an orphan and is removed instead of staying in the chat forever."""
        echoes = self._echoes.get((slot, cid))
        if not echoes:
            return
        for lid in list(echoes):
            echoes.pop(lid, None)
            if slot == self._active:
                self.messages.remove_local(lid)
                self.thread_messages.remove_local(lid)

    def _ev_metrics(self, ev: Dict[str, Any]) -> None:
        key = (ev["slot"], ev["chat_id"])
        self._metrics[key] = {"targetWpm": ev["target_wpm"], "typingWpm": ev["typing_wpm"],
                              "deliveryWpm": ev["delivery_wpm"], "deviationMs": ev["deviation_ms"],
                              "lastErrorMs": ev["last_error_ms"], "method": ev["method"]}
        if key == self._key():
            self._metrics_map = dict(self._metrics[key])
            self.metricsChanged.emit()

    def _ev_stats(self, ev: Dict[str, Any]) -> None:
        st = {k: v for k, v in ev.items() if k not in ("type", "slot")}
        self._stats[ev["slot"]] = st
        if ev["slot"] == self._active:
            self._set(statsText=self._stats_text(st))

    @staticmethod
    def _stats_text(st: Dict[str, Any]) -> str:
        text = (f"{tr('Messages sent')}: {st.get('messages', 0)}   {tr('Chunks')}: {st.get('chunks', 0)}   "
                f"{tr('Words')}: {st.get('words', 0)}   {tr('Average real WPM')}: {st.get('avg_wpm', 0)}")
        if st.get("merged"):
            text += f"   {tr('Merged by endurance')}: {st['merged']}"
        return text

    # ---- FloodWait
    def _ev_flood(self, ev: Dict[str, Any]) -> None:
        slot = ev["slot"]
        self._flood_until[slot] = ev["until_ns"] / 1e6
        for key in [k for k in self._queues if k[0] == slot]:
            self._queues[key] = {"groups": [], "paused": False, "lag": 0, "count": 0}
        if slot == self._active:
            self._flood["total"] = ev["seconds"]
            self._queue = {"groups": [], "paused": False, "lag": 0, "count": 0}
            self.queueChanged.emit()
            self._tick_flood()
            self._flood_timer.start()

    def _ev_flood_end(self, ev: Dict[str, Any]) -> None:
        self._flood_until.pop(ev["slot"], None)
        if ev["slot"] == self._active:
            self._tick_flood()

    def _ev_flood_blocked(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] == self._active:
            self.floodShake.emit()

    def _tick_flood(self) -> None:
        until = self._flood_until.get(self._active, 0)
        rem = max(0.0, (until - _now_ms()) / 1000.0)
        active = rem > 0
        new = {"active": active, "remaining": int(math.ceil(rem)), "total": self._flood.get("total", 0)}
        if new != self._flood:
            self._flood = new
            self.floodChanged.emit()
        if not active:
            self._flood_timer.stop()
            self._flood_until.pop(self._active, None)

    # ---- threads / search results
    def _ev_thread(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active or ev["chat_id"] != self._cur:
            return
        root = ev["root"]
        replies = sorted(ev["replies"], key=lambda m: -m["id"])
        self._thread = {"chat": ev["chat_id"], "root_id": root["id"], "send_chat": ev["send_chat_id"],
                        "reply_id": ev["reply_to_id"], "mode": ev["mode"]}
        self.thread_messages.group = self.messages.group
        self.thread_messages.set_items(replies + [root])
        self._reply = None
        self._set(inThread=True, threadCount=len(replies), threadTitle=tr("Thread"), replyTarget={}, hasReply=False)
        self.scrollBottom.emit()

    def _ev_chat_search(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active or ev["chat_id"] != self._send_chat_or_none() or ev["query"] != self._ui["chatQuery"]:
            return
        self._chat_search_ids = list(ev["ids"])
        self._set(chatSearchCount=len(self._chat_search_ids), chatSearchIndex=1 if self._chat_search_ids else 0)
        if self._chat_search_ids:
            self.jumpTo(self._chat_search_ids[0])
        else:
            self.toast.emit(tr("Nothing found"))

    def _ev_search_results(self, ev: Dict[str, Any]) -> None:
        if ev["slot"] != self._active or ev["query"] != self._search_token:
            return
        self._search_people = ev["people"]
        self._search_msgs = ev["messages"]
        self._rebuild_search()

    # ------------------------------------------------------------------ chat actions
    def _refresh_header(self) -> None:
        if self._cur is None:
            return
        d = self._chat_model(self._active).get(self._cur)
        if d is None:
            return
        av = d.get("avatar") or ""
        self._set(currentTitle=d.get("title", ""), currentSubtitle=d.get("subtitle", ""),
                  currentAvatar=QUrl.fromLocalFile(av).toString() if av else "", currentKind=d.get("kind", "user"),
                  currentInitials=initials_of(d.get("title", "")), currentColor=color_for(self._cur))

    def _refresh_panels(self) -> None:
        key = self._key()
        self._chunk = dict(self._chunks.get(key, {"active": False, "paused": False, "text": "", "startMs": 0.0,
                                                  "durMs": 0.0, "index": 0, "total": 0})) if key else {"active": False}
        self._queue = dict(self._queues.get(key, {"groups": [], "paused": False, "lag": 0, "count": 0}))
        self._metrics_map = dict(self._metrics.get(key, self._metrics_map)) if key else self._metrics_map
        self.typingChunkChanged.emit()
        self.queueChanged.emit()
        self.metricsChanged.emit()
        self._set(statsText=self._stats_text(self._stats.get(self._active, {})),
                  partnerTyping=("" if key is None else
                                 (self._chat_model(self._active).get(self._cur) or {}).get("typing", "")))

    @Slot("QVariant")
    def openChat(self, chat_id: Any) -> None:
        cid = int(chat_id)
        if not self._acc_ready():
            return
        if cid == self._cur and self._thread is None:
            self.focusInput.emit()
            return
        self._close_thread()
        self._cur = cid
        self._loading = True
        self._exhausted = False
        self._has_newer = False
        self._chat_search_ids = []
        d = self._chat_model(self._active).get(cid) or {}
        self.messages.group = d.get("kind") == "group"
        self.messages.query = ""
        self.messages.clear()
        self._reply = None
        self._attachments = []
        self._set(chatOpen=True, currentChatId=float(cid), replyTarget={}, hasReply=False, editTarget=0,
                  attachments=[], chatSearchOpen=False, chatSearchCount=0, chatSearchIndex=0, chatQuery="",
                  hasNewer=False, loadingHistory=True, highlightId=0)
        self._refresh_header()
        self._refresh_combo()
        self._refresh_panels()
        self._chat_model(self._active).patch_chat(cid, unread=0)
        self._tabs_timer.start()
        self._call("load_history", cid, 0, 40, "initial")
        self._call("mark_read", cid)
        self.chatOpened.emit()
        self.focusInput.emit()
        self._sync_accounts()

    @Slot()
    def closeChat(self) -> None:
        self._stop_autotyper()
        self._close_thread()
        self._cur = None
        self.messages.clear()
        self._set(chatOpen=False, currentChatId=0.0)

    @Slot("QVariant")
    def requestAvatar(self, chat_id: Any) -> None:
        if self._acc_ready():
            self._call("ensure_avatar", int(chat_id))

    @Slot()
    def loadOlder(self) -> None:
        if self._loading or self._exhausted or self._cur is None or self._thread is not None:
            return
        oldest = self.messages.oldest_id()
        if not oldest:
            return
        self._loading = True
        self._set(loadingHistory=True)
        self._call("load_history", self._cur, oldest, 40, "older")

    @Slot()
    def loadNewer(self) -> None:
        if self._loading or not self._has_newer or self._cur is None:
            return
        newest = self.messages.newest_id()
        if newest:
            self._loading = True
            self._call("load_newer", self._cur, newest)

    @Slot(int)
    def jumpTo(self, msg_id: int) -> None:
        model = self._cur_model()
        row = model.find_id(msg_id)
        if row >= 0:
            self._highlight(msg_id)
            self.jumpRow.emit(row)
        elif self._cur is not None and not self._thread:
            self._loading = True
            self._call("load_around", self._cur, msg_id)

    @Slot(int)
    def ensureMedia(self, msg_id: int) -> None:
        for model in (self._cur_model(), self.messages):
            row = model.find_id(msg_id)
            if row >= 0:
                it = model.items[row]
                media = it.get("media") or {}
                if media.get("type") and not media.get("path"):
                    self._call("ensure_media", it["chat_id"], msg_id, media["type"])
                return

    @Slot(int)
    def requestVoice(self, msg_id: int) -> None:
        for model in (self._cur_model(), self.messages):
            row = model.find_id(msg_id)
            if row >= 0:
                it = model.items[row]
                self._call("ensure_media", it["chat_id"], msg_id, "voice")
                return

    @Slot(int)
    def openPhoto(self, msg_id: int) -> None:
        """Full-size photo viewer (the photo is downloaded first when it is not on disk yet)."""
        for model in (self._cur_model(), self.messages):
            row = model.find_id(msg_id)
            if row >= 0:
                it = model.items[row]
                path = (it.get("media") or {}).get("path")
                if path and Path(path).exists():
                    self.photoRequested.emit(QUrl.fromLocalFile(path).toString(), Path(path).name)
                else:
                    self._open_photo_after.add((it["chat_id"], msg_id))
                    self._call("ensure_media", it["chat_id"], msg_id, "photo")
                return

    @Slot(str)
    def savePhotoAs(self, url: str) -> None:
        src = QUrl(url).toLocalFile() or url
        if not src or not Path(src).exists():
            return
        dst, _flt = QFileDialog.getSaveFileName(
            None, tr("Save as…"), str(Path.home() / Path(src).name),
            tr("Images") + " (*.jpg *.jpeg *.png *.webp);;" + tr("All files") + " (*)")
        if not dst:
            return
        try:
            shutil.copyfile(src, dst)
            self.toast.emit(tr("Saved"))
        except OSError as exc:
            self.toast.emit(f"{tr('Error')}: {exc}")

    @Slot(int)
    def openFile(self, msg_id: int) -> None:
        for model in (self._cur_model(), self.messages):
            row = model.find_id(msg_id)
            if row >= 0:
                it = model.items[row]
                path = (it.get("media") or {}).get("path")
                if path and Path(path).exists():
                    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
                else:
                    self._open_file_after.add((it["chat_id"], msg_id))
                    self._call("ensure_media", it["chat_id"], msg_id, "file")
                return

    # ------------------------------------------------------------------ sending
    def _send_target(self) -> Tuple[int, Optional[int], Optional[int]]:
        reply = int(self._reply["id"]) if self._reply else None
        if self._thread:
            return self._thread["send_chat"], reply, self._thread["reply_id"]
        assert self._cur is not None
        return self._cur, reply, None

    @Slot(str)
    def send(self, text: str) -> None:
        self._send(text, immediate=False)

    @Slot(str)
    def sendNow(self, text: str) -> None:
        """Ctrl+Enter. It used to bypass Combo and the queue, so a Ctrl that was still held after Ctrl+V released a
        message at a random moment, unsplit. Now it is exactly Enter: every message goes through the queue."""
        self._send(text, immediate=False)

    @Slot(str)
    def sendWhole(self, text: str) -> None:
        """Alt+Enter: this message goes out WHOLE (not split). It still waits its turn in the queue."""
        self._send(text, immediate=False, whole=True)

    def _send(self, text: str, immediate: bool, whole: bool = False, auto: bool = False) -> None:
        text = text.strip()
        if self._cur is None or not self._acc_ready():
            return
        if not auto:
            edit = int(self._ui.get("editTarget", 0) or 0)
            if edit:
                if text:
                    fixed = corrector.apply(text)
                    old = self._find_item(edit)
                    if old is None or str(old.get("text", "")).strip() != fixed:      # unchanged text: just leave edit mode
                        self._call("edit_message", self._thread["send_chat"] if self._thread else self._cur, edit, fixed)
                self._set(editTarget=0)
                return
        if self._flood_active():
            if not auto:
                self.floodShake.emit()
            return
        if not text and (auto or not self._attachments):
            return
        if auto:
            target = self._thread["send_chat"] if self._thread else self._cur
            reply_to = None
            root = self._thread["reply_id"] if self._thread else None
        else:
            target, reply_to, root = self._send_target()
        combo = dict(self.settings.combo_for(self._active, self._cur))
        legit = self.settings.legit()
        if legit.get("enabled"):
            combo["humanize"] = True
            combo["humanize_pct"] = legit.get("intensity_pct", 20)
            combo["reaction_s"] = legit.get("reaction_delay_s", 0.4)
            combo["burst_cadence"] = legit.get("burst_cadence", True)
            combo["punctuation_pause"] = legit.get("punctuation_pause", True)
            combo["complex_word_delay"] = legit.get("complex_word_delay", True)
            combo["micro_jitter"] = legit.get("micro_jitter", True)
        if legit.get("race_mode"):
            combo["race_mode"] = True
            combo["reaction_s"] = 0.0
            combo["instant_first"] = True
        params = ComboParams.from_dict(combo)
        combo_on = bool(combo["enabled"]) and not immediate
        if not auto and self._attachments:
            paths = [a["path"] for a in self._attachments]
            self._engine("submit_media", target, paths, text, True, reply_to, root, params, combo_on)   # caption is typed too
            self._attachments = []
            self._set(attachments=[])
        elif immediate:
            self._engine("send_now", target, text, reply_to, root)
        else:
            self._engine("submit_text", target, text, params, combo_on, reply_to, root, whole)
        if not auto:
            self._reply = None
            self._set(replyTarget={}, hasReply=False)
        self.scrollBottom.emit()

    # ---- reply / edit / delete / forward / pin / react / copy
    def _find_item(self, msg_id: int) -> Optional[Dict[str, Any]]:
        for model in (self._cur_model(), self.messages):
            row = model.find_id(msg_id)
            if row >= 0:
                return model.items[row]
        return None

    @Slot(int)
    def replyTo(self, msg_id: int) -> None:
        it = self._find_item(msg_id)
        if it is None:
            return
        text = it.get("text") or ("\U0001F4CE " + tr("Attachment") if it.get("media") else "")
        self._reply = {"id": msg_id, "sender": it.get("sender", ""), "text": text[:120]}
        self._set(replyTarget=dict(self._reply), hasReply=True, editTarget=0)
        self.focusInput.emit()

    @Slot()
    def cancelReply(self) -> None:
        self._reply = None
        self._set(replyTarget={}, hasReply=False)

    @Slot(int, result=str)
    def startEdit(self, msg_id: int) -> str:
        it = self._find_item(msg_id)
        if it is None or not it.get("out") or it.get("local"):
            return ""
        self._reply = None
        self._set(editTarget=msg_id, replyTarget={}, hasReply=False)
        return str(it.get("text", ""))

    @Slot(result=int)
    def lastEditableId(self) -> int:
        """Up arrow in an EMPTY input (like Telegram Desktop): id of your latest delivered text message in this
        chat (or in the open thread). 0 when there is nothing to edit."""
        for it in self._cur_model().items:                       # the model keeps the newest message first
            if (it.get("out") and not it.get("local") and not it.get("service")
                    and int(it.get("id", 0) or 0) > 0 and str(it.get("text", "")).strip()):
                return int(it["id"])
        return 0

    @Slot(result=str)
    def boundWords(self) -> str:
        return "\n".join(segmenter._BOUND)

    @Slot(str)
    def saveBoundWords(self, text: str) -> None:
        words = [w for w in text.replace(",", " ").split()]
        self.settings.set("bound_words", words)
        segmenter.set_bound_words(words)

    @Slot(int, result=int)
    def neighborEditableId(self, step: int) -> int:
        ids = [int(it["id"]) for it in self._cur_model().items
               if it.get("out") and not it.get("local") and not it.get("service")
               and int(it.get("id", 0) or 0) > 0 and str(it.get("text", "")).strip()]
        cur = int(self._ui.get("editTarget", 0) or 0)
        if cur not in ids:
            return 0
        i = ids.index(cur) + step
        return ids[i] if 0 <= i < len(ids) else 0

    @Slot(bool)
    def altHold(self, down: bool) -> None:
        """Queue is paused while Alt is held. A manual pause is never lifted by releasing Alt."""
        if down and not getattr(self, "_alt_paused", False):
            if self._ui.get("queuePaused"):
                return
            self._alt_paused = True
            self.pauseQueue()
        elif not down and getattr(self, "_alt_paused", False):
            self._alt_paused = False
            self.resumeQueue()

    @Slot()
    def cancelEdit(self) -> None:
        self._set(editTarget=0)

    @Slot(int)
    def deleteMessage(self, msg_id: int) -> None:
        it = self._find_item(msg_id)
        if it is not None:
            self._call("delete_messages", it["chat_id"], [msg_id])

    @Slot(int, "QVariant")
    def forwardMessage(self, msg_id: int, to_chat: Any) -> None:
        it = self._find_item(msg_id)
        if it is not None:
            self._call("forward_message", it["chat_id"], msg_id, int(to_chat))

    @Slot(int)
    def pinMessage(self, msg_id: int) -> None:
        it = self._find_item(msg_id)
        if it is not None:
            self._call("pin_message", it["chat_id"], msg_id)

    @Slot(int, str)
    def react(self, msg_id: int, emoji: str) -> None:
        it = self._find_item(msg_id)
        if it is not None:
            self._call("react", it["chat_id"], msg_id, emoji)

    @Slot(str)
    def copyText(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)

    # ---- threads
    @Slot(int)
    def openThread(self, msg_id: int) -> None:
        if self._cur is not None:
            self._call("open_thread", self._cur, msg_id)

    @Slot()
    def closeThread(self) -> None:
        self._close_thread()

    def _close_thread(self) -> None:
        if self._thread is None:
            return
        self._thread = None
        self.thread_messages.clear()
        self._reply = None
        self._set(inThread=False, threadCount=0, replyTarget={}, hasReply=False)

    # ------------------------------------------------------------------ attachments
    def _add_paths(self, paths: List[str]) -> None:
        for p in paths:
            if len(self._attachments) >= MAX_ATTACH:
                self.toast.emit(tr("Up to {n} files at once.").format(n=MAX_ATTACH))
                break
            path = Path(p)
            if not path.is_file():
                continue
            self._attachments.append({"path": str(path), "name": path.name,
                                      "isImage": path.suffix.lower() in IMAGE_EXT,
                                      "source": QUrl.fromLocalFile(str(path)).toString()})
        self._set(attachments=list(self._attachments))

    @Slot("QVariant")
    def addFiles(self, urls: Any) -> None:
        paths = []
        for u in urls or []:
            qu = u if isinstance(u, QUrl) else QUrl(str(u))
            if qu.isLocalFile():
                paths.append(qu.toLocalFile())
        self._add_paths(paths)

    @Slot(result=bool)
    def clipboardHasAttachment(self) -> bool:
        md = QGuiApplication.clipboard().mimeData()
        if md is None:
            return False
        if md.hasImage():
            return True
        return md.hasUrls() and any(u.isLocalFile() for u in md.urls())

    @Slot(result=bool)
    def pasteClipboard(self) -> bool:
        cb = QGuiApplication.clipboard()
        md = cb.mimeData()
        if md is None:
            return False
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            self._add_paths([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
            return True
        if md.hasImage():
            img = cb.image()
            if not img.isNull():
                OUTGOING_DIR.mkdir(parents=True, exist_ok=True)
                path = OUTGOING_DIR / f"clipboard_{int(time.time() * 1000)}.png"
                if img.save(str(path), "PNG"):
                    self._add_paths([str(path)])
                    return True
        return False

    @Slot(int)
    def removeAttachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
            self._set(attachments=list(self._attachments))

    @Slot()
    def clearAttachments(self) -> None:
        self._attachments = []
        self._set(attachments=[])

    # ------------------------------------------------------------------ triggers ("Triggers" tab)
    def _trigger_range(self) -> Tuple[float, float]:
        raw = self.settings.get("trigger_delay", [2.0, 4.0])
        try:
            lo, hi = float(raw[0]), float(raw[1])
        except (TypeError, ValueError, IndexError):
            lo, hi = 2.0, 4.0
        return (max(0.0, min(lo, hi)), max(0.0, max(lo, hi)))

    @staticmethod
    def _trigger_error(code: str) -> str:
        return {"empty": tr("Fill in both fields"), "mode": tr("Unknown match mode"),
                "index": tr("Rule not found")}.get(code, code)

    def _rebuild_triggers(self) -> None:
        rows = [{
            "trigger": r.trigger,
            "reply": r.reply,
            "replies": list(r.replies),
            "repliesCount": len(r.replies),
            "mode": r.mode,
            "wpm": r.wpm,
            "delayS": r.delay_s,
            "realIndex": i
        } for i, r in enumerate(self._triggerbook.rules())]
        self.triggers_model.set_items(rows)
        self.triggersChanged.emit()

    def _commit_triggers(self) -> None:
        self.settings.set("triggers", self._triggerbook.to_json())
        self._save_later()
        self._rebuild_triggers()

    @Slot(str, str, str, result=str)
    def addTrigger(self, trigger: str, reply: str, mode: str) -> str:
        return self.addTriggerFull(trigger, reply, mode, 0, 1.5)

    @Slot(str, str, str, int, float, result=str)
    def addTriggerFull(self, trigger: str, reply: str, mode: str, wpm: int = 0, delay_s: float = 1.5) -> str:
        # If user entered multiple lines in reply box, treat each as a separate template
        lines = [ln.strip() for ln in (reply or "").splitlines() if ln.strip()] or [(reply or "").strip()]
        ok, code = self._triggerbook.add(trigger, reply=lines, mode=mode if mode in TRIGGER_MODES else "equals",
                                         wpm=wpm, delay_s=delay_s)
        if not ok:
            return self._trigger_error(code)
        self._commit_triggers()
        return ""

    @Slot(int, str, result=str)
    def addTriggerReply(self, trigger_index: int, reply: str) -> str:
        idx = int(trigger_index)
        rules = self._triggerbook.rules()
        if not (0 <= idx < len(rules)):
            return self._trigger_error("index")
        r = rules[idx]
        if len(r.replies) >= 50:
            return tr("Maximum 50 replies reached")
        text = (reply or "").strip()
        if not text:
            return self._trigger_error("empty")
        r.replies.append(text)
        self._commit_triggers()
        return ""

    @Slot(int, int, result=bool)
    def removeTriggerReply(self, trigger_index: int, reply_index: int) -> bool:
        idx = int(trigger_index)
        ridx = int(reply_index)
        rules = self._triggerbook.rules()
        if not (0 <= idx < len(rules)):
            return False
        r = rules[idx]
        if not (0 <= ridx < len(r.replies)):
            return False
        if len(r.replies) <= 1:
            return False
        r.replies.pop(ridx)
        self._commit_triggers()
        return True

    @Slot(int, result="QVariantList")
    def getTriggerReplies(self, trigger_index: int) -> List[str]:
        idx = int(trigger_index)
        rules = self._triggerbook.rules()
        if 0 <= idx < len(rules):
            return list(rules[idx].replies)
        return []

    @Slot(int, int, float, result=str)
    def setTriggerSpeed(self, trigger_index: int, wpm: int, delay_s: float) -> str:
        idx = int(trigger_index)
        rules = self._triggerbook.rules()
        if not (0 <= idx < len(rules)):
            return self._trigger_error("index")
        r = rules[idx]
        r.wpm = max(0, min(600, int(wpm)))
        r.delay_s = max(0.0, min(10.0, float(delay_s)))
        self._commit_triggers()
        return ""

    @Slot(int, str, str, str, result=str)
    def updateTrigger(self, index: int, trigger: str, reply: str, mode: str) -> str:
        ok, code = self._triggerbook.update(int(index), trigger, reply, mode)
        if not ok:
            return self._trigger_error(code)
        self.settings.set("triggers", self._triggerbook.to_json())
        self._save_later()
        self._rebuild_triggers()
        return ""

    @Slot(int)
    def removeTrigger(self, index: int) -> None:
        if self._triggerbook.remove(int(index)):
            self._commit_triggers()

    @Slot(bool)
    def setTriggersEnabled(self, value: bool) -> None:
        self.settings.set("triggers_enabled", bool(value))
        self._save_later()
        self.triggersChanged.emit()

    @Slot(float, float)
    def setTriggerDelay(self, lo: float, hi: float) -> None:
        a, b = max(0.0, min(float(lo), float(hi))), max(0.0, max(float(lo), float(hi)))
        self.settings.set("trigger_delay", [round(a, 1), round(b, 1)])
        self._save_later()
        self.triggersChanged.emit()

    def _maybe_trigger(self, slot: int, cid: int, m: Dict[str, Any]) -> None:
        """Somebody wrote a trigger word in the chat you are in: stop typing, finish current line, pause queue, chunk reply at set WPM, resume queue."""
        if not self.settings.get("triggers_enabled", True) or len(self._triggerbook) == 0:
            return
        if slot != self._active or cid != self._cur or m.get("service") or m.get("out"):
            return                                           # only the chat that is OPEN, only other people's messages
        rule = self._triggerbook.match(str(m.get("text") or ""))
        if rule is None:
            return
        now = time.monotonic()
        key = (slot, cid, rule.trigger)
        if now - self._trigger_last.get(key, 0.0) < 4.0:     # one answer per trigger per 4 s: no ping-pong
            return
        self._trigger_last[key] = now
        chosen_reply = rule.pick_reply()
        if not chosen_reply:
            return

        was_autotyper = self.autotyper_engine.running
        if was_autotyper:
            self.autotyper_engine.pause()

        def _on_done() -> None:
            if was_autotyper:
                self.autotyper_engine.resume()

        combo = dict(self.settings.combo_for(self._active, cid))
        params = ComboParams.from_dict(combo)
        delay = float(rule.delay_s)
        self._engine("interject_split", cid, chosen_reply, delay, rule.wpm, params, _on_done)

    # ------------------------------------------------------------------ settings window
    @Slot(int)
    def openSettings(self, tab: int = 0) -> None:
        self.settingsRequested.emit(int(tab))

    # ------------------------------------------------------------------ typo auto-correction ("Errors" tab)
    @staticmethod
    def _corr_error(code: str) -> str:
        return {
            ac.ERR_EMPTY: tr("Fill in both fields"),
            ac.ERR_SAME: tr("The typo and the correct word are the same"),
            ac.ERR_MULTIWORD: tr("The typo must be a single word (no spaces)"),
            ac.ERR_BADCHARS: tr("Only letters and digits (a hyphen or apostrophe inside a word is fine)"),
            ac.ERR_EXISTS: tr("This typo is already in the list"),
            ac.ERR_NO_SEPARATOR: tr("no separator (use = or ->)"),
            ac.ERR_INDEX: tr("Rule not found"),
        }.get(code, code)

    def _rebuild_corrections(self) -> None:
        q = self._corr_filter.casefold()
        rows = [{"wrong": r.wrong, "right": r.right, "realIndex": i}
                for i, r in enumerate(self._rulebook.rules())
                if not q or q in r.wrong.casefold() or q in r.right.casefold()]
        self.corrections_model.set_items(rows)
        self.correctionsChanged.emit()

    def _commit_corrections(self, rebuild: bool = True) -> None:
        """Apply immediately (no restart): new snapshot for the engine + atomic save to settings.json."""
        corrector.set_map(self._rulebook.build_map())
        self.settings.set("autocorrect", self._rulebook.to_json())
        self._save_later()
        if rebuild:
            self._rebuild_corrections()

    @Slot(str, str, result=str)
    def addCorrection(self, wrong: str, right: str) -> str:
        ok, code = self._rulebook.add(wrong, right)
        if not ok:
            return self._corr_error(code)
        self._commit_corrections()
        return ""

    @Slot(int, str, str, result=str)
    def updateCorrection(self, index: int, wrong: str, right: str) -> str:
        ok, code = self._rulebook.update(int(index), wrong, right)
        if not ok:
            return self._corr_error(code)
        self._commit_corrections(rebuild=False)          # keep the list position while the user edits
        rule = self._rulebook.rules()[int(index)]
        for row, it in enumerate(self.corrections_model.items):
            if it.get("realIndex") == int(index):
                it["wrong"], it["right"] = rule.wrong, rule.right
                self.corrections_model.touch(row, "wrong", "right")
                break
        return ""

    @Slot(int)
    def removeCorrection(self, index: int) -> None:
        if self._rulebook.remove(int(index)):
            self._commit_corrections()

    @Slot(str, result=str)
    def addCorrectionsBulk(self, text: str) -> str:
        added, updated, skipped = self._rulebook.add_bulk(text)
        if added or updated:
            self._commit_corrections()
        msg = tr("Added: {a}, updated: {u}, skipped: {s}").format(a=added, u=updated, s=len(skipped))
        for n, line, code in skipped[:8]:
            msg += f"\n{n}: {line}  —  {self._corr_error(code)}"
        if len(skipped) > 8:
            msg += "\n…"
        return msg

    @Slot(str)
    def setCorrectionFilter(self, text: str) -> None:
        self._corr_filter = text.strip()
        self._rebuild_corrections()

    # ------------------------------------------------------------------ Combo controls
    def _refresh_combo(self) -> None:
        chat = self._cur or 0
        c = self.settings.combo_for(self._active, chat)
        self._combo = {"enabled": c["enabled"], "wpm": c["wpm"], "method": c["method"], "minW": c["min_words"],
                       "maxW": c["max_words"], "humanize": c["humanize"], "humanizePct": c["humanize_pct"], "reactionS": c["reaction_s"],
                       "instantSingle": c["instant_single"],
                       "replyAll": c["reply_all"], "perChat": self.settings.per_chat(self._active),
                       "guardEnabled": self.settings.guard()["enabled"], "guardBurst": self.settings.guard()["burst"],
                       "guardPerMinute": self.settings.guard()["per_minute"],
                       "presets": self.settings.preset_names()}
        # automatic message size: what it means right now (speed + interval + the chat's message-rate limit)
        limit = guard_config.effective_per_minute(chat < 0) if guard_config.enabled else 0.0
        lo, hi = auto_range(c["wpm"], c["interval_s"], limit)
        eff = max(c["interval_s"], 60.0 / limit * 1.15) if limit > 0 else c["interval_s"]
        self._combo.update({"autoSize": c["auto_size"], "intervalS": c["interval_s"], "autoMin": lo, "autoMax": hi,
                            "effInterval": round(eff, 1), "wordsPerSec": round(c["wpm"] / 60.0, 1)})
        self.comboChanged.emit()

    @Slot(str, "QVariant")
    def setCombo(self, key: str, value: Any) -> None:
        chat = self._cur or 0
        cur = self.settings.combo_for(self._active, chat)
        if key == "max_words" and int(value) < cur["min_words"]:
            self.settings.set_combo(self._active, chat, "min_words", int(value))
        self.settings.set_combo(self._active, chat, key, value)
        self._refresh_combo()
        self._save_later()

    @Slot()
    def toggleCombo(self) -> None:
        cur = self.settings.combo_for(self._active, self._cur or 0)
        self.setCombo("enabled", not cur["enabled"])

    @Slot(str, "QVariant")
    def setGuard(self, key: str, value: Any) -> None:
        """Endurance: key = enabled | burst | per_minute. Applies immediately to every account."""
        cfg = self.settings.set_guard(key, value)
        guard_config.update(**cfg)
        if key == "enabled" and value:
            guard_config.reset_penalty()
        self._refresh_combo()
        self._save_later()

    @Slot(bool)
    def setPerChat(self, value: bool) -> None:
        self.settings.set_per_chat(self._active, value)
        self._refresh_combo()
        self._save_later()

    @Slot(str)
    def savePreset(self, name: str) -> None:
        name = name.strip()
        if not name:
            return
        self.settings.save_preset(name, self.settings.combo_for(self._active, self._cur or 0))
        self._refresh_combo()
        self._save_later()

    @Slot(str)
    def loadPreset(self, name: str) -> None:
        p = self.settings.get_preset(name)
        if p:
            self.settings.apply_preset_values(self._active, self._cur or 0, p)
            self._refresh_combo()
            self._save_later()

    @Slot(str)
    def deletePreset(self, name: str) -> None:
        self.settings.delete_preset(name)
        self._refresh_combo()
        self._save_later()

    @Slot()
    def pauseQueue(self) -> None:
        if self._cur is not None:
            self._engine("pause", self._send_chat())

    @Slot()
    def resumeQueue(self) -> None:
        if self._cur is not None:
            self._engine("resume", self._send_chat())

    def _send_chat(self) -> int:
        assert self._cur is not None
        return self._thread["send_chat"] if self._thread else self._cur

    @Slot(int)
    def removeGroup(self, group_id: int) -> None:
        if self._cur is not None:
            self._engine("remove_group", self._send_chat(), group_id)

    @Slot()
    def clearQueue(self) -> None:
        if self._cur is not None:
            self._engine("stop", self._send_chat())

    @Slot()
    def stopAll(self) -> None:
        """Stop / Esc: instantly stop typing and drop every queue of the active account."""
        self._engine("stop", None)

    @Slot(result=float)
    def nowMs(self) -> float:
        return _now_ms()

    # ------------------------------------------------------------------ accounts
    @Slot(int)
    def switchAccount(self, slot: int) -> None:
        if slot not in self._acc_info:
            return
        info = self._acc_info[slot]
        if info.get("state") in ("invalid",):
            self._active = slot
            self._login_slot = slot
            self._set(screen="login", loginState="phone", loginBusy=True, activeSlot=slot)
            if self.manager:
                self.bridge.submit(self.manager.begin_login(slot))
            return
        if slot == self._active and self._ui["screen"] == "main":
            return
        self._stop_autotyper()
        self._close_thread()
        self._active = slot
        self._cur = None
        self.messages.clear()
        self.settings.set("active_slot", slot)
        self._save_later()
        self._tick_flood()
        if self._flood_until.get(slot, 0) > _now_ms():
            self._flood_timer.start()
        self._set(screen="main", activeSlot=slot, chatOpen=False, currentChatId=0.0, connection=self._conn.get(slot, "online"),
                  searchQuery="", attachments=[], replyTarget={}, hasReply=False)
        self._attachments = []
        self._refresh_combo()
        self._refresh_panels()
        self.search_model.set_items([])
        self._sync_accounts()
        self.modelsChanged.emit()
        self._folder_sel = fo.ALL
        self._chat_model(slot).set_folder(fo.ALL)
        self._health = {"ping": -1.0, "lag": 0.0, "crypto": True, "rtt": 0.0, "comp": 0.0}
        self.healthChanged.emit()
        self._tabs_timer.start()
        self.accountSwitched.emit()

    @Slot()
    def addAccount(self) -> None:
        if self.manager is None:
            return
        used = set(self._acc_info)
        free = next((s for s in (1, 2, 3) if s not in used), None)
        if free is None:
            self.toast.emit(tr("Maximum 3 accounts."))
            return
        self._login_slot = free
        self._set(screen="login", loginState="phone", loginError="", loginBusy=True, addingAccount=True)
        self.bridge.submit(self.manager.begin_login(free))

    @Slot()
    def cancelAddAccount(self) -> None:
        slot = self._login_slot
        self._login_slot = None
        if slot is not None and self.manager:
            self.bridge.submit(self._cancel_login(slot))
        if any(i.get("state") == "ready" for i in self._acc_info.values()):
            self._set(screen="main", addingAccount=False)

    async def _cancel_login(self, slot: int) -> None:
        if self.manager:
            acc = self.manager.accounts.get(slot)
            if acc is not None:
                await acc.cancel_qr()
            await self.manager.drop_unauthorized(slot)

    @Slot(int)
    def logoutAccount(self, slot: int) -> None:
        if self.manager is not None:
            self.bridge.submit(self.manager.logout(slot))

    # ---- login form
    @Slot(str)
    def loginSendPhone(self, phone: str) -> None:
        if self._login_slot is None or not phone.strip():
            return
        self._set(loginBusy=True, loginError="")
        self._call("send_code", phone, slot=self._login_slot)

    @Slot(str)
    def loginSubmitCode(self, code: str) -> None:
        if self._login_slot is not None and code.strip():
            self._set(loginBusy=True, loginError="")
            self._call("submit_code", code, slot=self._login_slot)

    @Slot(str)
    def loginSubmitPassword(self, password: str) -> None:
        if self._login_slot is not None and password:
            self._set(loginBusy=True, loginError="")
            self._call("submit_password", password, slot=self._login_slot)

    @Slot()
    def loginStartQr(self) -> None:
        if self._login_slot is not None:
            self._set(loginState="qr", loginBusy=True, loginError="", qrSource="")
            self._call("start_qr", slot=self._login_slot)

    @Slot()
    def loginUsePhone(self) -> None:
        if self._login_slot is not None:
            self._call("cancel_qr", slot=self._login_slot)
            self._set(loginState="phone", loginError="", loginBusy=False)

    # ------------------------------------------------------------------ search
    @Slot(str)
    def search(self, query: str) -> None:
        q = query.strip()
        self._set(searchQuery=q)
        self._search_token = q
        self._search_people, self._search_msgs = [], []
        if not q:
            self.search_model.set_items([])
            self._search_timer.stop()
            return
        self._rebuild_search()
        self._search_timer.start()

    def _run_global_search(self) -> None:
        if self._search_token and self._acc_ready():
            self._call("search_global", self._search_token)

    def _rebuild_search(self) -> None:
        q = self._search_token
        items: List[Dict[str, Any]] = []
        scored = []
        for d in self._chat_model(self._active).items:
            s = fuzzy_score(q, d.get("title", ""))
            if s > 0:
                scored.append((s, d))
        scored.sort(key=lambda x: -x[0])
        local_ids = {d["id"] for _, d in scored}
        if scored:
            items.append({"kind": "header", "header": tr("Chats and contacts")})
            for _, d in scored[:12]:
                items.append({"kind": "chat", "chat_id": d["id"], "title": d["title"], "avatar": d.get("avatar", ""),
                              "subtitle": d.get("last_text", ""), "date": d.get("last_date", 0)})
        people = [p for p in self._search_people if p["id"] not in local_ids]
        if people:
            items.append({"kind": "header", "header": tr("Global search")})
            for p in people:
                items.append({"kind": "person", "chat_id": p["id"], "title": p["title"], "avatar": p.get("avatar", ""),
                              "subtitle": p.get("subtitle", "")})
        if self._search_msgs:
            items.append({"kind": "header", "header": tr("Messages")})
            for m in self._search_msgs:
                items.append({"kind": "message", "chat_id": m["chat_id"], "msg_id": m["msg_id"], "title": m["title"],
                              "avatar": m.get("avatar", ""), "subtitle": m["snippet"], "date": m.get("date", 0)})
        self.search_model.set_items(items)

    @Slot("QVariant")
    def openPeer(self, chat_id: Any) -> None:
        cid = int(chat_id)
        if self._chat_model(self._active).get(cid) is not None:
            self.openChat(float(cid))
        else:
            self._pending_open = cid
            self._call("ensure_dialog", cid)

    @Slot("QVariant", int)
    def openSearchMessage(self, chat_id: Any, msg_id: int) -> None:
        cid = int(chat_id)
        self._pending_jump = msg_id
        if cid == self._cur and self._thread is None:
            self._pending_jump = 0
            self.jumpTo(msg_id)
        else:
            self.openPeer(cid)

    # ---- in-chat search
    @Slot(bool)
    def setChatSearchOpen(self, value: bool) -> None:
        self._set(chatSearchOpen=value, chatSearchCount=0, chatSearchIndex=0)
        if not value:
            self.messages.set_query("")
            self.thread_messages.set_query("")
            self._chat_search_ids = []

    def _send_chat_or_none(self) -> Optional[int]:
        if self._cur is None:
            return None
        return self._thread["send_chat"] if self._thread else self._cur

    @Slot(str)
    def chatSearch(self, query: str) -> None:
        q = query.strip()
        self._set(chatQuery=q)
        self.messages.set_query(q)
        self.thread_messages.set_query(q)
        if not q or self._cur is None:
            self._chat_search_ids = []
            self._set(chatSearchCount=0, chatSearchIndex=0)
            return
        self._call("search_in_chat", self._send_chat(), q)

    @Slot(int)
    def chatSearchStep(self, delta: int) -> None:
        n = len(self._chat_search_ids)
        if not n:
            return
        idx = int(self._ui["chatSearchIndex"]) - 1 + delta
        idx %= n
        self._set(chatSearchIndex=idx + 1)
        self.jumpTo(self._chat_search_ids[idx])

    # ------------------------------------------------------------------ settings
    @Slot(str)
    def setTheme(self, theme: str) -> None:
        self.settings.set("theme", theme)
        self._set(darkTheme=theme == "dark")
        self._save_later()

    @Slot(str)
    def setLanguage(self, lang: str) -> None:
        self.settings.set("language", lang)
        i18n.set_language(lang)
        self._set(language=lang)
        self.dictionaryChanged.emit()
        self._save_later()

    @Slot(str, bool)
    def setOption(self, key: str, value: bool) -> None:
        if key in ("sound", "notifications", "debug"):
            self.settings.set(key, value)
            self._set(**{key: value})
            self._save_later()


def ev_key(ev: Dict[str, Any]) -> Tuple[int, int]:
    return ev["slot"], ev["chat_id"]
