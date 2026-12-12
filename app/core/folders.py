"""Chat folders: Telegram's own folders ("dialog filters") and the Archive.

Pure logic (no Qt / Telethon) so it can be unit-tested. A chat belongs to a Telegram folder when

    (it is in the folder's "include" list  OR  it matches one of the category switches:
     contacts / non-contacts / groups / channels / bots)
    AND it is not in the "exclude" list
    AND not (the folder excludes muted chats and the chat is muted)
    AND not (the folder excludes read chats and the chat has no unread messages)
    AND not (the folder excludes archived chats and the chat is archived).

Pseudo folders used by the UI:  ALL (-1) = every chat that is NOT archived,  ARCHIVE (-2) = the archived chats.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

ALL = -1
ARCHIVE = -2


@dataclass
class Folder:
    id: int
    title: str
    emoji: str = ""
    include: Set[int] = field(default_factory=set)
    exclude: Set[int] = field(default_factory=set)
    pinned: List[int] = field(default_factory=list)
    contacts: bool = False
    non_contacts: bool = False
    groups: bool = False
    broadcasts: bool = False
    bots: bool = False
    exclude_muted: bool = False
    exclude_read: bool = False
    exclude_archived: bool = False

    @property
    def has_categories(self) -> bool:
        return any((self.contacts, self.non_contacts, self.groups, self.broadcasts, self.bots))


def _text(value: Any) -> str:
    """A folder title is a plain string in old layers and a TextWithEntities in new ones."""
    return str(getattr(value, "text", value) or "")


def parse_filters(res: Any, peer_id: Callable[[Any], int]) -> List[Folder]:
    """Convert the result of messages.GetDialogFilters into Folder objects (duck-typed, works on any layer).

    `peer_id` turns an InputPeer into the marked id used everywhere else (telethon.utils.get_peer_id)."""
    items = getattr(res, "filters", res) or []
    out: List[Folder] = []
    for f in items:
        if not hasattr(f, "include_peers") or getattr(f, "id", None) is None:
            continue                                            # the built-in "All chats" (DialogFilterDefault)
        def ids(peers: Any) -> List[int]:
            result: List[int] = []
            for p in peers or []:
                try:
                    result.append(int(peer_id(p)))
                except Exception:  # noqa: BLE001 - a peer we cannot resolve is simply not matched
                    continue
            return result

        out.append(Folder(
            id=int(f.id), title=_text(getattr(f, "title", "")) or f"#{f.id}", emoji=str(getattr(f, "emoticon", "") or ""),
            include=set(ids(getattr(f, "include_peers", []))) | set(ids(getattr(f, "pinned_peers", []))),
            exclude=set(ids(getattr(f, "exclude_peers", []))), pinned=ids(getattr(f, "pinned_peers", [])),
            contacts=bool(getattr(f, "contacts", False)), non_contacts=bool(getattr(f, "non_contacts", False)),
            groups=bool(getattr(f, "groups", False)), broadcasts=bool(getattr(f, "broadcasts", False)),
            bots=bool(getattr(f, "bots", False)), exclude_muted=bool(getattr(f, "exclude_muted", False)),
            exclude_read=bool(getattr(f, "exclude_read", False)),
            exclude_archived=bool(getattr(f, "exclude_archived", False))))
    return out


def belongs(folder: Folder, d: Dict[str, Any]) -> bool:
    """Does dialog `d` (keys: id, kind, contact, muted, unread, archived) belong to `folder`?"""
    cid = d.get("id")
    if cid in folder.exclude:
        return False
    if folder.exclude_muted and d.get("muted"):
        return False
    if folder.exclude_read and not d.get("unread"):
        return False
    if folder.exclude_archived and d.get("archived"):
        return False
    if cid in folder.include:
        return True
    kind = d.get("kind", "")
    if kind == "bot":
        return folder.bots
    if kind in ("user", "saved"):
        return folder.contacts if d.get("contact") else folder.non_contacts
    if kind == "group":
        return folder.groups
    if kind == "channel":
        return folder.broadcasts
    return False


def folder_ids_for(folders: Iterable[Folder], d: Dict[str, Any]) -> List[int]:
    return [f.id for f in folders if belongs(f, d)]


def matches_selection(selected: int, d: Dict[str, Any]) -> bool:
    """The rule the chat list uses: is `d` visible under the selected tab?"""
    if selected == ALL:
        return not d.get("archived")
    if selected == ARCHIVE:
        return bool(d.get("archived"))
    return selected in (d.get("folders") or [])


def tabs(folders: List[Folder], dialogs: Iterable[Dict[str, Any]], has_archive: bool) -> List[Dict[str, Any]]:
    """Tab bar content: All chats, every Telegram folder, Archive. `unread` counts chats (not messages) that have
    unread messages and are not muted, like Telegram's badges."""
    items = list(dialogs)

    def count(selected: int) -> int:
        return sum(1 for d in items if matches_selection(selected, d) and d.get("unread") and not d.get("muted"))

    result = [{"id": ALL, "title": "", "emoji": "", "unread": count(ALL)}]
    for f in folders:
        result.append({"id": f.id, "title": f.title, "emoji": f.emoji, "unread": count(f.id)})
    if has_archive:
        result.append({"id": ARCHIVE, "title": "", "emoji": "", "unread": count(ARCHIVE)})
    return result
