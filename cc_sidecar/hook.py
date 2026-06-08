"""Install / uninstall the cc-sidecar UserPromptSubmit hook in ~/.claude/settings.json.

Uses a unique marker so we never touch other hooks the user may have configured.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

from .paths import claude_settings_file

HOOK_MARKER = "cc-sidecar-pin"
HOOK_COMMAND = "cc pin --emit"

_HOOK_ENTRY = {
    "id": HOOK_MARKER,
    "matcher": "",
    "hooks": [{"type": "command", "command": HOOK_COMMAND}],
}


def _load_settings() -> dict:
    p = claude_settings_file()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _save_settings(settings: dict) -> None:
    p = claude_settings_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def _backup_settings(settings: dict) -> Path:
    from .paths import sidecar_home
    bak = sidecar_home() / "settings.bak"
    bak.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    return bak


def hook_status() -> str:
    """Return 'installed', 'missing', or 'no-settings'."""
    p = claude_settings_file()
    if not p.exists():
        return "no-settings"
    settings = _load_settings()
    entries = settings.get("hooks", {}).get("UserPromptSubmit", [])
    for e in entries:
        if isinstance(e, dict) and e.get("id") == HOOK_MARKER:
            return "installed"
    return "missing"


def install_pin_hook(confirm_fn=None) -> tuple[bool, str]:
    """Add hook entry. Returns (changed, message).

    confirm_fn: callable(prompt) -> bool, defaults to typer.confirm-style input.
    Caller must pass one in CLI context to keep this module import-free from typer.
    """
    settings = _load_settings()
    hooks = settings.setdefault("hooks", {})
    entries: list = hooks.setdefault("UserPromptSubmit", [])

    for e in entries:
        if isinstance(e, dict) and e.get("id") == HOOK_MARKER:
            return False, "hook already installed"

    before = json.dumps(settings, indent=2, ensure_ascii=False)
    entries.append(_HOOK_ENTRY)
    after = json.dumps(settings, indent=2, ensure_ascii=False)

    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile="settings.json (before)",
            tofile="settings.json (after)",
            n=3,
        )
    )

    if confirm_fn is not None and not confirm_fn(diff):
        return False, "cancelled"

    bak = _backup_settings(json.loads(before))
    _save_settings(settings)
    return True, f"hook installed (backup → {bak})"


def uninstall_pin_hook() -> tuple[bool, str]:
    settings = _load_settings()
    entries: list = settings.get("hooks", {}).get("UserPromptSubmit", [])
    new_entries = [e for e in entries if not (isinstance(e, dict) and e.get("id") == HOOK_MARKER)]
    if len(new_entries) == len(entries):
        return False, "hook not found"
    settings["hooks"]["UserPromptSubmit"] = new_entries
    _save_settings(settings)
    return True, "hook removed"


def emit_pin(cwd: str) -> None:
    """Print the north-star system-reminder to stdout (for hook consumption).

    Outputs nothing if no pin is set for this cwd.
    """
    from .store import get_pin
    content = get_pin(cwd)
    if content:
        print(
            f"<system-reminder>\n"
            f"[cc-sidecar 北极星] 当前项目目标：{content}\n"
            f"完成前请勿偏离；如已达成请明确告知用户。\n"
            f"</system-reminder>"
        )
