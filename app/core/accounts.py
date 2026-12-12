"""Account slots (up to 3 accounts, all connected in parallel). Runs in the engine loop."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, List, Optional

from ..config import ACCOUNTS_PATH, MAX_ACCOUNTS, SESSIONS_DIR
from .telegram_service import Sink, TelegramAccount

log = logging.getLogger(__name__)


class AccountManager:
    def __init__(self, sink: Sink, api_id: int, api_hash: str, lang: str = "en") -> None:
        self._sink = sink
        self.api_id = api_id
        self.api_hash = api_hash
        self.lang = lang
        self.accounts: Dict[int, TelegramAccount] = {}
        self.meta: Dict[str, Dict[str, Any]] = {}
        self._load_meta()

    # ---- metadata (data/accounts.json)
    def _load_meta(self) -> None:
        try:
            if ACCOUNTS_PATH.exists():
                raw = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.meta = {str(k): v for k, v in raw.get("slots", {}).items() if isinstance(v, dict)}
        except (OSError, ValueError) as exc:
            log.error("accounts.json unreadable: %s", exc)

    def _save_meta(self) -> None:
        try:
            ACCOUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = ACCOUNTS_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps({"slots": self.meta}, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, ACCOUNTS_PATH)
        except OSError as exc:
            log.error("cannot save accounts.json: %s", exc)

    def _wrap(self, ev: Dict[str, Any]) -> None:
        if ev.get("type") == "ready":
            self.meta[str(ev["slot"])] = {"name": ev.get("name", ""), "phone": ev.get("phone", ""),
                                          "user_id": ev.get("user_id", 0)}
            self._save_meta()
        self._sink(ev)

    # ---- lifecycle
    def known_slots(self) -> List[int]:
        slots = set()
        for s in range(1, MAX_ACCOUNTS + 1):
            if str(s) in self.meta or (SESSIONS_DIR / f"acc{s}.session").exists():
                slots.add(s)
        return sorted(slots)

    def free_slot(self) -> Optional[int]:
        for s in range(1, MAX_ACCOUNTS + 1):
            if s not in self.accounts and s not in self.known_slots():
                return s
        return None

    def _create(self, slot: int, had_session: bool) -> TelegramAccount:
        acc = TelegramAccount(slot, self.api_id, self.api_hash, self._wrap, self.lang, had_session)
        self.accounts[slot] = acc
        return acc

    async def start_all(self) -> None:
        slots = self.known_slots()
        self._sink({"type": "accounts_init", "slot": 0,
                    "slots": [{"slot": s, **self.meta.get(str(s), {})} for s in slots]})
        if not slots:
            self._sink({"type": "no_accounts", "slot": 0})
            return
        for s in slots:
            acc = self._create(s, had_session=str(s) in self.meta)
            asyncio.ensure_future(acc.start())

    async def begin_login(self, slot: int) -> None:
        acc = self.accounts.get(slot)
        if acc is None:
            acc = self._create(slot, had_session=False)
            await acc.start()
        elif acc.state in ("login", "new", "error"):
            await acc.cancel_qr()
            acc.had_session = False
            acc.emit("login", state="phone")

    async def logout(self, slot: int) -> None:
        acc = self.accounts.pop(slot, None)
        if acc is not None:
            await acc.logout()
        self.meta.pop(str(slot), None)
        self._save_meta()
        self._sink({"type": "logged_out", "slot": slot})

    async def drop_unauthorized(self, slot: int) -> None:
        """Cancel adding an account that never finished logging in."""
        acc = self.accounts.get(slot)
        if acc is not None and acc.state != "ready":
            self.accounts.pop(slot, None)
            await acc.close()

    async def shutdown(self) -> None:
        await asyncio.gather(*(a.close() for a in list(self.accounts.values())), return_exceptions=True)
