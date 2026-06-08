"""SQLite persistence layer for memos and pins.

All writes use WAL mode for safe concurrent access with the web server.
No ORM — plain sqlite3 + dicts.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from .paths import db_path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=1)
def _conn() -> sqlite3.Connection:
    path = db_path()
    con = sqlite3.connect(str(path), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    _init_schema(con)
    return con


def _init_schema(con: sqlite3.Connection) -> None:
    con.executescript("""
        CREATE TABLE IF NOT EXISTS memos (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            cwd        TEXT    NOT NULL,
            content    TEXT    NOT NULL,
            tag        TEXT,
            done       INTEGER NOT NULL DEFAULT 0,
            created_at TEXT    NOT NULL,
            done_at    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_memos_cwd_done ON memos(cwd, done);

        CREATE TABLE IF NOT EXISTS pins (
            cwd        TEXT PRIMARY KEY,
            content    TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bookmarks (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            cwd          TEXT NOT NULL,
            session_id   TEXT NOT NULL,
            message_uuid TEXT NOT NULL,
            note         TEXT,
            created_at   TEXT NOT NULL
        );
    """)
    con.commit()


# ── memos ──────────────────────────────────────────────────────────────────


def add_memo(cwd: str, content: str, tag: str | None = None) -> int:
    con = _conn()
    cur = con.execute(
        "INSERT INTO memos (cwd, content, tag, done, created_at) VALUES (?,?,?,0,?)",
        (cwd, content, tag, _now()),
    )
    con.commit()
    return cur.lastrowid  # type: ignore[return-value]


def list_memos(
    cwd: str,
    *,
    only_open: bool = False,
    tag: str | None = None,
) -> list[dict]:
    q = "SELECT * FROM memos WHERE cwd = ?"
    params: list = [cwd]
    if only_open:
        q += " AND done = 0"
    if tag is not None:
        q += " AND tag = ?"
        params.append(tag)
    q += " ORDER BY done ASC, created_at ASC"
    rows = _conn().execute(q, params).fetchall()
    return [dict(r) for r in rows]


def get_memo(memo_id: int) -> dict | None:
    row = _conn().execute("SELECT * FROM memos WHERE id = ?", (memo_id,)).fetchone()
    return dict(row) if row else None


def mark_memo_done(memo_id: int) -> bool:
    con = _conn()
    cur = con.execute(
        "UPDATE memos SET done=1, done_at=? WHERE id=? AND done=0",
        (_now(), memo_id),
    )
    con.commit()
    return cur.rowcount > 0


def delete_memo(memo_id: int) -> bool:
    con = _conn()
    cur = con.execute("DELETE FROM memos WHERE id=?", (memo_id,))
    con.commit()
    return cur.rowcount > 0


# ── pins ───────────────────────────────────────────────────────────────────


def set_pin(cwd: str, content: str) -> None:
    con = _conn()
    con.execute(
        "INSERT INTO pins (cwd, content, updated_at) VALUES (?,?,?)"
        " ON CONFLICT(cwd) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
        (cwd, content, _now()),
    )
    con.commit()


def get_pin(cwd: str) -> str | None:
    row = _conn().execute("SELECT content FROM pins WHERE cwd=?", (cwd,)).fetchone()
    return row["content"] if row else None


def clear_pin(cwd: str) -> bool:
    con = _conn()
    cur = con.execute("DELETE FROM pins WHERE cwd=?", (cwd,))
    con.commit()
    return cur.rowcount > 0


def list_pins() -> list[dict]:
    rows = _conn().execute("SELECT * FROM pins ORDER BY updated_at DESC").fetchall()
    return [dict(r) for r in rows]


# ── bookmarks ──────────────────────────────────────────────────────────────


def add_bookmark(cwd: str, session_id: str, message_uuid: str, note: str | None = None) -> int:
    con = _conn()
    cur = con.execute(
        "INSERT INTO bookmarks (cwd, session_id, message_uuid, note, created_at) VALUES (?,?,?,?,?)",
        (cwd, session_id, message_uuid, note, _now()),
    )
    con.commit()
    return cur.lastrowid  # type: ignore[return-value]


def list_bookmarks(cwd: str) -> list[dict]:
    rows = _conn().execute(
        "SELECT * FROM bookmarks WHERE cwd=? ORDER BY created_at DESC", (cwd,)
    ).fetchall()
    return [dict(r) for r in rows]


def delete_bookmark(bookmark_id: int) -> bool:
    con = _conn()
    cur = con.execute("DELETE FROM bookmarks WHERE id=?", (bookmark_id,))
    con.commit()
    return cur.rowcount > 0


# ── summary ────────────────────────────────────────────────────────────────


def cwd_summary(cwd: str) -> dict:
    pin = get_pin(cwd)
    open_memos = list_memos(cwd, only_open=True)
    next_memos = [m for m in open_memos if m.get("tag") == "next"]
    return {
        "pin": pin,
        "open_memo_count": len(open_memos),
        "next_count": len(next_memos),
    }
