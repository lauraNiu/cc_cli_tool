# cc-sidecar 构建与编码计划

> Claude Code CLI 辅助工具。MVP 覆盖痛点 #1（原始 md 复制）/ #2（轻量便签）/ #3（北极星 pin）/ #6（跨 session 续接）。本文档是实施蓝本，每个模块写到函数签名 + 行为级别。

---

## 0. 当前进度（2026-06-11，v0.2.0）

> v0.1 MVP（#1/#2/#3/#6）+ v0.2（#4 书签 / #7 侧问题 / #8 权限 / #9 token 监控 / #11 审计 / MCP server）全部完成。版本号已升至 `0.2.0`。

| 模块 | 状态 | 备注 |
|---|---|---|
| `pyproject.toml` | ✅ done | version=0.2.0；新增 `[dev]` extras（pytest）+ pytest 配置 |
| `cc_sidecar/__init__.py` | ✅ done | `__version__ = "0.2.0"`（`cc --version` 直接读取） |
| `cc_sidecar/paths.py` | ✅ done | 修过一次：`_` 和 `/` 都要转 `-` |
| `cc_sidecar/jsonl.py` | ✅ done | 解析 session、抽 text-only assistant 消息、累加 usage；单测覆盖 |
| `cc_sidecar/store.py` | ✅ done | WAL 模式 SQLite；memo/pin/bookmark CRUD + cwd_summary；单测覆盖 |
| `cc_sidecar/clipboard.py` | ✅ done | pyperclip + /tmp fallback |
| `cc_sidecar/cli.py` | ✅ done | 20 个子命令：copy/show/memo/pin/resume/audit/bookmark/perms/side/serve/mcp |
| `cc_sidecar/hook.py` | ✅ done | install/uninstall/emit 实现完毕 |
| `cc_sidecar/audit.py` | ✅ done | 操作审计（files/bash/all 视图） |
| `cc_sidecar/perms.py` | ✅ done | 全局/项目 allow/deny 权限管理 |
| `cc_sidecar/mcp_server.py` | ✅ done | fastmcp stdio server，暴露 12 个 tool |
| `cc_sidecar/web/` | ✅ done | FastAPI + Jinja2；对话导航栏 + token 监控 + memo/pin/bookmark 编辑 |
| `tests/` | ✅ done | test_jsonl.py + test_store.py + conftest.py + fixtures，共 20 用例全绿 |
| 验证 | ✅ done | pytest 20/20 通过；端到端步骤4（hook）需用户手动跑 |

---

## 1. 构建 Plan

### 1.1 目标

做一个**与 Claude Code CLI 平行运行**的辅助工具 `cc`，解决 4 个高频痛点：

| # | 痛点 | 一句话方案 |
|---|---|---|
| #1 | 复制丢 md 结构 | `cc copy` 直接从 session JSONL 取原始 md 进剪贴板 |
| #2 | 想法无处存 | `cc memo` 写入本地 SQLite，按 cwd 分组 |
| #3 | Claude 跑偏 | `cc pin` 设北极星 + `UserPromptSubmit` hook 每轮自动注入 |
| #6 | 关终端断片 | `cc resume` 一屏展示 pin + 待办 + 上次最后一条回答 + token 用量 |

### 1.2 核心架构

```
┌─────────────────────────────────────────────────────────────────┐
│  ~/.claude/projects/<encoded-cwd>/<uuid>.jsonl    [Claude 写]   │
│  - 每行：assistant/user/tool_result/...                         │
│  - message.content 含原始 markdown                              │
│  - message.usage 含 token 数                                    │
└───────────────────────┬─────────────────────────────────────────┘
                        │ 只读解析
                        ▼
            ┌──────────────────────┐
            │  cc_sidecar.jsonl    │  ← 唯一与 Claude Code 耦合处
            └──────────┬───────────┘
                       │
       ┌───────────────┼────────────────┐
       ▼               ▼                ▼
  ┌─────────┐   ┌─────────────┐   ┌──────────┐
  │ cli.py  │   │ web/app.py  │   │ hook.py  │
  │ (Typer) │   │ (FastAPI)   │   │ (注入器)  │
  └────┬────┘   └──────┬──────┘   └────┬─────┘
       │               │               │
       └───────┬───────┴────────┬──────┘
               ▼                ▼
      ┌────────────────┐   ┌───────────────────┐
      │ store.py       │   │ ~/.claude/        │
      │ (SQLite)       │   │ settings.json     │
      │ ~/.cc-sidecar/ │   │ [被 hook.py 改]   │
      └────────────────┘   └───────────────────┘
```

**关键设计原则**

- `jsonl.py` 是**唯一**与 Claude Code 内部格式耦合的模块。其余模块只依赖它返回的 dataclass，未来格式变了改一处即可。
- `store.py` 用裸 `sqlite3`，不引 ORM。表少、字段稳定、查询简单。
- `cli.py` 用 Typer，每个子命令 ≤ 30 行，业务下沉到 store/jsonl。
- `web/` 不引前端框架，Jinja2 server-side render + 原生 `<form>` POST + 少量 `fetch`。整个静态资源 ≤ 200 行。
- `hook.py` 默认**不安装**，必须显式 `cc pin --install-hook`，写入前打印 diff 并确认。

### 1.3 数据流（典型操作）

**`cc copy` 全链路**
```
用户在终端 → cli.py:copy(n=1)
  → paths.current_cwd()                          # /Users/.../cli_tool
  → jsonl.latest_session(cwd)                    # 取最新 .jsonl
  → jsonl.nth_from_last_assistant(path, 1)       # 拿到 AssistantMsg
  → clipboard.copy_text(msg.text)                # pyperclip
  → 控制台打印 "✓ copied N chars (model=opus-4.7)"
```

**`cc pin --install-hook` 后用户在 Claude Code 里发 prompt**
```
用户敲 prompt → Claude Code 触发 UserPromptSubmit hook
  → 执行 `cc pin --emit`
  → cli.py:pin(emit=True) → store.get_pin(cwd) → stdout 输出 <system-reminder>...</system-reminder>
  → Claude Code 把 stdout 追加到 prompt 末尾
  → Claude 在回答前先"看到"北极星
```

### 1.4 里程碑

| M | 范围 | 验收 | 预计 |
|---|---|---|---|
| **M1：CLI 骨架 + #1 + #2** | store/clipboard/cli copy+show+memo | `cc copy` 能复制原始 md；`cc memo` 增删查改通 | 1 天 |
| **M2：#3 + #6** | pin / hook 安装器 / resume | hook 真能让 Claude 感知到 pin；resume 一屏展示 | 半天 |
| **M3：Web Dashboard** | FastAPI + 2 个页面 + memo/pin POST | `cc serve` 浏览器能看到项目列表 + 项目详情 | 1 天 |
| **M4：验证 + 打磨** | 跑端到端 5 步 + 修 bug | 5 步全过 | 半天 |

### 1.5 依赖与风险

| 风险 | 应对 |
|---|---|
| JSONL 格式随 Claude Code 升级变化 | `jsonl.py` 全部用 `.get()` 防御性取值，未知字段跳过；遇到全空集合就提示 "session 格式可能已变" |
| `pyperclip` 在 SSH 无 GUI 环境失效 | fallback：写到 `/tmp/cc-copy.md` 并提示路径 |
| `~/.claude/settings.json` 已有用户自定义 hook | 用唯一 marker `"id": "cc-sidecar-pin"` 标记我们的 entry，安装/卸载只动这一条 |
| 多 Claude session 并发写同项目 | MVP 默认只看 mtime 最新那个；后续 #10 解决多会话面板 |
| SQLite 并发（CLI + web 同时写） | `sqlite3.connect(..., isolation_level=None)` + `PRAGMA journal_mode=WAL` |

---

## 2. Coding Plan

### 2.1 项目结构（最终态）

```
cli_tool/
├── pyproject.toml                     ✅
├── PLAN.md                            ← 本文档
├── cc_sidecar/
│   ├── __init__.py                    ✅ __version__
│   ├── paths.py                       ✅ 路径与编码
│   ├── jsonl.py                       ✅ Claude session 解析
│   ├── store.py                       ⏳ SQLite
│   ├── clipboard.py                   ⏳ 复制
│   ├── cli.py                         ⏳ Typer 入口
│   ├── hook.py                        ⏳ settings.json 注入
│   └── web/
│       ├── __init__.py
│       ├── app.py                     ⏳ FastAPI
│       ├── templates/
│       │   ├── base.html
│       │   ├── index.html
│       │   └── project.html
│       └── static/
│           └── style.css
└── tests/
    ├── conftest.py                    ✅ 环境隔离 fixtures（CC_SIDECAR_HOME + lru_cache 清理）
    ├── test_jsonl.py                  ✅ 解析/编码/代码块/usage，11 用例
    ├── test_store.py                  ✅ memo/pin/bookmark/summary，9 用例
    └── fixtures/
        └── sample_session.jsonl       ✅ 脱敏 9 行 session（含 sidechain/tool_use/tool_result 边界）
```

### 2.2 数据模型

#### SQLite schema（`store.py` 启动时建表）

```sql
CREATE TABLE IF NOT EXISTS memos (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  cwd         TEXT    NOT NULL,
  content     TEXT    NOT NULL,
  tag         TEXT,                     -- 'next' | 'idea' | NULL
  done        INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT    NOT NULL,         -- ISO8601 UTC
  done_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_memos_cwd_done ON memos(cwd, done);

CREATE TABLE IF NOT EXISTS pins (
  cwd         TEXT    PRIMARY KEY,
  content     TEXT    NOT NULL,
  updated_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS bookmarks (    -- 预留，MVP 不用
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  cwd           TEXT    NOT NULL,
  session_id    TEXT    NOT NULL,
  message_uuid  TEXT    NOT NULL,
  note          TEXT,
  created_at    TEXT    NOT NULL
);
```

#### Dataclass（`jsonl.py` 已实现）

```python
@dataclass
class AssistantMsg:
    uuid: str
    parent_uuid: str | None
    timestamp: str
    session_id: str
    text: str                    # 拼接好的纯文本 markdown（已剔除 thinking/tool_use）
    model: str
    has_tool_use: bool
    raw: dict

@dataclass
class CodeBlock:
    lang: str
    code: str                    # 不含围栏
    index: int                   # 1-based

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
```

### 2.3 模块详细设计

#### 2.3.1 `paths.py` ✅（已完成，列出接口供其他模块对照）

```python
def encode_cwd(cwd: str | Path) -> str          # / 和 _ → -
def claude_home() -> Path                       # ~/.claude，可被 CLAUDE_HOME 覆盖
def claude_projects_dir() -> Path
def claude_settings_file() -> Path
def project_session_dir(cwd) -> Path
def sidecar_home() -> Path                      # ~/.cc-sidecar，自动 mkdir
def db_path() -> Path
def current_cwd() -> str                        # str(Path.cwd().resolve())
```

#### 2.3.2 `jsonl.py` ✅（已完成）

```python
def latest_session(cwd) -> Path | None
def list_sessions(cwd) -> list[SessionInfo]
def iter_assistant_messages(path) -> Iterator[AssistantMsg]  # 跳过 sidechain、跳过无 text 块
def iter_user_messages(path) -> Iterator[UserMsg]            # 只要 string content 的真实 prompt
def get_assistant_messages(path) -> list[AssistantMsg]
def nth_from_last_assistant(path, n=1) -> AssistantMsg | None
def extract_code_blocks(md) -> list[CodeBlock]               # 支持 ``` 和 ~~~ 围栏
def session_usage(path) -> Usage                             # 累加所有 assistant.usage
```

#### 2.3.3 `store.py` ⏳

**职责**：SQLite 封装。所有写操作单连接、WAL 模式。
**关键设计**：模块级 `_conn()` 懒初始化 + 自动建表；不暴露 `Connection`，只暴露纯函数。

```python
# 内部
def _conn() -> sqlite3.Connection                # 懒初始化 + PRAGMA journal_mode=WAL + 建表
def _now() -> str                                # ISO8601 UTC

# memos
def add_memo(cwd: str, content: str, tag: str | None = None) -> int   # 返回新 id
def list_memos(cwd: str, *, only_open: bool = False, tag: str | None = None) -> list[dict]
def mark_memo_done(memo_id: int) -> bool          # 返回是否真的更新了
def delete_memo(memo_id: int) -> bool
def get_memo(memo_id: int) -> dict | None

# pins
def set_pin(cwd: str, content: str) -> None      # UPSERT
def get_pin(cwd: str) -> str | None
def clear_pin(cwd: str) -> bool
def list_pins() -> list[dict]                    # web dashboard 用

# 综合
def cwd_summary(cwd: str) -> dict                # {pin, open_memo_count, next_count}
```

**返回 dict 而非 dataclass**：避免在 CLI/web 之间多一层转换，模板渲染直接吃 dict 字段。

#### 2.3.4 `clipboard.py` ⏳

```python
def copy_text(text: str) -> tuple[bool, str]:
    """
    返回 (success, info)。
    优先 pyperclip；失败时回退写 /tmp/cc-copy.md 并返回 (False, fallback_path)。
    """
```

#### 2.3.5 `cli.py` ⏳

Typer 子命令组结构：

```
cc
├── copy   [-n N] [--code [IDX]] [--show]
├── show   [-n N] [--code [IDX]]               # 不复制只打印
├── memo   <subcommand>
│   ├── add <text> [--next] [--idea]
│   ├── ls  [--next] [--all]
│   ├── done <id>
│   └── rm   <id>
├── pin    [text] [--clear] [--emit] [--install-hook] [--uninstall-hook]
├── resume
└── serve  [--port 7878] [--no-open]
```

**单文件、Typer Sub-Typer 写法**：

```python
import typer
from rich.console import Console
console = Console()
app = typer.Typer(help="Claude Code sidecar")
memo_app = typer.Typer(help="便签管理")
app.add_typer(memo_app, name="memo")

@app.command()
def copy(
    n: int = typer.Option(1, "-n", help="第 n 条（从最近往前数，1-indexed）"),
    code: Optional[int] = typer.Option(None, "--code", help="只复制第几个代码块；不带参表示列出"),
    show: bool = typer.Option(False, "--show", help="同时打印到 stdout"),
):
    ...

# memo
@memo_app.command("add")
def memo_add(text: str, next_: bool = typer.Option(False, "--next"), idea: bool = typer.Option(False, "--idea")): ...
@memo_app.command("ls")
def memo_ls(only_next: bool = typer.Option(False, "--next"), all_: bool = typer.Option(False, "--all")): ...
@memo_app.command("done")
def memo_done(memo_id: int): ...
@memo_app.command("rm")
def memo_rm(memo_id: int): ...

@app.command()
def pin(
    text: Optional[str] = typer.Argument(None),
    clear: bool = typer.Option(False, "--clear"),
    emit: bool = typer.Option(False, "--emit", hidden=True),       # 给 hook 用
    install_hook: bool = typer.Option(False, "--install-hook"),
    uninstall_hook: bool = typer.Option(False, "--uninstall-hook"),
):
    ...

@app.command()
def resume(): ...

@app.command()
def serve(port: int = 7878, no_open: bool = typer.Option(False, "--no-open")): ...
```

**`cc copy` 详细行为**

```
cc copy           → 最近一条 assistant text → 剪贴板，打印 "✓ copied 2.3KB (opus-4.7, 14:23)"
cc copy -n 2      → 倒数第 2 条
cc copy --code    → 列出最近一条里所有代码块（编号+lang+前 80 字符），不复制
cc copy --code 1  → 复制最近一条的第 1 个代码块（纯代码，不含围栏）
cc copy --show    → 复制 + stdout 打印（管道友好）
```

`cc show` 与 `cc copy` 同参数集，但只打印不复制。

**`cc resume` 输出格式**

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
项目: /Users/niuluyao/Documents/260512-claudecode/cli_tool  (main)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

★ 北极星
  做完 4 个 MVP 痛点（#1/#2/#3/#6）后再考虑扩展

✓ 待办（next）
  #3  在 jsonl.py 加 sidechain 过滤            (今天 14:02)
  #7  pin --install-hook 写之前要打 diff       (今天 15:30)

💬 上次对话（session b574dc9e, 2 小时前）
  最后一条助手回答（节选）:
  > 计划已批准，开始实现。先建任务清单再动手。
  ...

📊 Token 用量（最近 session）
  input: 78   output: 52K   cache_read: 2.6M   cache_creation: 248K   messages: 53

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
继续上次会话：  claude --resume b574dc9e-5494-44ef-907c-3864e4e335f4
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

#### 2.3.6 `hook.py` ⏳

**职责**：安全地往 `~/.claude/settings.json` 的 `hooks.UserPromptSubmit` 里加/移除一条 entry，用 marker `cc-sidecar-pin` 防误删。

```python
HOOK_MARKER = "cc-sidecar-pin"

def install_pin_hook() -> tuple[bool, str]:
    """
    1. 读 settings.json（不存在则新建空 dict）
    2. settings["hooks"]["UserPromptSubmit"] 是 list；遍历找 marker
    3. 已存在 → return (False, "已安装")
    4. 否则 append entry：
       {
         "id": "cc-sidecar-pin",
         "matcher": "",
         "hooks": [{"type": "command", "command": "cc pin --emit"}]
       }
    5. 写回前打印 diff（用 difflib.unified_diff）
    6. typer.confirm("写入？")
    7. 写回
    返回 (写入与否, 信息)
    """

def uninstall_pin_hook() -> tuple[bool, str]:
    """按 marker 精确移除；找不到也安全返回。"""

def hook_status() -> str:                          # "installed" / "missing" / "no-settings"
```

**`cc pin --emit` 输出**（被 hook 调用，stdout 内容会被 Claude Code 附加到 prompt 后）

```
<system-reminder>
[cc-sidecar 北极星] 当前项目目标：{pin_content}
完成前请勿偏离；如已达成请明确告知用户。
</system-reminder>
```

如果当前 cwd 没有 pin，`--emit` 输出空字符串、退出码 0。

#### 2.3.7 `web/app.py` ⏳

**路由**

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/` | 项目列表（按 mtime 倒序） |
| GET | `/p/{encoded_cwd}` | 项目详情（pin、memos、最近消息、usage） |
| POST | `/p/{encoded_cwd}/pin` | 更新/清除 pin（form: `content`） |
| POST | `/p/{encoded_cwd}/memo` | 新增 memo（form: `content`, `tag`） |
| POST | `/p/{encoded_cwd}/memo/{id}/done` | 标记完成 |
| POST | `/p/{encoded_cwd}/memo/{id}/delete` | 删除 |
| GET | `/api/raw?cwd=...&session=...&uuid=...` | 返回该 message 的原始 md（dashboard 复制按钮用） |

**模板**

- `base.html`：极简 header + flash 区
- `index.html`：表格列 [project, last activity, pin?, open memos]
- `project.html`：三栏布局 = pin（顶） / memos（左） / messages（右）+ usage 页脚

**前端交互**

- 不引 React/Vue/Alpine。原生 `<form method=POST>` 处理写操作；服务端处理完 302 回详情页。
- "复制原文" 按钮用 inline `<script>` + `fetch('/api/raw?...')` + `navigator.clipboard.writeText()`。
- 代码块用 `markdown-it-py` + `pygments` 高亮，server-side 渲染好嵌入 HTML。

#### 2.3.8 测试 ⏳

```python
# tests/test_jsonl.py
def test_encode_cwd_underscore():
    assert encode_cwd("/a/b_c/d") == "-a-b-c-d"

def test_extract_code_blocks_basic():
    md = "..."
    blocks = extract_code_blocks(md)
    assert len(blocks) == 2
    assert blocks[0].lang == "python"

def test_iter_assistant_skips_sidechain(fixture_jsonl): ...
def test_session_usage_aggregates(fixture_jsonl): ...

# tests/test_store.py
def test_memo_crud(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SIDECAR_HOME", str(tmp_path))
    mid = add_memo("/p/x", "test", tag="next")
    assert list_memos("/p/x", only_open=True)[0]["id"] == mid
    assert mark_memo_done(mid)
    assert list_memos("/p/x", only_open=True) == []
```

**fixture**：跑 `head -100 真实session.jsonl > tests/fixtures/sample_session.jsonl`，手动脱敏个人路径。

### 2.4 CLI 命令完整规格表

| 命令 | 作用 | 退出码 |
|---|---|---|
| `cc copy` | 复制最近一条 assistant md | 0 成功 / 1 无 session |
| `cc copy -n 2` | 复制倒数第 2 条 | 0 / 1 越界 |
| `cc copy --code` | 列出最近一条里的代码块（不复制） | 0 / 1 无代码块 |
| `cc copy --code 1` | 复制第 1 个代码块 | 0 / 1 越界 |
| `cc copy --show` | 复制 + 同时 stdout 打印 | 0 |
| `cc show ...` | 同 copy 参数，但只打印 | 0 |
| `cc memo add "..." [--next]` | 加 memo | 0 |
| `cc memo ls [--next] [--all]` | 列当前 cwd 的 memo | 0 |
| `cc memo done <id>` | 标记完成 | 0 / 1 不存在 |
| `cc memo rm <id>` | 删除 | 0 / 1 不存在 |
| `cc pin "..."` | 设置 | 0 |
| `cc pin` | 显示 | 0 / 1 未设置 |
| `cc pin --clear` | 清除 | 0 |
| `cc pin --emit` | hook 用，输出 `<system-reminder>` | 0 |
| `cc pin --install-hook` | 安装（带 diff 确认） | 0 |
| `cc pin --uninstall-hook` | 卸载 | 0 |
| `cc resume` | 一屏 dashboard | 0 |
| `cc serve [--port N]` | 启动 web | 0 |

### 2.5 实施顺序（按依赖）

```
M1 (1 天)
  ① store.py        ← 无依赖
  ② clipboard.py    ← 无依赖
  ③ cli.py: copy/show/memo  ← 依赖 ①②③
  M1 验证：开新终端 cc copy → 粘贴；cc memo crud

M2 (半天)
  ④ cli.py: pin (含 --emit)
  ⑤ hook.py
  ⑥ cli.py: pin --install-hook 接 ⑤
  ⑦ cli.py: resume
  M2 验证：装 hook → 在 Claude Code 里发 prompt → 让 Claude 复述北极星

M3 (1 天)
  ⑧ web/app.py + templates/index.html
  ⑨ web/templates/project.html
  ⑩ cli.py: serve
  M3 验证：浏览器看到项目列表 + 详情 + 编辑 pin/memo + 复制原文

M4 (半天)
  ⑪ tests/ 三个测试文件
  ⑫ 跑端到端 5 步
  ⑬ README 写安装+用法
```

### 2.6 端到端验证（M4）

1. **#1**：让 Claude 在另一个会话里写一段含 ```python```代码块和列表的回答 → 新终端 `cc copy` → 粘到 markdown 编辑器，确认结构完整
2. **#1 code-only**：`cc copy --code 1` → 粘贴，确认只有代码本身、无围栏
3. **#2**：`cc memo add "测试" --next` → `cc memo ls --next` 看到 → 在 dashboard 勾完成 → 再 `ls --next` 不显示
4. **#3**：`cc pin "test pin"` → `cc pin --install-hook`（确认 diff）→ Claude Code 里发 "你现在的目标是什么？" → 回答应包含 pin 内容 → `cc pin --uninstall-hook` 后 hook 消失
5. **#6**：关终端重开 → `cc resume` → 看到 pin、next-step memos、上次最后回答、token 用量、resume 命令

### 2.7 不在 MVP（明确延后到 v0.2+）

- #4 消息书签：bookmarks 表已建好，加 `cc bookmark <n>` + dashboard 显示即可
- #5 多代码块/diff：现支持单选，多选/对比延后
- #7 侧问题隔离：要包 `claude` 启动器，复杂度高
- #8 permission 治理：独立 feature，解析 `settings.local.json`
- #9 实时 token 监控：要 tail jsonl 文件 + WebSocket，独立 feature
- #10 多 session 面板：MVP 的 `/` 是雏形，后续扩
- #11 操作审计：jsonl 里全有，加一个 `cc audit <session_id>` 即可

---

## 3. 决策记录（ADR-lite）

- **D1：不引 ORM** — 4 张表 + 简单查询，sqlite3 标准库够用。引 ORM 反而拖慢。
- **D2：不引前端框架** — Server-side render 完全够用。带前端构建会显著提高安装/分发成本。
- **D3：北极星走 hook 而非 CLAUDE.md** — CLAUDE.md 会污染 git、混淆"永久规范"和"本周目标"；hook 是项目级 + 临时性，对得上语义。
- **D4：hook 默认不装** — 改 settings.json 是侵入操作，必须用户显式触发且看 diff 确认。
- **D5：cwd 是 memo/pin 的天然 scope** — Claude 工程师都按项目目录组织工作，跨项目共享需求几乎没有。
- **D6：MVP 不做 sub-session 隔离（#7）** — 要么包一层 `claude` 启动器（复杂），要么改 Claude Code 行为（不可行）。延后。

---

## 4. 风险登记

| ID | 风险 | 触发条件 | 缓解 |
|---|---|---|---|
| R1 | JSONL 格式变化 | Claude Code 升级 | 防御性解析；遇到 0 条提示用户 |
| R2 | hook 误伤用户配置 | 用户改过 settings.json | marker 精确匹配 + 安装前 diff + 备份到 `~/.cc-sidecar/settings.bak` |
| R3 | SQLite 并发冲突 | CLI + web 同时写 | WAL 模式 + 短事务 |
| R4 | `pyperclip` 在无 GUI 失败 | SSH / 容器 | fallback 写文件 |
| R5 | 项目目录名特殊字符 | 含空格、中文 | encode_cwd 已用 Path.resolve()；测试用例覆盖 |

---

## 5. 启动命令（开发期）

```bash
# 安装
cd /Users/niuluyao/Documents/260512-claudecode/cli_tool
pip install -e .
# 或：uv pip install -e .

# 自检
cc --help
cc copy --help

# 跑 web
cc serve
```

---

写完此文档后，下一步：开始 M1 实施（store.py → clipboard.py → cli.py 三个子命令）。
