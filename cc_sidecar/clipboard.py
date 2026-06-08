from __future__ import annotations

import tempfile
from pathlib import Path


def copy_text(text: str) -> tuple[bool, str]:
    """Copy text to system clipboard.

    Returns (success, info_message).
    Falls back to writing /tmp/cc-copy.md when clipboard is unavailable (SSH, headless).
    """
    try:
        import pyperclip
        pyperclip.copy(text)
        return True, f"copied {_fmt_size(len(text.encode()))}"
    except Exception:
        pass

    fallback = Path(tempfile.gettempdir()) / "cc-copy.md"
    try:
        fallback.write_text(text, encoding="utf-8")
        return False, f"clipboard unavailable — written to {fallback}"
    except OSError as e:
        return False, f"failed: {e}"


def _fmt_size(nbytes: int) -> str:
    if nbytes < 1024:
        return f"{nbytes}B"
    if nbytes < 1024 * 1024:
        return f"{nbytes / 1024:.1f}KB"
    return f"{nbytes / (1024 * 1024):.1f}MB"
