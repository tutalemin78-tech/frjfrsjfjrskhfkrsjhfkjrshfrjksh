from __future__ import annotations

import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import folders as fo  # noqa: E402


def d(cid, kind="user", contact=True, muted=False, unread=0, archived=False, folders=None):
    return {"id": cid, "kind": kind, "contact": contact, "muted": muted, "unread": unread, "archived": archived,
            "folders": folders or []}


def peer_id(p):
    return p.id


def make(**kw):
    base = dict(id=1, title="Work", emoticon="💼", include_peers=[], exclude_peers=[], pinned_peers=[], contacts=False,
                non_contacts=False, groups=False, broadcasts=False, bots=False, exclude_muted=False,
                exclude_read=False, exclude_archived=False)
    base.update(kw)
    return NS(**base)


def test_parse_skips_the_default_folder_and_reads_new_style_titles():
    res = NS(filters=[NS(), make(id=2, title=NS(text="Друзья", entities=[]), include_peers=[NS(id=10)])])
    folders = fo.parse_filters(res, peer_id)
    assert [f.id for f in folders] == [2] and folders[0].title == "Друзья" and folders[0].include == {10}
    assert fo.parse_filters([make(id=3, title="Old style")], peer_id)[0].title == "Old style"      # old layers: a list
    assert fo.parse_filters(None, peer_id) == [] and fo.parse_filters(NS(filters=[]), peer_id) == []


def test_explicit_include_and_exclude():
    f = fo.parse_filters([make(include_peers=[NS(id=5)], exclude_peers=[NS(id=6)], groups=True)], peer_id)[0]
    assert fo.belongs(f, d(5, "user"))                       # listed -> in, whatever it is
    assert not fo.belongs(f, d(6, "group"))                  # excluded wins over a category
    assert fo.belongs(f, d(7, "group")) and not fo.belongs(f, d(8, "user"))


def test_category_switches():
    f = fo.Folder(1, "x", contacts=True, bots=True)
    assert fo.belongs(f, d(1, "user", contact=True)) and fo.belongs(f, d(2, "bot"))
    assert not fo.belongs(f, d(3, "user", contact=False)) and not fo.belongs(f, d(4, "group"))
    g = fo.Folder(2, "y", non_contacts=True, broadcasts=True, groups=True)
    assert fo.belongs(g, d(5, "user", contact=False)) and fo.belongs(g, d(6, "channel")) and fo.belongs(g, d(7, "group"))


def test_exclude_flags():
    f = fo.Folder(1, "x", groups=True, exclude_muted=True, exclude_read=True, exclude_archived=True)
    assert fo.belongs(f, d(1, "group", unread=3))
    assert not fo.belongs(f, d(2, "group", unread=3, muted=True))
    assert not fo.belongs(f, d(3, "group", unread=0))
    assert not fo.belongs(f, d(4, "group", unread=3, archived=True))


def test_selection_all_archive_and_custom():
    a, b, c = d(1), d(2, archived=True), d(3, folders=[7])
    assert fo.matches_selection(fo.ALL, a) and not fo.matches_selection(fo.ALL, b)       # All = NOT archived
    assert fo.matches_selection(fo.ARCHIVE, b) and not fo.matches_selection(fo.ARCHIVE, a)
    assert fo.matches_selection(7, c) and not fo.matches_selection(7, a)
    # an archived chat that is in a folder shows in the folder too, like in Telegram
    assert fo.matches_selection(7, d(9, archived=True, folders=[7]))


def test_tabs_and_unread_badges():
    dialogs = [d(1, unread=2), d(2, unread=1, muted=True), d(3, unread=5, archived=True), d(4, folders=[7], unread=4)]
    tabs = fo.tabs([fo.Folder(7, "Work")], dialogs, has_archive=True)
    assert [t["id"] for t in tabs] == [fo.ALL, 7, fo.ARCHIVE]
    by = {t["id"]: t["unread"] for t in tabs}
    assert by[fo.ALL] == 2 and by[7] == 1 and by[fo.ARCHIVE] == 1                         # muted chats are not counted
    assert [t["id"] for t in fo.tabs([], dialogs, has_archive=False)] == [fo.ALL]          # no archive -> no tab


def test_folder_ids_for():
    folders = [fo.Folder(1, "a", groups=True), fo.Folder(2, "b", contacts=True), fo.Folder(3, "c", include={9})]
    assert fo.folder_ids_for(folders, d(9, "group")) == [1, 3]
    assert fo.folder_ids_for(folders, d(1, "user", contact=True)) == [2]
