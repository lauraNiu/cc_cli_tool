"""Full-screen terminal browser for Claude Code sessions & messages.

`cc browse` launches this. It lets you navigate every session of the current
project, scroll the assistant turns, full-text search across all sessions, and
copy / bookmark a message — all without leaving the terminal.

Layout:
    ┌──────────────┬───────────────────────┬────────────────────────┐
    │ Sessions     │ Turns (current view)  │ Message preview        │
    │ (left)       │ (middle, searchable)  │ (right, markdown)      │
    └──────────────┴───────────────────────┴────────────────────────┘

Keys: ↑/↓ move · Tab switch pane · / search · c copy · b bookmark · q quit

textual is an optional dependency; `cc browse` degrades gracefully if missing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .clipboard import copy_text
from .jsonl import (
    SessionInfo,
    get_assistant_messages,
    list_sessions,
    search_messages,
)
from .store import add_bookmark

try:
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical
    from textual.widgets import (
        Footer,
        Header,
        Input,
        ListItem,
        ListView,
        Markdown,
        Static,
    )

    _HAS_TEXTUAL = True
except ImportError:  # pragma: no cover - exercised only without textual
    _HAS_TEXTUAL = False


@dataclass
class _Row:
    """One selectable assistant message in the middle pane."""

    session_id: str
    session_path: object  # Path
    uuid: str
    timestamp: str
    turn: int
    text: str
    label: str  # what shows in the list


def _fmt_ts(ts: str) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(ts.rstrip("Z")).replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return ts[:16]


def _mtime_iso(mtime: float) -> str:
    return _fmt_ts(datetime.fromtimestamp(mtime, timezone.utc).isoformat())


if _HAS_TEXTUAL:

    class BrowserApp(App):
        """Textual app for browsing sessions and messages."""

        CSS = """
        Screen { layout: vertical; }
        #search { dock: top; height: 3; border: round $accent; }
        #body { height: 1fr; }
        #left { width: 28; border-right: solid $panel; }
        #middle { width: 48; border-right: solid $panel; }
        #right { width: 1fr; padding: 0 1; }
        .pane-title { background: $panel; color: $text; text-style: bold; padding: 0 1; }
        ListView { height: 1fr; }
        """

        BINDINGS = [
            Binding("q", "quit", "Quit"),
            Binding("slash", "focus_search", "Search", key_display="/"),
            Binding("c", "copy_msg", "Copy"),
            Binding("b", "bookmark_msg", "Bookmark"),
            Binding("escape", "clear_search", "Clear search"),
            Binding("tab", "focus_next", "Next pane", show=False),
        ]

        def __init__(self, cwd: str) -> None:
            super().__init__()
            self.cwd = cwd
            self.sessions: list[SessionInfo] = list_sessions(cwd)
            self.rows: list[_Row] = []  # currently displayed middle rows
            self.current_row: _Row | None = None
            self.active_session: SessionInfo | None = (
                self.sessions[0] if self.sessions else None
            )
            self.search_query: str = ""

        # ── compose ──────────────────────────────────────────────────────────

        def compose(self) -> ComposeResult:
            yield Header(show_clock=False)
            yield Input(
                placeholder="搜索所有 session（回车确认，Esc 清除）…", id="search"
            )
            with Horizontal(id="body"):
                with Vertical(id="left"):
                    yield Static("Sessions", classes="pane-title")
                    yield ListView(id="session_list")
                with Vertical(id="middle"):
                    yield Static("Turns", classes="pane-title", id="middle_title")
                    yield ListView(id="turn_list")
                with Vertical(id="right"):
                    yield Static("Message", classes="pane-title")
                    yield Markdown("", id="preview")
            yield Footer()

        def on_mount(self) -> None:
            self._populate_sessions()
            if self.active_session:
                self._load_turns_for_session(self.active_session)

        # ── data population ──────────────────────────────────────────────────

        def _populate_sessions(self) -> None:
            lv = self.query_one("#session_list", ListView)
            lv.clear()
            for s in self.sessions:
                count = self._safe_count(s)
                label = f"{s.session_id[:8]}  {s.git_branch or '-'}\n  {_mtime_iso(s.mtime)} · {count} msgs"
                lv.append(ListItem(Static(label)))
            if self.sessions:
                lv.index = 0

        def _safe_count(self, s: SessionInfo) -> int:
            try:
                return len(get_assistant_messages(s.path))
            except OSError:
                return 0

        def _load_turns_for_session(self, s: SessionInfo) -> None:
            self.search_query = ""
            self.active_session = s
            self.query_one("#middle_title", Static).update(
                f"Turns · {s.session_id[:8]}"
            )
            rows: list[_Row] = []
            try:
                msgs = get_assistant_messages(s.path)
            except OSError:
                msgs = []
            for turn, m in enumerate(msgs, start=1):
                preview = " ".join(m.text.split())[:60]
                rows.append(
                    _Row(
                        session_id=m.session_id or s.session_id,
                        session_path=s.path,
                        uuid=m.uuid,
                        timestamp=m.timestamp,
                        turn=turn,
                        text=m.text,
                        label=f"#{turn} [{_fmt_ts(m.timestamp)}]\n  {preview}",
                    )
                )
            self._set_rows(rows)

        def _load_search_results(self, query: str) -> None:
            self.search_query = query
            self.query_one("#middle_title", Static).update(f"Search · {query!r}")
            rows: list[_Row] = []
            for h in search_messages(self.cwd, query, limit=100):
                rows.append(
                    _Row(
                        session_id=h.session_id,
                        session_path=h.path,
                        uuid=h.uuid,
                        timestamp=h.timestamp,
                        turn=h.turn,
                        text=h.text,
                        label=f"{h.session_id[:8]} #{h.turn} [{_fmt_ts(h.timestamp)}]\n  {h.snippet[:60]}",
                    )
                )
            self._set_rows(rows)

        def _set_rows(self, rows: list[_Row]) -> None:
            self.rows = rows
            lv = self.query_one("#turn_list", ListView)
            lv.clear()
            for r in rows:
                lv.append(ListItem(Static(r.label)))
            if rows:
                lv.index = 0
                self._show_preview(rows[0])
            else:
                self.current_row = None
                self.query_one("#preview", Markdown).update("*没有匹配的消息。*")

        def _show_preview(self, row: _Row) -> None:
            self.current_row = row
            self.query_one("#preview", Markdown).update(row.text or "*(空消息)*")

        # ── events ───────────────────────────────────────────────────────────

        def on_list_view_selected(self, event: ListView.Selected) -> None:
            self._handle_list_change(event.list_view, event.list_view.index)

        def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
            self._handle_list_change(event.list_view, event.list_view.index)

        def _handle_list_change(self, lv, index) -> None:
            if index is None:
                return
            if lv.id == "session_list":
                if 0 <= index < len(self.sessions):
                    self._load_turns_for_session(self.sessions[index])
            elif lv.id == "turn_list":
                if 0 <= index < len(self.rows):
                    self._show_preview(self.rows[index])

        def on_input_submitted(self, event: Input.Submitted) -> None:
            q = event.value.strip()
            if q:
                self._load_search_results(q)
            elif self.active_session:
                self._load_turns_for_session(self.active_session)
            self.query_one("#turn_list", ListView).focus()

        # ── actions ──────────────────────────────────────────────────────────

        def action_focus_search(self) -> None:
            self.query_one("#search", Input).focus()

        def action_clear_search(self) -> None:
            self.query_one("#search", Input).value = ""
            if self.active_session:
                self._load_turns_for_session(self.active_session)

        def action_copy_msg(self) -> None:
            if not self.current_row:
                self.notify("没有选中的消息", severity="warning")
                return
            ok, info = copy_text(self.current_row.text)
            self.notify(f"{'已复制' if ok else '复制失败'}: {info}")

        def action_bookmark_msg(self) -> None:
            if not self.current_row:
                self.notify("没有选中的消息", severity="warning")
                return
            r = self.current_row
            bid = add_bookmark(self.cwd, r.session_id, r.uuid, None)
            self.notify(f"已加书签 #{bid}（session {r.session_id[:8]} #{r.turn}）")


def run_browser(cwd: str) -> None:
    """Launch the TUI browser. Raises ImportError if textual is unavailable."""
    if not _HAS_TEXTUAL:
        raise ImportError("textual is required for `cc browse`")
    BrowserApp(cwd).run()
