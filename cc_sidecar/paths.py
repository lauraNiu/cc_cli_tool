from __future__ import annotations

import os
from pathlib import Path


def encode_cwd(cwd: str | Path) -> str:
    """`/Users/foo/my_bar.x` -> `-Users-foo-my-bar.x`.

    Claude Code encodes project directories under ~/.claude/projects/ by replacing
    both `/` and `_` with `-`. Dots are preserved.
    """
    s = str(Path(cwd).resolve())
    return s.replace("/", "-").replace("_", "-")


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_HOME", str(Path.home() / ".claude")))


def claude_projects_dir() -> Path:
    return claude_home() / "projects"


def claude_settings_file() -> Path:
    return claude_home() / "settings.json"


def project_session_dir(cwd: str | Path) -> Path:
    return claude_projects_dir() / encode_cwd(cwd)


def sidecar_home() -> Path:
    p = Path(os.environ.get("CC_SIDECAR_HOME", str(Path.home() / ".cc-sidecar")))
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return sidecar_home() / "data.db"


def current_cwd() -> str:
    return str(Path.cwd().resolve())
