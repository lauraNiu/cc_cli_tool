"""cc — Claude Code sidecar CLI.

Sub-commands:
  copy      Copy a recent assistant message (raw markdown) to clipboard
  show      Print a recent assistant message without copying
  memo      Lightweight memo management (add / ls / done / rm)
  bookmark  Bookmark an assistant message for later reference
  pin       North-star goal management + hook installer
  resume    Show last session state for the current project
  sessions  List all sessions for the current project
  search    Full-text search assistant messages across all sessions
  audit     Show tool-use audit trail for a session
  perms     View and manage Claude Code permission allow/deny lists
  side      Ask a side question in an isolated session (won't pollute main context)
  browse    Full-screen terminal browser for sessions & messages (TUI)
  serve     Launch local web dashboard
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from . import __version__
from .audit import audit_summary, parse_audit
from .clipboard import copy_text
from .hook import emit_pin, hook_status, install_pin_hook, uninstall_pin_hook
from .jsonl import (
    extract_code_blocks,
    find_session,
    get_assistant_messages,
    latest_session,
    list_sessions,
    nth_from_last_assistant,
    search_messages,
    session_usage,
)
from .paths import current_cwd
from .perms import add_perm, list_all_scopes, remove_perm
from .store import (
    add_bookmark,
    add_memo,
    clear_pin,
    delete_bookmark,
    delete_memo,
    get_pin,
    list_bookmarks,
    list_memos,
    mark_memo_done,
    set_pin,
)

console = Console()
err = Console(stderr=True)

app = typer.Typer(
    name="cc",
    help="Claude Code sidecar — raw md copy, memo, north-star pin, session resume.",
    add_completion=False,
    no_args_is_help=True,
)
memo_app = typer.Typer(help="便签管理", no_args_is_help=True)
bookmark_app = typer.Typer(help="消息书签", no_args_is_help=True)
perms_app = typer.Typer(help="permission 权限管理", no_args_is_help=True)
app.add_typer(memo_app, name="memo")
app.add_typer(bookmark_app, name="bookmark")
app.add_typer(perms_app, name="perms")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"cc-sidecar {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True
    ),
) -> None:
    pass


# ── helpers ────────────────────────────────────────────────────────────────


def _require_session(cwd: str):
    path = latest_session(cwd)
    if path is None:
        err.print(f"[red]No Claude Code session found for[/] {cwd}")
        raise typer.Exit(1)
    return path


def _fmt_ts(ts: str) -> str:
    """ISO8601 → '14:23' or '昨天 14:23' etc."""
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


def _fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


_SINCE_RE = re.compile(r"^\s*(\d+)\s*([smhdw])\s*$", re.IGNORECASE)
_SINCE_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def _parse_since(spec: str) -> datetime | None:
    """Parse a relative time spec ('2h','30m','1d','1w') into a UTC cutoff, or None."""
    m = _SINCE_RE.match(spec or "")
    if not m:
        return None
    qty = int(m.group(1))
    unit = _SINCE_UNIT[m.group(2).lower()]
    return datetime.now(timezone.utc) - timedelta(**{unit: qty})


def _ts_after(ts: str, cutoff: datetime) -> bool:
    """True if ISO8601 timestamp `ts` is at or after `cutoff` (UTC)."""
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(ts.rstrip("Z")).replace(tzinfo=timezone.utc)
    except Exception:
        return False
    return dt >= cutoff


def _resolve_session_path(cwd: str, session: Optional[str]):
    """Return a session path: latest by default, or matched by id prefix.

    Exits with an error if `session` is given but matches nothing.
    """
    if session:
        path = find_session(cwd, session)
        if path is None:
            err.print(f"[red]No session matching prefix[/] {session!r}")
            raise typer.Exit(1)
        return path
    return _require_session(cwd)


# ── copy / show ────────────────────────────────────────────────────────────


def _resolve_code_blocks(spec: str, blocks: list) -> tuple[list, str]:
    """Parse code block spec: '1', '1,3', 'all'. Returns (selected_blocks, error_msg)."""
    if not blocks:
        return [], "no code blocks in this message"
    if spec.lower() == "all":
        return blocks, ""
    indices: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part.isdigit():
            return [], f"invalid block index: {part!r} (use integers or 'all')"
        idx = int(part)
        if idx < 1 or idx > len(blocks):
            return [], f"block {idx} not found (total: {len(blocks)})"
        indices.append(idx)
    return [blocks[i - 1] for i in indices], ""


@app.command()
def copy(
    n: int = typer.Option(1, "-n", help="第 n 条（从最近往前数，1-indexed）"),
    code: Optional[str] = typer.Option(
        None, "--code", "-c", help="复制代码块：1 / 1,3 / all"
    ),
    list_code: bool = typer.Option(
        False, "--list-code", "-C", help="列出所有代码块（不复制）"
    ),
    show: bool = typer.Option(False, "--show", "-s", help="同时打印到 stdout"),
    session: Optional[str] = typer.Option(
        None, "--session", "-S", help="指定 session（id 前缀），默认最新"
    ),
) -> None:
    """复制最近一条 assistant 回答的原始 markdown 到剪贴板。

    支持多选代码块：-c 1,3 复制第1和第3块，-c all 复制全部代码块。
    跨 session：-S <id前缀> 从指定历史会话取（用 cc sessions 查 id）。
    """
    cwd = current_cwd()
    path = _resolve_session_path(cwd, session)
    msg = nth_from_last_assistant(path, n)
    if msg is None:
        err.print(f"[red]No assistant message at position -{n}[/]")
        raise typer.Exit(1)

    blocks = extract_code_blocks(msg.text)

    if list_code:
        if not blocks:
            err.print("[yellow]No code blocks in this message.[/]")
            raise typer.Exit(1)
        for b in blocks:
            lang = b.lang or "plain"
            preview = b.code[:80].replace("\n", " ")
            console.print(f"  [{b.index}] [cyan]{lang}[/]  {preview}")
        return

    if code is not None:
        selected, errmsg = _resolve_code_blocks(code, blocks)
        if errmsg:
            err.print(f"[red]{errmsg}[/]")
            raise typer.Exit(1)
        text = "\n\n".join(b.code for b in selected)
        label = f"{len(selected)} block(s)"
    else:
        text = msg.text
        label = None

    if show:
        console.print(text)

    ok, info = copy_text(text)
    model_short = msg.model.split("-")[-1] if msg.model else "?"
    ts = _fmt_ts(msg.timestamp)
    icon = "✓" if ok else "!"
    extra = f"  [dim]{label}[/]" if label else ""
    console.print(f"[green]{icon}[/] {info}{extra}  [dim]{model_short} · {ts}[/]")


@app.command()
def show(
    n: int = typer.Option(1, "-n", help="第 n 条（从最近往前数，1-indexed）"),
    code: Optional[str] = typer.Option(
        None, "--code", "-c", help="只打印指定代码块：1 / 1,3 / all"
    ),
    list_code: bool = typer.Option(False, "--list-code", "-C", help="列出所有代码块"),
    session: Optional[str] = typer.Option(
        None, "--session", "-S", help="指定 session（id 前缀），默认最新"
    ),
) -> None:
    """打印最近一条 assistant 回答的原始 markdown（不复制）。"""
    cwd = current_cwd()
    path = _resolve_session_path(cwd, session)
    msg = nth_from_last_assistant(path, n)
    if msg is None:
        err.print(f"[red]No assistant message at position -{n}[/]")
        raise typer.Exit(1)

    blocks = extract_code_blocks(msg.text)

    if list_code:
        for b in blocks:
            console.print(f"[{b.index}] [cyan]{b.lang or 'plain'}[/]")
            console.print(b.code[:200])
            console.print()
        return

    if code is not None:
        selected, errmsg = _resolve_code_blocks(code, blocks)
        if errmsg:
            err.print(f"[red]{errmsg}[/]")
            raise typer.Exit(1)
        console.print("\n\n".join(b.code for b in selected))
        return

    console.print(msg.text)


# ── memo ───────────────────────────────────────────────────────────────────


@memo_app.command("add")
def memo_add(
    text: str = typer.Argument(..., help="备忘内容"),
    next_: bool = typer.Option(False, "--next", help="标记为下一步待办"),
    idea: bool = typer.Option(False, "--idea", help="标记为想法"),
) -> None:
    """添加一条备忘。"""
    cwd = current_cwd()
    tag = "next" if next_ else ("idea" if idea else None)
    mid = add_memo(cwd, text, tag=tag)
    tag_str = f" [cyan][{tag}][/]" if tag else ""
    console.print(f"[green]✓[/] memo #{mid} added{tag_str}")


@memo_app.command("ls")
def memo_ls(
    only_next: bool = typer.Option(False, "--next", help="只显示 next 待办"),
    all_: bool = typer.Option(False, "--all", "-a", help="包含已完成"),
) -> None:
    """列出当前项目的备忘。"""
    cwd = current_cwd()
    tag_filter = "next" if only_next else None
    memos = list_memos(cwd, only_open=not all_, tag=tag_filter)
    if not memos:
        console.print("[dim]没有备忘。[/]")
        return

    t = Table(box=None, pad_edge=False, show_header=True)
    t.add_column("ID", style="dim", width=4)
    t.add_column("标签", width=5)
    t.add_column("内容")
    t.add_column("时间", style="dim", width=10)
    t.add_column("", width=4)

    for m in memos:
        tag_txt = f"[cyan]{m['tag']}[/]" if m.get("tag") else ""
        done_txt = "[dim]done[/]" if m["done"] else ""
        content = m["content"]
        if m["done"]:
            content = f"[dim]{content}[/]"
        t.add_row(str(m["id"]), tag_txt, content, _fmt_ts(m["created_at"]), done_txt)

    console.print(t)


@memo_app.command("done")
def memo_done(memo_id: int = typer.Argument(..., help="memo ID")) -> None:
    """标记备忘为完成。"""
    if mark_memo_done(memo_id):
        console.print(f"[green]✓[/] memo #{memo_id} marked done")
    else:
        err.print(f"[red]memo #{memo_id} not found or already done[/]")
        raise typer.Exit(1)


@memo_app.command("rm")
def memo_rm(memo_id: int = typer.Argument(..., help="memo ID")) -> None:
    """删除备忘。"""
    if delete_memo(memo_id):
        console.print(f"[green]✓[/] memo #{memo_id} deleted")
    else:
        err.print(f"[red]memo #{memo_id} not found[/]")
        raise typer.Exit(1)


# ── pin ────────────────────────────────────────────────────────────────────


@app.command()
def pin(
    text: Optional[str] = typer.Argument(None, help="北极星目标内容；不传则显示当前"),
    clear: bool = typer.Option(False, "--clear", help="清除北极星"),
    emit: bool = typer.Option(
        False, "--emit", hidden=True, help="输出 system-reminder（hook 用）"
    ),
    install_hook: bool = typer.Option(
        False, "--install-hook", help="安装 UserPromptSubmit hook"
    ),
    uninstall_hook: bool = typer.Option(False, "--uninstall-hook", help="卸载 hook"),
) -> None:
    """设置 / 查看 / 清除北极星目标，以及管理 hook。"""
    cwd = current_cwd()

    if emit:
        emit_pin(cwd)
        return

    if uninstall_hook:
        changed, msg = uninstall_pin_hook()
        icon = "✓" if changed else "!"
        console.print(f"[{'green' if changed else 'yellow'}]{icon}[/] {msg}")
        return

    if install_hook:

        def _confirm(diff: str) -> bool:
            console.print("[bold]将向 ~/.claude/settings.json 写入以下变更：[/]")
            for line in diff.splitlines():
                if line.startswith("+"):
                    console.print(f"[green]{line}[/]")
                elif line.startswith("-"):
                    console.print(f"[red]{line}[/]")
                else:
                    console.print(f"[dim]{line}[/]")
            return typer.confirm("确认写入？", default=True)

        changed, msg = install_pin_hook(confirm_fn=_confirm)
        icon = "✓" if changed else "!"
        console.print(f"[{'green' if changed else 'yellow'}]{icon}[/] {msg}")
        return

    if clear:
        if clear_pin(cwd):
            console.print("[green]✓[/] 北极星已清除")
        else:
            console.print("[dim]北极星未设置[/]")
        return

    if text:
        set_pin(cwd, text)
        console.print(f"[green]★[/] 北极星已设置：{text}")
        status = hook_status()
        if status != "installed":
            console.print(
                "[dim]提示：运行 `cc pin --install-hook` 让 Claude 每轮自动感知北极星[/]"
            )
        return

    # show
    content = get_pin(cwd)
    if content:
        console.print(f"[bold]★ 北极星[/]  {content}")
        console.print(f"[dim]hook 状态: {hook_status()}[/]")
    else:
        console.print('[dim]当前项目没有北极星。运行 `cc pin "你的目标"` 设置。[/]')


# ── resume ─────────────────────────────────────────────────────────────────


@app.command()
def resume() -> None:
    """一屏展示当前项目的状态：北极星、待办、上次对话、token 用量。"""
    cwd = current_cwd()

    sessions = list_sessions(cwd)
    path = sessions[0].path if sessions else None

    # header
    branch = sessions[0].git_branch if sessions else None
    branch_str = f"  [dim]({branch})[/]" if branch else ""
    console.print(Rule(f"[bold]{cwd}[/]{branch_str}", style="blue"))

    # north star
    content = get_pin(cwd)
    if content:
        console.print(
            Panel(
                content,
                title="[bold yellow]★ 北极星[/]",
                border_style="yellow",
                expand=False,
            )
        )
    else:
        console.print('[dim]★ 北极星未设置  (cc pin "目标" 设置)[/]')

    console.print()

    # next-step memos
    next_memos = list_memos(cwd, only_open=True, tag="next")
    if next_memos:
        console.print("[bold]✓ 待办 (next)[/]")
        for m in next_memos:
            console.print(
                f"  #{m['id']}  {m['content']}  [dim]{_fmt_ts(m['created_at'])}[/]"
            )
    else:
        console.print("[dim]✓ 无待办[/]")

    console.print()

    if path is None:
        console.print("[dim]💬 未找到 Claude Code session[/]")
        return

    # last assistant message
    msgs = get_assistant_messages(path)
    if msgs:
        last = msgs[-1]
        preview = last.text[:400].replace("\n", " ")
        if len(last.text) > 400:
            preview += " …"
        sid_short = last.session_id[:8] if last.session_id else "?"
        console.print(
            Panel(
                preview,
                title=f"[bold]💬 上次对话[/]  [dim]session {sid_short}  {_fmt_ts(last.timestamp)}[/]",
                border_style="dim",
            )
        )
    else:
        console.print("[dim]💬 无 assistant 消息[/]")

    console.print()

    # usage
    u = session_usage(path)
    if u.message_count:
        cache_pct = (
            round(u.cache_read / (u.input_tokens + u.cache_read) * 100)
            if (u.input_tokens + u.cache_read) > 0
            else 0
        )
        console.print(
            f"[bold]📊 Token 用量[/]  "
            f"input [cyan]{_fmt_tokens(u.input_tokens)}[/]  "
            f"output [cyan]{_fmt_tokens(u.output_tokens)}[/]  "
            f"cache_read [cyan]{_fmt_tokens(u.cache_read)}[/] ({cache_pct}%)  "
            f"messages [dim]{u.message_count}[/]"
        )

    console.print()

    # resume hint
    if sessions:
        sid = sessions[0].session_id
        console.print(Rule(style="dim"))
        console.print(
            f"续接上次会话：  [bold]claude --resume {sid}[/]",
            style="dim",
        )


# ── sessions ─────────────────────────────────────────────────────────────────


@app.command()
def sessions() -> None:
    """列出当前项目的所有 Claude Code 会话（按最近活动排序）。"""
    cwd = current_cwd()
    sess = list_sessions(cwd)
    if not sess:
        console.print(f"[dim]No sessions for[/] {cwd}")
        return

    t = Table(box=None, pad_edge=False, show_header=True)
    t.add_column("#", style="dim", width=3)
    t.add_column("session", style="cyan")
    t.add_column("分支", width=14)
    t.add_column("最近活动", style="dim", width=12)
    t.add_column("消息", justify="right", width=5)

    for i, s in enumerate(sess, start=1):
        try:
            count = len(get_assistant_messages(s.path))
        except OSError:
            count = 0
        ts = _fmt_ts(datetime.fromtimestamp(s.mtime, timezone.utc).isoformat())
        t.add_row(
            str(i),
            s.session_id[:8],
            s.git_branch or "-",
            ts,
            str(count),
        )
    console.print(t)
    console.print(
        f"\n[dim]取回某条：[/] cc copy -S <session>   "
        f"[dim]审计：[/] cc audit -S <session>"
    )


# ── search ───────────────────────────────────────────────────────────────────


@app.command()
def search(
    query: str = typer.Argument(..., help="关键词（不区分大小写）"),
    limit: int = typer.Option(20, "--limit", "-l", help="最多显示几条命中"),
    full: bool = typer.Option(False, "--full", help="显示完整消息而非摘要"),
) -> None:
    """跨当前项目所有 session 全文搜索 assistant 回答。"""
    cwd = current_cwd()
    hits = search_messages(cwd, query, limit=limit)
    if not hits:
        console.print(f"[dim]No matches for[/] {query!r}")
        raise typer.Exit(1)

    console.print(
        Rule(f"[bold]Search[/] {query!r}  [dim]({len(hits)} hits)[/]", style="blue")
    )
    for h in hits:
        ts = _fmt_ts(h.timestamp)
        head = f"[cyan]{h.session_id[:8]}[/] [dim]#{h.turn}[/] [dim]{ts}[/]"
        console.print(head)
        if full:
            console.print(h.text)
        else:
            console.print(f"  {h.snippet}")
        console.print()
    console.print(
        f"[dim]取回：[/] cc copy -S <session> -n <从最近倒数的序号>   "
        f"[dim]或 cc show -S <session>[/]"
    )


# ── audit ──────────────────────────────────────────────────────────────────


@app.command()
def audit(
    n: int = typer.Option(1, "-n", help="最近第 n 个 session（1=最新）"),
    files: bool = typer.Option(False, "--files", "-f", help="只展示文件变更"),
    bash: bool = typer.Option(False, "--bash", "-b", help="只展示 bash 命令"),
    all_: bool = typer.Option(False, "--all", "-a", help="展示全部操作（含 read）"),
    since: Optional[str] = typer.Option(
        None, "--since", help="只看最近时间窗：2h / 30m / 1d / 1w"
    ),
    session: Optional[str] = typer.Option(
        None, "--session", "-S", help="指定 session（id 前缀），覆盖 -n"
    ),
) -> None:
    """展示某个 session 的工具调用审计清单（文件变更 / bash 命令 / 工具调用）。

    时间过滤：--since 2h 只看最近 2 小时的操作（按操作时间戳）。
    """
    cwd = current_cwd()
    sessions = list_sessions(cwd)
    if not sessions or n > len(sessions):
        err.print("[red]No session found.[/]")
        raise typer.Exit(1)
    if session:
        path = _resolve_session_path(cwd, session)
        sid_full = next((s.session_id for s in sessions if s.path == path), path.stem)
    else:
        path = sessions[n - 1].path
        sid_full = sessions[n - 1].session_id
    entries = parse_audit(path)

    # time filter
    if since is not None:
        cutoff = _parse_since(since)
        if cutoff is None:
            err.print(f"[red]Bad --since[/] {since!r} (use 2h, 30m, 1d, 1w)")
            raise typer.Exit(1)
        entries = [e for e in entries if _ts_after(e.timestamp, cutoff)]

    # kind filter
    if files:
        entries = [e for e in entries if e.kind in ("edit", "write")]
    elif bash:
        entries = [e for e in entries if e.kind == "bash"]
    elif not all_:
        entries = [e for e in entries if e.kind != "read"]

    summary = audit_summary(entries)
    sid = sid_full[:8]
    console.print(
        Rule(
            f"[bold]Audit[/]  session [dim]{sid}[/]  ({len(entries)} actions)",
            style="blue",
        )
    )

    if not entries:
        console.print("[dim]No matching actions.[/]")
        return

    # summary box
    if summary["files_written"] or summary["files_edited"]:
        t = Table(box=None, pad_edge=False, show_header=False)
        t.add_column("", style="dim", width=12)
        t.add_column("")
        if summary["files_written"]:
            t.add_row("written", "  ".join(summary["files_written"]))
        if summary["files_edited"]:
            t.add_row("edited", "  ".join(summary["files_edited"]))
        console.print(t)
        console.print()

    # action table
    t = Table(box=None, pad_edge=False, show_header=True)
    t.add_column("时间", style="dim", width=8)
    t.add_column("类型", width=6)
    t.add_column("详情")

    KIND_COLOR = {
        "edit": "yellow",
        "write": "green",
        "bash": "cyan",
        "read": "dim",
        "tool": "magenta",
    }
    for e in entries:
        color = KIND_COLOR.get(e.kind, "white")
        ts = _fmt_ts(e.timestamp)
        t.add_row(ts, f"[{color}]{e.kind}[/]", e.summary)

    console.print(t)


# ── bookmark ────────────────────────────────────────────────────────────────


@bookmark_app.command("add")
def bookmark_add(
    n: int = typer.Argument(1, help="要书签的消息编号（倒数，1=最近）"),
    note: Optional[str] = typer.Option(None, "--note", "-m", help="备注"),
) -> None:
    """给最近第 n 条 assistant 消息加书签。"""
    cwd = current_cwd()
    path = _require_session(cwd)
    msg = nth_from_last_assistant(path, n)
    if msg is None:
        err.print(f"[red]No message at -{n}[/]")
        raise typer.Exit(1)
    preview = msg.text[:60].replace("\n", " ")
    bid = add_bookmark(cwd, msg.session_id, msg.uuid, note)
    console.print(f"[green]✓[/] bookmark #{bid}  [dim]{preview}[/]")
    if note:
        console.print(f"  note: {note}")


@bookmark_app.command("ls")
def bookmark_ls() -> None:
    """列出当前项目的书签。"""
    cwd = current_cwd()
    bms = list_bookmarks(cwd)
    if not bms:
        console.print("[dim]No bookmarks.[/]")
        return

    # enrich with message preview from sessions
    sessions = list_sessions(cwd)
    uuid_to_text: dict[str, str] = {}
    for s in sessions:
        try:
            for msg in get_assistant_messages(s.path):
                uuid_to_text[msg.uuid] = msg.text[:80].replace("\n", " ")
        except Exception:
            pass

    t = Table(box=None, pad_edge=False, show_header=True)
    t.add_column("ID", style="dim", width=4)
    t.add_column("时间", style="dim", width=10)
    t.add_column("备注", width=16)
    t.add_column("消息预览")
    for b in bms:
        preview = uuid_to_text.get(
            b["message_uuid"], f"[dim]{b['message_uuid'][:12]}…[/]"
        )
        t.add_row(str(b["id"]), _fmt_ts(b["created_at"]), b.get("note") or "", preview)
    console.print(t)


@bookmark_app.command("show")
def bookmark_show(bookmark_id: int = typer.Argument(...)) -> None:
    """显示书签对应消息的完整原文。"""
    cwd = current_cwd()
    bms = list_bookmarks(cwd)
    bm = next((b for b in bms if b["id"] == bookmark_id), None)
    if not bm:
        err.print(f"[red]Bookmark #{bookmark_id} not found.[/]")
        raise typer.Exit(1)
    sessions = list_sessions(cwd)
    for s in sessions:
        if s.session_id == bm["session_id"]:
            for msg in get_assistant_messages(s.path):
                if msg.uuid == bm["message_uuid"]:
                    console.print(msg.text)
                    return
    err.print("[red]Message not found (session may have been deleted).[/]")
    raise typer.Exit(1)


@bookmark_app.command("cp")
def bookmark_cp(bookmark_id: int = typer.Argument(..., help="书签 ID")) -> None:
    """复制书签消息的原始 markdown 到剪贴板。"""
    cwd = current_cwd()
    bms = list_bookmarks(cwd)
    bm = next((b for b in bms if b["id"] == bookmark_id), None)
    if not bm:
        err.print(f"[red]Bookmark #{bookmark_id} not found.[/]")
        raise typer.Exit(1)
    sessions = list_sessions(cwd)
    for s in sessions:
        if s.session_id == bm["session_id"]:
            for msg in get_assistant_messages(s.path):
                if msg.uuid == bm["message_uuid"]:
                    ok, info = copy_text(msg.text)
                    console.print(f"[green]{'✓' if ok else '!'}[/] {info}")
                    return
    err.print("[red]Message not found.[/]")
    raise typer.Exit(1)


@bookmark_app.command("rm")
def bookmark_rm(bookmark_id: int = typer.Argument(...)) -> None:
    """删除书签。"""
    if delete_bookmark(bookmark_id):
        console.print(f"[green]✓[/] bookmark #{bookmark_id} deleted")
    else:
        err.print(f"[red]Bookmark #{bookmark_id} not found.[/]")
        raise typer.Exit(1)


# ── perms ───────────────────────────────────────────────────────────────────


@perms_app.command("ls")
def perms_ls(
    project: bool = typer.Option(False, "--project", "-p", help="只看项目级权限"),
    global_: bool = typer.Option(False, "--global", "-g", help="只看全局权限"),
) -> None:
    """列出 Claude Code 的 allow/deny 权限列表。"""
    cwd = current_cwd()
    data = list_all_scopes(cwd)

    def _print_scope(label: str, info: dict) -> None:
        console.print(f"\n[bold]{label}[/]  [dim]{info['path']}[/]")
        if not info["exists"]:
            console.print("  [dim](文件不存在)[/]")
            return
        for level in ("allow", "deny"):
            color = "green" if level == "allow" else "red"
            items = info[level]
            if items:
                for item in items:
                    console.print(f"  [{color}]{level}[/]  {item}")
            else:
                console.print(f"  [dim]{level}: (空)[/]")

    if not project:
        _print_scope("全局", data["global"])
    if not global_:
        _print_scope("项目", data["project"])


@perms_app.command("add")
def perms_add(
    pattern: str = typer.Argument(..., help="权限 pattern，如 Bash(git*)"),
    deny: bool = typer.Option(
        False, "--deny", "-d", help="加到 deny 列表（默认 allow）"
    ),
    project: bool = typer.Option(False, "--project", "-p", help="写到项目级配置"),
) -> None:
    """添加 allow（或 deny）权限。"""
    cwd = current_cwd()
    level = "deny" if deny else "allow"
    scope = "project" if project else "global"
    added = add_perm(pattern, level, scope, cwd)  # type: ignore[arg-type]
    if added:
        console.print(f"[green]✓[/] [{level}] {pattern}  →  {scope}")
    else:
        console.print(f"[yellow]![/] already exists: [{level}] {pattern}")


@perms_app.command("rm")
def perms_rm(
    pattern: str = typer.Argument(..., help="要移除的 pattern"),
    deny: bool = typer.Option(False, "--deny", "-d", help="从 deny 列表移除"),
    project: bool = typer.Option(False, "--project", "-p", help="从项目级配置移除"),
) -> None:
    """移除 allow（或 deny）权限。"""
    cwd = current_cwd()
    level = "deny" if deny else "allow"
    scope = "project" if project else "global"
    removed = remove_perm(pattern, level, scope, cwd)  # type: ignore[arg-type]
    if removed:
        console.print(f"[green]✓[/] removed [{level}] {pattern}  from  {scope}")
    else:
        console.print(f"[yellow]![/] not found: [{level}] {pattern}")


# ── side ────────────────────────────────────────────────────────────────────


@app.command()
def side(
    question: Optional[str] = typer.Argument(
        None, help="要问的问题（留空进入交互模式）"
    ),
    no_history: bool = typer.Option(
        False, "--no-history", help="不加载当前项目的 session 历史"
    ),
) -> None:
    """在独立 session 里问一个问题，不污染主上下文。

    本质是在一个临时目录里运行 claude，结束后临时目录被删除。
    结果自动复制到剪贴板（如果是非交互模式）。
    """
    import shutil
    import subprocess
    import tempfile

    claude_bin = shutil.which("claude")
    if claude_bin is None:
        err.print(
            "[red]找不到 claude 命令。请确认 Claude Code CLI 已安装并在 PATH 中。[/]"
        )
        raise typer.Exit(1)

    tmpdir = tempfile.mkdtemp(prefix="cc-side-")
    try:
        console.print(f"[dim]侧问题隔离 session（临时目录: {tmpdir}）[/]")
        console.print("[dim]输入 /exit 退出，或 Ctrl+D[/]\n")

        cmd = [claude_bin]
        if question:
            # non-interactive: pipe question via stdin flag
            cmd += ["--print", question]
        # else: interactive

        result = subprocess.run(cmd, cwd=tmpdir)

        if question and result.returncode == 0:
            # try to get last session output and copy
            side_session = latest_session(tmpdir)
            if side_session:
                msgs = get_assistant_messages(side_session)
                if msgs:
                    ok, info = copy_text(msgs[-1].text)
                    console.print(f"\n[green]{'✓' if ok else '!'}[/] answer {info}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── mcp ────────────────────────────────────────────────────────────────────


@app.command(name="mcp")
def mcp_serve(
    install: bool = typer.Option(
        False, "--install", help="写入 ~/.claude/settings.json 并退出"
    ),
    uninstall: bool = typer.Option(
        False, "--uninstall", help="从 settings.json 移除并退出"
    ),
) -> None:
    """启动 MCP Server（stdio），供 Claude Code 调用 memo/pin/bookmark 工具。

    通常不需要手动运行——Claude Code 会按 settings.json 自动启动。
    """
    if install or uninstall:
        _mcp_configure(install)
        return
    from .mcp_server import run

    run()


def _mcp_configure(install: bool) -> None:
    """Write/remove cc-sidecar in the real Claude Code MCP config file.

    Searches in priority order:
      1. ~/.cc-mirror/*/config/.claude.json  (codewiz / mirrored Claude Code)
      2. ~/.claude.json                       (official Claude Code)
    """
    import glob
    import json
    import shutil
    from pathlib import Path

    cc_bin = shutil.which("cc") or "cc"
    entry = {"type": "stdio", "command": cc_bin, "args": ["mcp"]}

    candidates: list[Path] = []
    for pat in sorted(
        glob.glob(str(Path.home() / ".cc-mirror" / "*" / "config" / ".claude.json"))
    ):
        candidates.append(Path(pat))
    candidates.append(Path.home() / ".claude.json")

    # pick the first that exists, else fall back to ~/.claude.json
    path = next((p for p in candidates if p.exists()), candidates[-1])

    if len(candidates) > 1 and path != Path.home() / ".claude.json":
        console.print(f"[dim]检测到 codewiz/mirror，使用 {path}[/]")
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except Exception:
            err.print(f"[red]Failed to parse {path}; refusing to overwrite.[/]")
            raise typer.Exit(1)

    servers: dict = data.setdefault("mcpServers", {})

    if not install:
        if "cc-sidecar" in servers:
            del servers["cc-sidecar"]
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            console.print(f"[green]✓[/] cc-sidecar MCP server removed from {path}")
        else:
            console.print("[dim]cc-sidecar was not registered.[/]")
        return

    servers["cc-sidecar"] = entry
    # backup before writing
    bak = path.with_suffix(".json.bak")
    if path.exists():
        bak.write_text(path.read_text())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    console.print(f"[green]✓[/] MCP server registered in [cyan]{path}[/]")
    console.print(f"  command: [cyan]{cc_bin}[/]  args: [cyan]['mcp'][/]")
    console.print(f"  backup:  [dim]{bak}[/]")
    console.print("[bold yellow]⚠ 必须完全退出 Claude Code 并重新启动后才能生效。[/]")
    console.print(
        "[dim]验证：重启后运行 /mcp 应看到 cc-sidecar 已连接，含 15 个 tool。[/]"
    )


# ── browse (TUI) ─────────────────────────────────────────────────────────────


@app.command()
def browse() -> None:
    """全屏终端浏览器：左栏 session 列表，中栏对话轮次，右栏消息预览。

    快捷键：↑/↓ 移动，Tab 切换栏，/ 搜索，Enter 复制当前消息，q 退出。
    需要 textual：pip install 'cc-sidecar[tui]'
    """
    from .tui import run_browser

    try:
        run_browser(current_cwd())
    except ImportError:
        err.print(
            "[red]textual 未安装。[/] 运行：[cyan]pip install 'cc-sidecar\\[tui]'[/]"
        )
        raise typer.Exit(1)


# ── serve ──────────────────────────────────────────────────────────────────


@app.command()
def serve(
    port: int = typer.Option(7878, "--port", "-p", help="监听端口"),
    no_open: bool = typer.Option(False, "--no-open", help="不自动打开浏览器"),
) -> None:
    """启动本地 Web Dashboard（http://localhost:{port}）。"""
    try:
        import uvicorn
    except ImportError:
        err.print("[red]uvicorn 未安装。运行：pip install cc-sidecar[/]")
        raise typer.Exit(1)

    if not no_open:
        import threading
        import webbrowser

        def _open():
            import time

            time.sleep(1)
            webbrowser.open(f"http://localhost:{port}")

        threading.Thread(target=_open, daemon=True).start()

    from .web.app import create_app

    web = create_app()
    console.print(
        f"[bold green]cc-sidecar web[/] → [link=http://localhost:{port}]http://localhost:{port}[/]"
    )
    uvicorn.run(web, host="127.0.0.1", port=port, log_level="warning")
