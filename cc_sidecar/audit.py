"""Parse tool_use records from a session JSONL to produce an audit trail.

Extracts: file edits, file writes, bash commands, and MCP tool calls.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AuditEntry:
    kind: str          # 'edit' | 'write' | 'bash' | 'read' | 'tool'
    name: str          # tool name
    summary: str       # one-line human summary
    timestamp: str
    detail: dict = field(default_factory=dict)


def parse_audit(path: Path) -> list[AuditEntry]:
    """Return ordered list of tool-use actions from a session JSONL."""
    entries: list[AuditEntry] = []

    with path.open() as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "assistant":
                continue
            ts = d.get("timestamp", "")
            content = (d.get("message") or {}).get("content") or []
            if not isinstance(content, list):
                continue
            for block in content:
                if block.get("type") != "tool_use":
                    continue
                entry = _parse_block(block, ts)
                if entry:
                    entries.append(entry)

    return entries


def _parse_block(block: dict, ts: str) -> AuditEntry | None:
    name = block.get("name") or ""
    inp = block.get("input") or {}

    if name == "Edit":
        fpath = inp.get("file_path", "?")
        old = inp.get("old_string", "")
        new = inp.get("new_string", "")
        summary = f"edit  {fpath}  ({len(old.splitlines())}→{len(new.splitlines())} lines)"
        return AuditEntry("edit", name, summary, ts, {"file": fpath, "old_lines": len(old.splitlines()), "new_lines": len(new.splitlines())})

    if name == "Write":
        fpath = inp.get("file_path", "?")
        content = inp.get("content", "")
        summary = f"write {fpath}  ({len(content.splitlines())} lines)"
        return AuditEntry("write", name, summary, ts, {"file": fpath, "lines": len(content.splitlines())})

    if name == "Read":
        fpath = inp.get("file_path", "?")
        return AuditEntry("read", name, f"read  {fpath}", ts, {"file": fpath})

    if name == "Bash":
        cmd = inp.get("command", "")
        desc = inp.get("description", "")
        short = desc or cmd[:80]
        return AuditEntry("bash", name, f"bash  {short}", ts, {"command": cmd, "description": desc})

    if name == "Agent":
        sub = inp.get("subagent_type", "?")
        prompt = (inp.get("prompt") or "")[:60]
        return AuditEntry("tool", name, f"agent [{sub}]  {prompt}", ts, inp)

    # generic MCP / other tool
    summary = f"tool  {name}  {str(inp)[:60]}"
    return AuditEntry("tool", name, summary, ts, inp)


def audit_summary(entries: list[AuditEntry]) -> dict:
    """Return counts and list of affected files."""
    files_written: set[str] = set()
    files_edited: set[str] = set()
    bash_count = 0
    tool_count = 0

    for e in entries:
        if e.kind == "write":
            files_written.add(e.detail.get("file", "?"))
        elif e.kind == "edit":
            files_edited.add(e.detail.get("file", "?"))
        elif e.kind == "bash":
            bash_count += 1
        elif e.kind == "tool":
            tool_count += 1

    return {
        "total": len(entries),
        "files_written": sorted(files_written),
        "files_edited": sorted(files_edited),
        "bash_count": bash_count,
        "tool_count": tool_count,
    }
