"""Parse Claude Code session JSONL files.

Each line is a JSON object with shape varying by `type`:
- `assistant`: `message.content` is a list of blocks (`text` | `thinking` | `tool_use`)
- `user`: `message.content` is a string (real prompt) OR a list of `tool_result` blocks
- Many bookkeeping types we ignore: permission-mode, file-history-snapshot, attachment,
  ai-title, system, last-prompt
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .paths import project_session_dir


@dataclass
class AssistantMsg:
    uuid: str
    parent_uuid: str | None
    timestamp: str
    session_id: str
    text: str  # joined text blocks (excludes thinking/tool_use)
    model: str
    has_tool_use: bool
    raw: dict


@dataclass
class UserMsg:
    uuid: str
    timestamp: str
    session_id: str
    text: str  # only set for real user prompts (string content), not tool_results


@dataclass
class CodeBlock:
    lang: str
    code: str
    index: int  # 1-based position within source message


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_creation: int = 0
    message_count: int = 0


@dataclass
class SessionInfo:
    path: Path
    session_id: str
    cwd: str
    git_branch: str | None
    mtime: float


def latest_session(cwd: str | Path) -> Path | None:
    """Return the most recently modified JSONL for the given cwd, or None."""
    d = project_session_dir(cwd)
    if not d.exists():
        return None
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def list_sessions(cwd: str | Path) -> list[SessionInfo]:
    d = project_session_dir(cwd)
    if not d.exists():
        return []
    out: list[SessionInfo] = []
    for p in d.glob("*.jsonl"):
        meta = _peek_session_meta(p)
        out.append(
            SessionInfo(
                path=p,
                session_id=meta.get("sessionId", p.stem),
                cwd=meta.get("cwd", str(cwd)),
                git_branch=meta.get("gitBranch"),
                mtime=p.stat().st_mtime,
            )
        )
    out.sort(key=lambda s: s.mtime, reverse=True)
    return out


def _peek_session_meta(path: Path) -> dict:
    """Read the first few lines to extract cwd, sessionId, gitBranch."""
    out: dict = {}
    try:
        with path.open() as f:
            for i, line in enumerate(f):
                if i > 20:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                for k in ("sessionId", "cwd", "gitBranch"):
                    if k not in out and d.get(k):
                        out[k] = d[k]
                if all(k in out for k in ("sessionId", "cwd", "gitBranch")):
                    break
    except OSError:
        pass
    return out


def iter_assistant_messages(path: Path) -> Iterator[AssistantMsg]:
    """Yield assistant messages that contain at least one text block.

    Pure thinking or tool_use only messages are skipped. Sidechain messages
    (`isSidechain: true`) are skipped — they're from sub-agents, not the main loop.
    """
    with path.open() as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "assistant":
                continue
            if d.get("isSidechain"):
                continue
            msg = d.get("message") or {}
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            text_parts: list[str] = []
            has_tool = False
            for block in content:
                btype = block.get("type")
                if btype == "text":
                    t = block.get("text") or ""
                    if t:
                        text_parts.append(t)
                elif btype == "tool_use":
                    has_tool = True
            if not text_parts:
                continue
            yield AssistantMsg(
                uuid=d.get("uuid", ""),
                parent_uuid=d.get("parentUuid"),
                timestamp=d.get("timestamp", ""),
                session_id=d.get("sessionId", ""),
                text="\n\n".join(text_parts),
                model=(msg.get("model") or ""),
                has_tool_use=has_tool,
                raw=d,
            )


def iter_user_messages(path: Path) -> Iterator[UserMsg]:
    """Yield real user prompts (string content), skipping tool_result messages."""
    with path.open() as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "user":
                continue
            if d.get("isSidechain"):
                continue
            msg = d.get("message") or {}
            content = msg.get("content")
            if not isinstance(content, str):
                continue
            yield UserMsg(
                uuid=d.get("uuid", ""),
                timestamp=d.get("timestamp", ""),
                session_id=d.get("sessionId", ""),
                text=content,
            )


def get_assistant_messages(path: Path) -> list[AssistantMsg]:
    return list(iter_assistant_messages(path))


def nth_from_last_assistant(path: Path, n: int = 1) -> AssistantMsg | None:
    """n=1 returns the most recent; n=2 the one before that, etc."""
    msgs = get_assistant_messages(path)
    if n < 1 or n > len(msgs):
        return None
    return msgs[-n]


# ── cross-session helpers ────────────────────────────────────────────────────


def find_session(cwd: str | Path, prefix: str) -> Path | None:
    """Locate a session JSONL for `cwd` by session-id prefix (case-insensitive).

    Matches against both the session_id recorded inside the file and the file
    stem. Returns the most recent match if several share the prefix, or None.
    """
    if not prefix:
        return None
    pl = prefix.lower()
    matches: list[SessionInfo] = []
    for s in list_sessions(cwd):  # already mtime-desc
        if s.session_id.lower().startswith(pl) or s.path.stem.lower().startswith(pl):
            matches.append(s)
    return matches[0].path if matches else None


@dataclass
class SearchHit:
    session_id: str
    path: Path
    mtime: float
    uuid: str
    timestamp: str
    turn: int  # 1-based index of this assistant message within its session
    text: str
    snippet: str  # short excerpt around the first match


def _make_snippet(text: str, query: str, width: int = 100) -> str:
    """Single-line excerpt centered on the first case-insensitive match."""
    flat = " ".join(text.split())
    lo = flat.lower().find(query.lower())
    if lo < 0:
        return flat[:width]
    start = max(0, lo - width // 3)
    end = min(len(flat), start + width)
    out = flat[start:end]
    if start > 0:
        out = "…" + out
    if end < len(flat):
        out = out + "…"
    return out


def search_messages(
    cwd: str | Path,
    query: str,
    *,
    limit: int = 50,
) -> list[SearchHit]:
    """Full-text search assistant messages across *all* sessions of a project.

    Case-insensitive substring match on the joined message text. Results are
    ordered newest-session-first, then by turn order within each session.
    Empty query returns []. Caps total hits at `limit`.
    """
    if not query:
        return []
    ql = query.lower()
    hits: list[SearchHit] = []
    for s in list_sessions(cwd):  # mtime desc
        try:
            msgs = get_assistant_messages(s.path)
        except OSError:
            continue
        for turn, m in enumerate(msgs, start=1):
            if ql in m.text.lower():
                hits.append(
                    SearchHit(
                        session_id=s.session_id,
                        path=s.path,
                        mtime=s.mtime,
                        uuid=m.uuid,
                        timestamp=m.timestamp,
                        turn=turn,
                        text=m.text,
                        snippet=_make_snippet(m.text, query),
                    )
                )
                if len(hits) >= limit:
                    return hits
    return hits


_FENCE_RE = re.compile(
    r"^(?P<fence>```+|~~~+)(?P<lang>[^\n`~]*)\n(?P<code>.*?)(?<=\n)(?P=fence)\s*$",
    re.MULTILINE | re.DOTALL,
)


def extract_code_blocks(md: str) -> list[CodeBlock]:
    blocks: list[CodeBlock] = []
    for i, m in enumerate(_FENCE_RE.finditer(md), start=1):
        blocks.append(
            CodeBlock(
                lang=(m.group("lang") or "").strip(),
                code=m.group("code").rstrip("\n"),
                index=i,
            )
        )
    return blocks


def session_usage(path: Path) -> Usage:
    """Sum token usage across all assistant messages in a session."""
    u = Usage()
    with path.open() as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "assistant":
                continue
            usage = ((d.get("message") or {}).get("usage")) or {}
            u.input_tokens += int(usage.get("input_tokens") or 0)
            u.output_tokens += int(usage.get("output_tokens") or 0)
            u.cache_read += int(usage.get("cache_read_input_tokens") or 0)
            u.cache_creation += int(usage.get("cache_creation_input_tokens") or 0)
            u.message_count += 1
    return u
