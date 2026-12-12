"""Paths, .env handling and persistent settings (data/settings.json)."""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)


def _root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = _root()
SESSIONS_DIR = ROOT / "sessions"
BACKUP_DIR = SESSIONS_DIR / "backup"
CACHE_DIR = ROOT / "cache"
AVATAR_DIR = CACHE_DIR / "avatars"
MEDIA_DIR = CACHE_DIR / "media"
DOWNLOAD_DIR = CACHE_DIR / "downloads"
OUTGOING_DIR = CACHE_DIR / "outgoing"
QR_DIR = CACHE_DIR / "qr"
DATA_DIR = ROOT / "data"
LOGS_DIR = ROOT / "logs"
ENV_PATH = ROOT / ".env"
SETTINGS_PATH = DATA_DIR / "settings.json"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
LOCK_PATH = DATA_DIR / "app.lock"
QML_DIR = Path(__file__).resolve().parent / "ui" / "qml"
MAX_ACCOUNTS = 3


def ensure_dirs() -> None:
    for d in (SESSIONS_DIR, BACKUP_DIR, CACHE_DIR, AVATAR_DIR, MEDIA_DIR, DOWNLOAD_DIR,
              OUTGOING_DIR, QR_DIR, DATA_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- .env
def read_env() -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        if ENV_PATH.exists():
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError as exc:
        log.error("Cannot read .env: %s", exc)
    return out


def write_env(updates: Dict[str, str]) -> None:
    cur = read_env()
    cur.update(updates)
    ENV_PATH.write_text("\n".join(f"{k}={v}" for k, v in cur.items()) + "\n", encoding="utf-8")


def get_api_credentials() -> Optional[Tuple[int, str]]:
    env = read_env()
    raw_id = os.environ.get("TG_API_ID") or env.get("TG_API_ID") or ""
    api_hash = os.environ.get("TG_API_HASH") or env.get("TG_API_HASH") or ""
    try:
        api_id = int(raw_id)
    except ValueError:
        return None
    if api_id <= 0 or len(api_hash) < 16:
        return None
    return api_id, api_hash


# --------------------------------------------------------------------------- settings
COMBO_DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "wpm": 300,
    "method": "words",          # "words" | "standard"
    "min_words": 2,
    "max_words": 4,
    "humanize": False,          # ON: text-based rhythm + random +-N% per chunk (the total stays exactly per WPM)
    "humanize_pct": 15,         # Humanize strength, percent
    "reaction_s": 0.0,          # a human reaction time before a NEW burst starts (0 = instant)
    "rhythm": False,            # (old setting, kept for compatibility)
    "instant_single": True,     # a lone 1-2 word message on an empty queue leaves at once
    "instant_first": True,      # first chunk of a long message on an empty queue leaves at once
    "reply_all": False,
    "auto_size": True,          # chunk size follows the speed (a human-like message cadence)
    "interval_s": 1.3,          # auto mode: a message about every N seconds
}
PRESET_KEYS = [k for k in COMBO_DEFAULTS if k != "enabled"]


def sanitize_combo(raw: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(COMBO_DEFAULTS)
    d.update({k: v for k, v in (raw or {}).items() if k in COMBO_DEFAULTS})
    try:
        d["wpm"] = max(30, min(600, int(d["wpm"])))
    except (TypeError, ValueError):
        d["wpm"] = 300
    for key, default in (("min_words", 2), ("max_words", 4)):
        try:
            d[key] = max(1, min(200, int(d[key])))
        except (TypeError, ValueError):
            d[key] = default
    if d["max_words"] < d["min_words"]:
        d["max_words"] = d["min_words"]
    d["method"] = "words"                          # the ONE counting method (words x 60 / WPM)
    if d["method"] not in ("words", "standard"):
        d["method"] = "words"
    for key in ("enabled", "humanize", "reply_all", "rhythm", "instant_single", "instant_first", "auto_size"):
        d[key] = bool(d[key])
    try:
        d["interval_s"] = round(max(0.5, min(5.0, float(d["interval_s"]))), 2)
    except (TypeError, ValueError):
        d["interval_s"] = COMBO_DEFAULTS["interval_s"]
    try:
        d["reaction_s"] = round(max(0.0, min(5.0, float(d["reaction_s"]))), 2)
    except (TypeError, ValueError):
        d["reaction_s"] = 0.0
    try:
        d["humanize_pct"] = max(0, min(40, int(d["humanize_pct"])))
    except (TypeError, ValueError):
        d["humanize_pct"] = 15
    return d


LEGIT_DEFAULTS: Dict[str, Any] = {
    "enabled": False,                # Master toggle ("Хуманизация" button)
    "race_mode": False,              # "Гонка" (ебашинг): maximum typing speed to outpace opponent
    "intensity_pct": 20,             # Speed variation intensity ±% (5..40%)
    "reaction_delay_s": 0.4,         # Realistic thinking/reaction delay before burst (0.0..3.0s)
    "punctuation_pause": True,       # Breathing pauses on commas, dots, dashes
    "complex_word_delay": True,      # Longer words take naturally more time
    "burst_cadence": True,           # Natural rhythmic bursts of 2-4 words
    "micro_jitter": True,            # Subtle micro-variance per keystroke (anti-metronome)
}


def sanitize_legit(raw: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(LEGIT_DEFAULTS)
    if isinstance(raw, dict):
        d.update({k: v for k, v in raw.items() if k in LEGIT_DEFAULTS})
    for k in ("enabled", "race_mode", "punctuation_pause", "complex_word_delay", "burst_cadence", "micro_jitter"):
        d[k] = bool(d.get(k, LEGIT_DEFAULTS[k]))
    try:
        d["intensity_pct"] = max(5, min(40, int(d.get("intensity_pct", 20))))
    except (TypeError, ValueError):
        d["intensity_pct"] = 20
    try:
        d["reaction_delay_s"] = round(max(0.0, min(5.0, float(d.get("reaction_delay_s", 0.4)))), 2)
    except (TypeError, ValueError):
        d["reaction_delay_s"] = 0.4
    return d


DEFAULTS: Dict[str, Any] = {
    "theme": "light",
    "language": "en",
    "sound": True,
    "notifications": True,
    "debug": False,
    "active_slot": 1,
    "accounts": {},
    "presets": {},
    "stats": {},
    "autocorrect": [],            # [{"wrong": "...", "right": "..."}]
    "guard": {"enabled": True, "burst": 20, "per_minute": 40},   # endurance: FloodWait protection
    "hide_online": True,         # never show "online" (the app keeps telling Telegram it is offline)
    "triggers_enabled": True,    # auto-replies to trigger words in the chat that is open
    "bound_words": None,          # words never sent alone (None = built-in list)
    "triggers": [],              # [{"trigger": "123", "replies": ["123"], "mode": "equals", "wpm": 0, "delay_s": 1.5}]
    "trigger_delay": [2.0, 4.0], # seconds to wait before a trigger reply
    "legit": dict(LEGIT_DEFAULTS), # humanization / legit typing settings
}

# keys that no longer exist: removed from old settings files on load
REMOVED_COMBO_KEYS = ("show_typing",)


class Settings:
    """Thread-safe JSON settings store with atomic writes."""

    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.data: Dict[str, Any] = deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        with self._lock:
            try:
                if self.path.exists():
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        self.data.update(loaded)
                        self._migrate()
            except (OSError, ValueError) as exc:
                log.error("settings.json is broken (%s); starting from defaults", exc)
                try:
                    self.path.replace(self.path.with_suffix(".broken"))
                except OSError:
                    pass

    def _migrate(self) -> None:
        """Drop settings that were removed from the app (e.g. the old "typing..." status option)."""
        def clean(d: Any) -> None:
            if isinstance(d, dict):
                for k in REMOVED_COMBO_KEYS:
                    d.pop(k, None)

        accs = self.data.get("accounts")
        if isinstance(accs, dict):
            for acc in accs.values():
                if not isinstance(acc, dict):
                    continue
                clean(acc.get("combo"))
                chats = acc.get("chats")
                if isinstance(chats, dict):
                    for over in chats.values():
                        clean(over)
        presets = self.data.get("presets")
        if isinstance(presets, dict):
            for p in presets.values():
                clean(p)
        if not isinstance(self.data.get("autocorrect"), list):
            self.data["autocorrect"] = []
        if int(self.data.get("ver", 1) or 1) < 3:
            # v3: plain, exact counting (words x 60 / WPM). Humanize is OFF until the user switches it on.
            def humanize_on(d: Any) -> None:
                if isinstance(d, dict):
                    if "humanize" in d:
                        d["humanize"] = False
                    if "rhythm" in d:
                        d["rhythm"] = False
                    d.pop("method", None)

            if isinstance(accs, dict):
                for acc in accs.values():
                    if isinstance(acc, dict):
                        humanize_on(acc.get("combo"))
                        if isinstance(acc.get("chats"), dict):
                            for over in acc["chats"].values():
                                humanize_on(over)
            if isinstance(presets, dict):
                for p in presets.values():
                    humanize_on(p)
            self.data["ver"] = 3

    def save(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError as exc:
                log.error("Cannot save settings: %s", exc)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self.data[key] = value

    # ---- per-account / per-chat combo configuration
    def guard(self) -> Dict[str, Any]:
        """Endurance (FloodWait protection) settings, always sanitized."""
        raw = self.get("guard", {})
        raw = raw if isinstance(raw, dict) else {}
        def num(key: str, lo: int, hi: int, default: int) -> int:
            try:
                return max(lo, min(hi, int(raw.get(key, default))))
            except (TypeError, ValueError):
                return default
        return {"enabled": bool(raw.get("enabled", True)), "burst": num("burst", 3, 60, 20),
                "per_minute": num("per_minute", 6, 120, 40)}

    def set_guard(self, key: str, value: Any) -> Dict[str, Any]:
        cur = self.guard()
        if key == "enabled":
            cur["enabled"] = bool(value)
        elif key in ("burst", "per_minute"):
            cur[key] = int(value)
        self.set("guard", cur)
        return self.guard()

    def _acc(self, slot: int) -> Dict[str, Any]:
        accs = self.data.setdefault("accounts", {})
        return accs.setdefault(str(slot), {"combo": dict(COMBO_DEFAULTS), "per_chat": False, "chats": {}})

    def per_chat(self, slot: int) -> bool:
        return bool(self._acc(slot).get("per_chat", False))

    def set_per_chat(self, slot: int, value: bool) -> None:
        self._acc(slot)["per_chat"] = bool(value)

    def combo_for(self, slot: int, chat_id: int) -> Dict[str, Any]:
        acc = self._acc(slot)
        base = sanitize_combo(acc.get("combo", {}))
        if acc.get("per_chat"):
            over = acc.get("chats", {}).get(str(chat_id))
            if over:
                base.update(over)
        return sanitize_combo(base)

    def set_combo(self, slot: int, chat_id: int, key: str, value: Any) -> Dict[str, Any]:
        acc = self._acc(slot)
        if acc.get("per_chat"):
            chats = acc.setdefault("chats", {})
            cur = chats.get(str(chat_id)) or self.combo_for(slot, chat_id)
            cur = dict(cur)
            cur[key] = value
            chats[str(chat_id)] = sanitize_combo(cur)
        else:
            cur = dict(acc.get("combo", {}))
            cur[key] = value
            acc["combo"] = sanitize_combo(cur)
        return self.combo_for(slot, chat_id)

    def apply_preset_values(self, slot: int, chat_id: int, values: Dict[str, Any]) -> Dict[str, Any]:
        for k in PRESET_KEYS:
            if k in values:
                self.set_combo(slot, chat_id, k, values[k])
        return self.combo_for(slot, chat_id)

    # ---- presets
    def preset_names(self) -> List[str]:
        return sorted(self.data.get("presets", {}).keys())

    def save_preset(self, name: str, combo: Dict[str, Any]) -> None:
        self.data.setdefault("presets", {})[name] = {k: combo[k] for k in PRESET_KEYS if k in combo}

    def get_preset(self, name: str) -> Optional[Dict[str, Any]]:
        return self.data.get("presets", {}).get(name)

    # ---- legit / humanization settings
    def legit(self) -> Dict[str, Any]:
        return sanitize_legit(self.get("legit", {}))

    def set_legit(self, key: str, value: Any) -> Dict[str, Any]:
        cur = self.legit()
        cur[key] = value
        san = sanitize_legit(cur)
        self.set("legit", san)
        return san

    def delete_preset(self, name: str) -> None:
        self.data.get("presets", {}).pop(name, None)
