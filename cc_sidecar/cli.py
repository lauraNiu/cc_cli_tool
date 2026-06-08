"""cc — Claude Code sidecar CLI.

Sub-commands:
  copy   Copy a recent assistant message (raw markdown) to clipboard
  show   Print a recent assistant message without copying
  memo   Lightweight memo management (add / ls / done / rm)
  pin    North-star goal management + hook installer
  resume Show last session state for the current project
  serve  Launch local web dashboard
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from . import __version__
from .clipboard import copy_text
from .hook import emit_pin, hook_status, install_pin_hook, uninstall_pin_hook
from .jsonl import (
    extract_code_blocks,
    get_assistant_messages,
    latest_session,
    list_sessions,
    nth_from_last_assistant,
    session_usage,
)
from .paths import current_cwd
from .store import (
    add_memo,
    clear_pin,
    delete_memo,
    get_pin,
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
app.add_typer(memo_app, name="memo")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"cc-sidecar {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(False, "--version", callback=_version_callback, is_eager=True),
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
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)


# ── copy / show ────────────────────────────────────────────────────────────


@app.command()
def copy(
    n: int = typer.Option(1, "-n", help="第 n 条（从最近往前数，1-indexed）"),
    code: Optional[int] = typer.Option(None, "--code", "-c", help="复制第几个代码块（从 1 开始）"),
    list_code: bool = typer.Option(False, "--list-code", "-C", help="列出所有代码块（不复制）"),
    show: bool = typer.Option(False, "--show", "-s", help="同时打印到 stdout"),
) -> None:
    """复制最近一条 assistant 回答的原始 markdown 到剪贴板。"""
    cwd = current_cwd()
    path = _require_session(cwd)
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
        if code < 1 or code > len(blocks):
            err.print(f"[red]Code block {code} not found (total: {len(blocks)})[/]")
            raise typer.Exit(1)
        text = blocks[code - 1].code
    else:
        text = msg.text

    if show:
        console.print(text)

    ok, info = copy_text(text)
    model_short = msg.model.split("-")[-1] if msg.model else "?"
    ts = _fmt_ts(msg.timestamp)
    icon = "✓" if ok else "!"
    console.print(f"[green]{icon}[/] {info}  [dim]{model_short} · {ts}[/]")


@app.command()
def show(
    n: int = typer.Option(1, "-n", help="第 n 条（从最近往前数，1-indexed）"),
    code: Optional[int] = typer.Option(None, "--code", "-c", help="只打印第几个代码块"),
    list_code: bool = typer.Option(False, "--list-code", "-C", help="列出所有代码块"),
) -> None:
    """打印最近一条 assistant 回答的原始 markdown（不复制）。"""
    cwd = current_cwd()
    path = _require_session(cwd)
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
        if code < 1 or code > len(blocks):
            err.print(f"[red]Code block {code} not found[/]")
            raise typer.Exit(1)
        console.print(blocks[code - 1].code)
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
    emit: bool = typer.Option(False, "--emit", hidden=True, help="输出 system-reminder（hook 用）"),
    install_hook: bool = typer.Option(False, "--install-hook", help="安装 UserPromptSubmit hook"),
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
        console.print("[dim]当前项目没有北极星。运行 `cc pin \"你的目标\"` 设置。[/]")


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
        console.print(Panel(content, title="[bold yellow]★ 北极星[/]", border_style="yellow", expand=False))
    else:
        console.print("[dim]★ 北极星未设置  (cc pin \"目标\" 设置)[/]")

    console.print()

    # next-step memos
    next_memos = list_memos(cwd, only_open=True, tag="next")
    if next_memos:
        console.print("[bold]✓ 待办 (next)[/]")
        for m in next_memos:
            console.print(f"  #{m['id']}  {m['content']}  [dim]{_fmt_ts(m['created_at'])}[/]")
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
    console.print(f"[bold green]cc-sidecar web[/] → [link=http://localhost:{port}]http://localhost:{port}[/]")
    uvicorn.run(web, host="127.0.0.1", port=port, log_level="warning")
