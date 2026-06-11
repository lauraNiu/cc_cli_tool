"""Tests for cc_sidecar.store (SQLite persistence)."""

from __future__ import annotations

CWD = "/proj/x"


# ── memos ────────────────────────────────────────────────────────────────────


def test_memo_crud_lifecycle(store):
    mid = store.add_memo(CWD, "write tests", tag="next")
    assert isinstance(mid, int)

    open_memos = store.list_memos(CWD, only_open=True)
    assert len(open_memos) == 1
    assert open_memos[0]["id"] == mid
    assert open_memos[0]["content"] == "write tests"
    assert open_memos[0]["tag"] == "next"
    assert open_memos[0]["done"] == 0

    assert store.mark_memo_done(mid) is True
    # Marking again is a no-op (already done) -> False.
    assert store.mark_memo_done(mid) is False
    assert store.list_memos(CWD, only_open=True) == []

    # Still visible when including done.
    all_memos = store.list_memos(CWD)
    assert len(all_memos) == 1
    assert all_memos[0]["done"] == 1
    assert all_memos[0]["done_at"] is not None


def test_memo_delete(store):
    mid = store.add_memo(CWD, "temp")
    assert store.delete_memo(mid) is True
    assert store.delete_memo(mid) is False  # already gone
    assert store.get_memo(mid) is None


def test_memo_tag_filter(store):
    store.add_memo(CWD, "a next thing", tag="next")
    store.add_memo(CWD, "an idea", tag="idea")
    store.add_memo(CWD, "plain")

    nexts = store.list_memos(CWD, tag="next")
    assert [m["content"] for m in nexts] == ["a next thing"]


def test_memo_scoped_by_cwd(store):
    store.add_memo("/proj/a", "for a")
    store.add_memo("/proj/b", "for b")
    assert len(store.list_memos("/proj/a")) == 1
    assert len(store.list_memos("/proj/b")) == 1
    assert store.list_memos("/proj/a")[0]["content"] == "for a"


# ── pins ─────────────────────────────────────────────────────────────────────


def test_pin_set_get_upsert_clear(store):
    assert store.get_pin(CWD) is None

    store.set_pin(CWD, "north star v1")
    assert store.get_pin(CWD) == "north star v1"

    # UPSERT: setting again overwrites rather than duplicating.
    store.set_pin(CWD, "north star v2")
    assert store.get_pin(CWD) == "north star v2"
    assert len(store.list_pins()) == 1

    assert store.clear_pin(CWD) is True
    assert store.clear_pin(CWD) is False  # nothing to clear now
    assert store.get_pin(CWD) is None


def test_list_pins_multiple(store):
    store.set_pin("/proj/a", "pa")
    store.set_pin("/proj/b", "pb")
    pins = store.list_pins()
    assert {p["cwd"] for p in pins} == {"/proj/a", "/proj/b"}


# ── bookmarks ────────────────────────────────────────────────────────────────


def test_bookmark_crud(store):
    bid = store.add_bookmark(CWD, "sess-1", "uuid-1", note="key answer")
    rows = store.list_bookmarks(CWD)
    assert len(rows) == 1
    assert rows[0]["id"] == bid
    assert rows[0]["session_id"] == "sess-1"
    assert rows[0]["message_uuid"] == "uuid-1"
    assert rows[0]["note"] == "key answer"

    assert store.delete_bookmark(bid) is True
    assert store.delete_bookmark(bid) is False
    assert store.list_bookmarks(CWD) == []


# ── cwd_summary ──────────────────────────────────────────────────────────────


def test_cwd_summary_counts(store):
    store.set_pin(CWD, "goal")
    store.add_memo(CWD, "next1", tag="next")
    store.add_memo(CWD, "next2", tag="next")
    store.add_memo(CWD, "idea1", tag="idea")
    done_id = store.add_memo(CWD, "done one", tag="next")
    store.mark_memo_done(done_id)

    s = store.cwd_summary(CWD)
    assert s["pin"] == "goal"
    # open memos: next1, next2, idea1 (done one excluded) = 3
    assert s["open_memo_count"] == 3
    # next-tagged & open: next1, next2 = 2
    assert s["next_count"] == 2
