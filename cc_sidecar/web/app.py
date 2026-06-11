"""FastAPI web dashboard for cc-sidecar."""

from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..jsonl import (
    extract_code_blocks,
    get_assistant_messages,
    latest_session,
    list_sessions,
    search_messages,
    session_usage,
)
from ..paths import claude_projects_dir, current_cwd, sidecar_home
from ..store import (
    add_memo,
    clear_pin,
    cwd_summary,
    delete_memo,
    get_pin,
    list_memos,
    list_pins,
    mark_memo_done,
    set_pin,
)

_HERE = Path(__file__).parent
_templates = Jinja2Templates(directory=str(_HERE / "templates"))


def _fmt_ts(ts: str) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(ts.rstrip("Z")).replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        delta = now - dt
        if delta.days == 0:
            return dt.astimezone().strftime("%H:%M")
        if delta.days == 1:
            return "昨天 " + dt.astimezone().strftime("%H:%M")
        return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return ts[:16]


def _decode_cwd(encoded: str) -> str:
    """URL-decode the cwd path segment.

    URLs use the real filesystem cwd percent-encoded (e.g. %2FUsers%2F...).
    After unquoting we get back the real cwd like /Users/foo/bar.
    """
    return urllib.parse.unquote(encoded)


def _render_md(text: str) -> str:
    """Render markdown to HTML. Code blocks are syntax-highlighted via pygments."""
    try:
        import re as _re
        from markdown_it import MarkdownIt

        html_out = MarkdownIt().render(text)

        # post-process: highlight <code class="language-X"> blocks
        def _replace(m: "re.Match") -> str:
            lang = m.group(1) or ""
            code = m.group(2)
            return _pygments_block(code, lang)

        return _re.sub(
            r'<pre><code class="language-([^"]*)">([\s\S]*?)</code></pre>',
            _replace,
            html_out,
        )
    except ImportError:
        import html

        return f"<pre>{html.escape(text)}</pre>"


def _pygments_block(code: str, lang: str) -> str:
    import html as _html

    # unescape HTML entities that markdown-it encoded
    code = _html.unescape(code)
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_by_name, guess_lexer, TextLexer

        try:
            lexer = get_lexer_by_name(lang) if lang else guess_lexer(code)
        except Exception:
            lexer = TextLexer()
        return highlight(code.rstrip("\n"), lexer, HtmlFormatter(nowrap=False))
    except ImportError:
        return f"<pre><code>{_html.escape(code)}</code></pre>"


def _list_projects() -> list[dict]:
    """Return all known projects sorted by most recent activity."""
    projects_dir = claude_projects_dir()
    projects: list[dict] = []
    seen_cwds: set[str] = set()

    # from Claude Code sessions
    if projects_dir.exists():
        for proj_dir in sorted(
            projects_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if not proj_dir.is_dir():
                continue
            jsonl_files = sorted(
                proj_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
            )
            if not jsonl_files:
                continue
            latest = jsonl_files[0]
            # peek cwd from file
            import json

            cwd_val = ""
            git_branch = ""
            try:
                with latest.open() as f:
                    for i, line in enumerate(f):
                        if i > 20:
                            break
                        try:
                            d = json.loads(line)
                            if not cwd_val and d.get("cwd"):
                                cwd_val = d["cwd"]
                            if not git_branch and d.get("gitBranch"):
                                git_branch = d["gitBranch"]
                        except Exception:
                            pass
                        if cwd_val and git_branch:
                            break
            except OSError:
                continue

            if not cwd_val or cwd_val in seen_cwds:
                continue
            seen_cwds.add(cwd_val)

            summary = cwd_summary(cwd_val)
            import time

            mtime = latest.stat().st_mtime
            # URL param is the real cwd, percent-encoded (/ becomes %2F)
            projects.append(
                {
                    "cwd": cwd_val,
                    "encoded": urllib.parse.quote(cwd_val, safe=""),
                    "dir_name": proj_dir.name,
                    "git_branch": git_branch,
                    "last_active": _fmt_ts(
                        datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
                    ),
                    "pin": summary["pin"],
                    "open_memo_count": summary["open_memo_count"],
                    "next_count": summary["next_count"],
                }
            )

    return projects


def create_app() -> FastAPI:
    web = FastAPI(title="cc-sidecar", docs_url=None, redoc_url=None)

    web.mount("/static", StaticFiles(directory=str(_HERE / "static")), name="static")

    @web.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        projects = _list_projects()
        return _templates.TemplateResponse(
            request, "index.html", {"projects": projects}
        )

    @web.get("/p/{encoded_cwd:path}", response_class=HTMLResponse)
    async def project_detail(request: Request, encoded_cwd: str):
        cwd = _decode_cwd(encoded_cwd)
        pin = get_pin(cwd)
        memos = list_memos(cwd)
        next_memos = [m for m in memos if m.get("tag") == "next" and not m["done"]]
        open_memos = [m for m in memos if not m["done"] and m.get("tag") != "next"]
        done_memos = [m for m in memos if m["done"]]

        # session messages
        path = latest_session(cwd)
        messages = []
        usage = None
        session_id = None
        if path:
            raw_msgs = get_assistant_messages(path)
            for msg in reversed(raw_msgs[-15:]):  # last 15, newest first
                blocks = extract_code_blocks(msg.text)
                messages.append(
                    {
                        "uuid": msg.uuid,
                        "session_id": msg.session_id,
                        "timestamp": _fmt_ts(msg.timestamp),
                        "model": msg.model,
                        "html": _render_md(msg.text),
                        "code_block_count": len(blocks),
                        "has_tool_use": msg.has_tool_use,
                    }
                )
            usage = session_usage(path)
            session_id = path.stem

        return _templates.TemplateResponse(
            request,
            "project.html",
            {
                "cwd": cwd,
                "encoded_cwd": urllib.parse.quote(cwd, safe=""),
                "pin": pin,
                "next_memos": next_memos,
                "open_memos": open_memos,
                "done_memos": done_memos,
                "messages": messages,
                "usage": usage,
                "session_id": session_id,
            },
        )

    @web.post("/p/{encoded_cwd:path}/pin")
    async def update_pin(
        encoded_cwd: str, content: str = Form(...), action: str = Form("set")
    ):
        cwd = _decode_cwd(encoded_cwd)
        if action == "clear" or not content.strip():
            clear_pin(cwd)
        else:
            set_pin(cwd, content.strip())
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    @web.post("/p/{encoded_cwd:path}/memo")
    async def create_memo(
        encoded_cwd: str, content: str = Form(...), tag: str = Form("")
    ):
        cwd = _decode_cwd(encoded_cwd)
        if content.strip():
            add_memo(cwd, content.strip(), tag=tag.strip() or None)
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    @web.post("/p/{encoded_cwd:path}/memo/{memo_id}/done")
    async def done_memo(encoded_cwd: str, memo_id: int):
        mark_memo_done(memo_id)
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    @web.post("/p/{encoded_cwd:path}/memo/{memo_id}/delete")
    async def del_memo(encoded_cwd: str, memo_id: int):
        delete_memo(memo_id)
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    @web.get("/api/raw")
    async def raw_message(session_id: str, uuid: str, cwd: str):
        path = latest_session(cwd)
        if not path or path.stem != session_id:
            from ..paths import project_session_dir

            candidate = project_session_dir(cwd) / f"{session_id}.jsonl"
            if not candidate.exists():
                return JSONResponse({"error": "session not found"}, status_code=404)
            path = candidate

        msgs = get_assistant_messages(path)
        for m in msgs:
            if m.uuid == uuid:
                return JSONResponse({"text": m.text})
        return JSONResponse({"error": "message not found"}, status_code=404)

    @web.get("/api/usage")
    async def usage_poll(cwd: str):
        """Polling endpoint for real-time token usage (#9).

        Returns current session usage + file mtime so the browser knows when
        the session JSONL changed (i.e. Claude just replied).
        """
        path = latest_session(cwd)
        if not path:
            return JSONResponse({"error": "no session"}, status_code=404)
        u = session_usage(path)
        mtime = path.stat().st_mtime
        total_in = u.input_tokens + u.cache_read + u.cache_creation
        cache_pct = round(u.cache_read / total_in * 100) if total_in > 0 else 0
        return JSONResponse(
            {
                "session_id": path.stem,
                "mtime": mtime,
                "input": u.input_tokens,
                "output": u.output_tokens,
                "cache_read": u.cache_read,
                "cache_creation": u.cache_creation,
                "cache_pct": cache_pct,
                "messages": u.message_count,
            }
        )

    @web.get("/api/sessions")
    async def sessions_list(cwd: str):
        """List all sessions for a project (#10 multi-session panel)."""
        sessions = list_sessions(cwd)
        result = []
        for s in sessions:
            u = session_usage(s.path)
            msgs = get_assistant_messages(s.path)
            last_text = msgs[-1].text[:100].replace("\n", " ") if msgs else ""
            result.append(
                {
                    "session_id": s.session_id,
                    "mtime": s.mtime,
                    "git_branch": s.git_branch,
                    "message_count": u.message_count,
                    "output_tokens": u.output_tokens,
                    "last_preview": last_text,
                }
            )
        return JSONResponse(result)

    @web.get("/api/search")
    async def search_api(cwd: str, q: str, limit: int = 50):
        """Full-text search assistant messages across ALL sessions of a project."""
        hits = search_messages(cwd, q, limit=limit)
        return JSONResponse(
            [
                {
                    "session_id": h.session_id,
                    "uuid": h.uuid,
                    "timestamp": h.timestamp,
                    "turn": h.turn,
                    "snippet": h.snippet,
                }
                for h in hits
            ]
        )

    @web.post("/p/{encoded_cwd:path}/bookmark/{msg_uuid}")
    async def add_bm(
        encoded_cwd: str,
        msg_uuid: str,
        session_id: str = Form(...),
        note: str = Form(""),
    ):
        from ..store import add_bookmark

        cwd = _decode_cwd(encoded_cwd)
        add_bookmark(cwd, session_id, msg_uuid, note.strip() or None)
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    @web.post("/p/{encoded_cwd:path}/bookmark/{bm_id}/delete")
    async def del_bm(encoded_cwd: str, bm_id: int):
        from ..store import delete_bookmark

        delete_bookmark(bm_id)
        return RedirectResponse(f"/p/{encoded_cwd}", status_code=303)

    return web
