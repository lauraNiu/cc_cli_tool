"""Read and manage Claude Code permission allow/deny lists.

Supports both ~/.claude/settings.json (global) and <cwd>/.claude/settings.json (project).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from .paths import claude_settings_file


PermLevel = Literal["allow", "deny"]
SettingsScope = Literal["global", "project"]


def _settings_path(scope: SettingsScope, cwd: str | None = None) -> Path:
    if scope == "global":
        return claude_settings_file()
    if cwd is None:
        from .paths import current_cwd
        cwd = current_cwd()
    return Path(cwd) / ".claude" / "settings.json"


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def list_perms(scope: SettingsScope = "global", cwd: str | None = None) -> dict:
    """Return {'allow': [...], 'deny': [...]} for the given scope."""
    path = _settings_path(scope, cwd)
    data = _load(path)
    return {
        "allow": list(data.get("permissions", {}).get("allow", [])),
        "deny": list(data.get("permissions", {}).get("deny", [])),
        "path": str(path),
        "exists": path.exists(),
    }


def add_perm(pattern: str, level: PermLevel, scope: SettingsScope = "global", cwd: str | None = None) -> bool:
    """Add a pattern to allow or deny list. Returns True if actually added (not duplicate)."""
    path = _settings_path(scope, cwd)
    data = _load(path)
    perms = data.setdefault("permissions", {})
    lst: list = perms.setdefault(level, [])
    if pattern in lst:
        return False
    lst.append(pattern)
    _save(path, data)
    return True


def remove_perm(pattern: str, level: PermLevel, scope: SettingsScope = "global", cwd: str | None = None) -> bool:
    """Remove a pattern. Returns True if found and removed."""
    path = _settings_path(scope, cwd)
    data = _load(path)
    lst: list = data.get("permissions", {}).get(level, [])
    if pattern not in lst:
        return False
    lst.remove(pattern)
    _save(path, data)
    return True


def list_all_scopes(cwd: str | None = None) -> dict:
    """Return merged view of global + project permissions."""
    g = list_perms("global")
    p = list_perms("project", cwd)
    return {
        "global": g,
        "project": p,
    }
