"""cc-sidecar MCP Server.

Exposes memo / pin / bookmark / session tools so Claude can read and write
project state directly from within a conversation, without the user needing
to run CLI commands separately.

Run via:
    python -m cc_sidecar.mcp_server          # stdio (for Claude Code)
    cc mcp                                   # same, via CLI entry point

Configure in ~/.claude/settings.json:
    {
      "mcpServers": {
        "cc-sidecar": {
          "command": "cc",
          "args": ["mcp"]
        }
      }
    }
"""

from __future__ import annotations

import os
from pathlib import Path

from fastmcp import FastMCP

from .audit import audit_summary, parse_audit
from .jsonl import (
    get_assistant_messages,
    latest_session,
    search_messages,
    session_usage,
)
from .paths import current_cwd
from .perms import list_all_scopes
from .store import (
    add_bookmark,
    add_memo,
    clear_pin,
    cwd_summary,
    delete_bookmark,
    delete_memo,
    get_pin,
    list_bookmarks,
    list_memos,
    mark_memo_done,
    set_pin,
)

mcp = FastMCP(
    "cc-sidecar",
    instructions=(
        "Tools for managing per-project memos, north-star pins, message bookmarks, "
        "and reading Claude Code session state. Always use the caller's working "
        "directory as `cwd` unless the user specifies a different project."
    ),
)

# ── helpers ────────────────────────────────────────────────────────────────


def _cwd() -> str:
    """Return the cwd of the process that launched the MCP server.

    Claude Code sets CWD to the project root when it spawns the server,
    so os.getcwd() is the right source of truth.
    """
    return str(Path(os.getcwd()).resolve())


# ── memo tools ─────────────────────────────────────────────────────────────


@mcp.tool()
def memo_add(content: str, tag: str = "") -> str:
    """Add a lightweight memo for the current project.

    Args:
        content: The memo text.
        tag: Optional tag — 'next' for a next-step TODO, 'idea' for ideas, or empty.
    """
    cwd = _cwd()
    mid = add_memo(cwd, content, tag=tag.strip() or None)
    return f"Memo #{mid} added (tag={tag or 'none'})."


@mcp.tool()
def memo_list(only_open: bool = True, tag: str = "") -> str:
    """List memos for the current project.

    Args:
        only_open: If True (default), skip completed memos.
        tag: Filter by tag ('next', 'idea', or empty for all).
    """
    cwd = _cwd()
    memos = list_memos(cwd, only_open=only_open, tag=tag.strip() or None)
    if not memos:
        return "No memos found."
    lines = []
    for m in memos:
        status = "✓" if m["done"] else "○"
        tag_str = f" [{m['tag']}]" if m.get("tag") else ""
        lines.append(
            f"#{m['id']} {status}{tag_str}  {m['content']}  ({m['created_at'][:16]})"
        )
    return "\n".join(lines)


@mcp.tool()
def memo_done(memo_id: int) -> str:
    """Mark a memo as completed.

    Args:
        memo_id: The ID shown in memo_list.
    """
    ok = mark_memo_done(memo_id)
    return (
        f"Memo #{memo_id} marked done."
        if ok
        else f"Memo #{memo_id} not found or already done."
    )


@mcp.tool()
def memo_delete(memo_id: int) -> str:
    """Delete a memo permanently.

    Args:
        memo_id: The ID shown in memo_list.
    """
    ok = delete_memo(memo_id)
    return f"Memo #{memo_id} deleted." if ok else f"Memo #{memo_id} not found."


# ── pin tools ──────────────────────────────────────────────────────────────


@mcp.tool()
def pin_get() -> str:
    """Get the current north-star goal for this project."""
    cwd = _cwd()
    content = get_pin(cwd)
    return (
        f"North-star: {content}"
        if content
        else "No north-star pin set for this project."
    )


@mcp.tool()
def pin_set(content: str) -> str:
    """Set (or update) the north-star goal for this project.

    Args:
        content: The goal statement. Keep it to one clear sentence.
    """
    cwd = _cwd()
    set_pin(cwd, content)
    return f"North-star set: {content}"


@mcp.tool()
def pin_clear() -> str:
    """Clear the north-star pin for this project."""
    cwd = _cwd()
    ok = clear_pin(cwd)
    return "North-star cleared." if ok else "No pin was set."


# ── bookmark tools ─────────────────────────────────────────────────────────


@mcp.tool()
def bookmark_add(message_uuid: str, session_id: str, note: str = "") -> str:
    """Bookmark an assistant message for later reference.

    Args:
        message_uuid: The uuid field of the message (visible in session JSONL).
        session_id: The session ID the message belongs to.
        note: Optional annotation explaining why this message is important.
    """
    cwd = _cwd()
    bid = add_bookmark(cwd, session_id, message_uuid, note.strip() or None)
    return f"Bookmark #{bid} created." + (f" Note: {note}" if note else "")


@mcp.tool()
def bookmark_list() -> str:
    """List all bookmarks for the current project."""
    cwd = _cwd()
    bms = list_bookmarks(cwd)
    if not bms:
        return "No bookmarks."
    lines = []
    for b in bms:
        note_str = f"  “{b['note']}”" if b.get("note") else ""
        lines.append(
            f"#{b['id']}  session {b['session_id'][:8]}  {b['created_at'][:16]}{note_str}"
        )
    return "\n".join(lines)


@mcp.tool()
def bookmark_delete(bookmark_id: int) -> str:
    """Delete a bookmark.

    Args:
        bookmark_id: The ID shown in bookmark_list.
    """
    ok = delete_bookmark(bookmark_id)
    return (
        f"Bookmark #{bookmark_id} deleted."
        if ok
        else f"Bookmark #{bookmark_id} not found."
    )


# ── session / read tools ───────────────────────────────────────────────────


@mcp.tool()
def session_summary() -> str:
    """Get a summary of the current project: pin, open memos, token usage."""
    cwd = _cwd()
    summary = cwd_summary(cwd)
    path = latest_session(cwd)

    parts: list[str] = []

    if summary["pin"]:
        parts.append(f"North-star: {summary['pin']}")
    else:
        parts.append("North-star: (not set)")

    parts.append(
        f"Open memos: {summary['open_memo_count']}  (next-step: {summary['next_count']})"
    )

    if path:
        u = session_usage(path)
        cache_pct = (
            round(u.cache_read / (u.input_tokens + u.cache_read) * 100)
            if (u.input_tokens + u.cache_read) > 0
            else 0
        )
        parts.append(
            f"Token usage — input: {u.input_tokens:,}  output: {u.output_tokens:,}  "
            f"cache_read: {u.cache_read:,} ({cache_pct}%)  messages: {u.message_count}"
        )
        parts.append(f"Session ID: {path.stem}")
    else:
        parts.append("No Claude Code session found for this directory.")

    return "\n".join(parts)


@mcp.tool()
def get_last_message(n: int = 1) -> str:
    """Get the raw markdown of a recent assistant message.

    Args:
        n: 1 = most recent, 2 = second most recent, etc.
    """
    cwd = _cwd()
    path = latest_session(cwd)
    if not path:
        return "No session found."
    msgs = get_assistant_messages(path)
    if not msgs or n > len(msgs):
        return f"No message at position -{n}."
    msg = msgs[-n]
    return f"[{msg.timestamp[:16]}  {msg.model}]\n\n{msg.text}"


@mcp.tool()
def audit_list(kind: str = "changes") -> str:
    """List tool actions taken in the current session — what files I changed, etc.

    Use this to recall what you've already done (files written/edited, bash run)
    without asking the user to run a CLI command.

    Args:
        kind: 'changes' (edits+writes, default) | 'bash' | 'all' (everything incl reads).
    """
    cwd = _cwd()
    path = latest_session(cwd)
    if not path:
        return "No session found."
    entries = parse_audit(path)
    k = kind.strip().lower()
    if k == "bash":
        entries = [e for e in entries if e.kind == "bash"]
    elif k == "all":
        pass
    else:  # 'changes'
        entries = [e for e in entries if e.kind in ("edit", "write")]

    if not entries:
        return f"No matching actions (kind={kind})."

    summary = audit_summary(entries)
    lines: list[str] = []
    if summary["files_written"]:
        lines.append("Written: " + ", ".join(summary["files_written"]))
    if summary["files_edited"]:
        lines.append("Edited: " + ", ".join(summary["files_edited"]))
    if lines:
        lines.append("")
    for e in entries:
        lines.append(f"[{e.timestamp[:16]}] {e.kind}: {e.summary}")
    return "\n".join(lines)


@mcp.tool()
def perms_list() -> str:
    """Show the current Claude Code permission allow/deny lists (global + project).

    Use this to check what commands are pre-approved before asking the user, or
    to explain why a command needs confirmation.
    """
    scopes = list_all_scopes(_cwd())
    out: list[str] = []
    for scope_name in ("global", "project"):
        s = scopes[scope_name]
        out.append(
            f"[{scope_name}]  {s['path']}" + ("" if s["exists"] else "  (not present)")
        )
        if s["allow"]:
            out.append("  allow: " + ", ".join(s["allow"]))
        if s["deny"]:
            out.append("  deny:  " + ", ".join(s["deny"]))
        if not s["allow"] and not s["deny"]:
            out.append("  (none)")
    return "\n".join(out)


@mcp.tool()
def search_history(query: str, limit: int = 10) -> str:
    """Full-text search assistant messages across ALL sessions of this project.

    Use this to recall something said in an earlier session ("the plan we
    discussed yesterday") that isn't in the current context.

    Args:
        query: Case-insensitive keyword(s) to match.
        limit: Max hits to return (default 10).
    """
    cwd = _cwd()
    hits = search_messages(cwd, query, limit=limit)
    if not hits:
        return f"No matches for {query!r}."
    lines: list[str] = []
    for h in hits:
        lines.append(
            f"session {h.session_id[:8]} turn #{h.turn} [{h.timestamp[:16]}]\n  {h.snippet}"
        )
    return "\n".join(lines)


def run() -> None:
    """Entry point for `cc mcp` CLI command.

    show_banner=False is critical: the fastmcp banner writes to stdout, which
    corrupts the JSON-RPC stream Claude Code reads.
    """
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    run()
