# cc-sidecar

> Claude Code CLI 重度用户的随身工具箱。**让 session 不再黑盒，让 Claude 不再跑偏，让上下文不再丢失。**

---

## 🤔 你是否遇到过这些痛点？

| 场景 | 痛点 | cc-sidecar 的回答 |
|---|---|---|
| 想把 Claude 写的方案存档/分享 | 终端复制丢失 markdown 结构（代码块、列表、表格全没了） | `cc copy` — 直接从 session JSONL 取**原始 markdown** |
| Claude 提了 3 个下一步建议，但我现在要做别的 | 不值得开个文件，但又必须记下来——不然待会就忘 | `cc memo add "..." --next` — 按项目隔离的便签 |
| 长会话里 Claude 慢慢偏离了最初目标 | 翻 200 轮对话提醒它"我们要做什么"很累 | `cc pin` + hook — 每轮自动注入北极星目标 |
| 关掉终端再回来，完全忘了上次进度 | session ID 一串乱码，待办没记，token 烧了多少没数 | `cc resume` — 一屏展示 pin + 待办 + 上次回答 + token |
| 想搜历史会话里某条关键回答 | 终端滚屏几千行，根本找不到 | Web Dashboard 对话导航栏 + 关键词搜索 |
| 想看这个 session Claude 改了哪些文件 | 翻 100 个工具调用记录眼瞎 | `cc audit --files` — 文件变更清单一屏看完 |
| 想问个无关的小问题但不想脏化主会话 | 问完 Claude 上下文里多了一堆无关内容 | `cc side "..."` — 临时隔离 session，问完即焚 |
| Claude 频繁弹权限确认打断心流 | 不知道全局/项目允许了哪些命令 | `cc perms ls/add/rm` — 一键管理 allow/deny |

---

## ✨ 三种使用形态

cc-sidecar 不绑定单一交互方式，按场景挑：

### 1️⃣ CLI — 给人用

```bash
cc copy                  # 复制最近回答
cc memo add "TODO" --next
cc resume                # 一屏 dashboard
```

### 2️⃣ Web Dashboard — 给眼睛看

```bash
cc serve                 # 浏览器打开 http://localhost:7878
```

- 跨项目鸟瞰：所有 Claude Code 工作目录的活跃度 / 北极星 / 待办
- 实时 token 监控（3 秒轮询，新回答亮绿灯）
- **对话导航栏**（☰）：长会话按消息列目录，关键词搜索，点击跳转
- 历史 session 折叠面板
- 在线编辑 pin / memo / 加书签

### 3️⃣ MCP Server — 给 Claude 用 ⭐ 推荐

```bash
cc mcp --install         # 自动写入 Claude Code 配置，重启生效
```

之后在对话里直接说：

> "把这个方案存成 memo，标记为 next"  
> "我们现在的北极星是什么？"  
> "给上面那条回答打个书签，备注'重要方案'"  
> "列一下当前所有待办"

Claude 自动调用 `memo_add` / `pin_get` / `bookmark_add` / `audit_list` / `search_history` 等 15 个 tool，**完全无需离开会话**。这是把工具升级成"Claude 可感知的项目状态"——Claude 甚至能自己查"我刚改了哪些文件"（`audit_list`）、"当前权限配置"（`perms_list`）、"上次会话说过的方案"（`search_history`）。

---

## 🚀 快速开始（60 秒）

```bash
git clone https://github.com/lauraNiu/cc_cli_tool.git
cd cc_cli_tool
pip install -e .

# 验证
cc --help

# 立即试这三个
cc resume                              # 看看当前项目状态
cc memo add "试试 cc-sidecar" --next   # 加条待办
cc serve                               # 打开 web dashboard
```

要让 Claude 直接调用工具（强烈推荐）：

```bash
cc mcp --install         # 配置 MCP，按提示完全退出 Claude Code 再重启
```

---

## 📦 全部命令

### 复制 & 查看

```bash
cc copy                  # 复制最近 assistant 回答的原始 markdown
cc copy -n 2             # 复制倒数第 2 条
cc copy -C               # 列出最近回答里所有代码块
cc copy -c 1             # 只复制第 1 个代码块（纯代码，无围栏）
cc copy -c 1,3           # 复制第 1 和第 3 个代码块（合并）
cc copy -c all           # 复制所有代码块
cc copy --show           # 复制 + 同时打印到 stdout
cc show ...              # 同 copy 参数，但只打印不复制（管道友好）
```

> 无 GUI 环境（SSH / 容器）clipboard 不可用时自动写到 `/tmp/cc-copy.md`

### 便签

```bash
cc memo add "..."         # 普通备忘
cc memo add "..." --next  # 标记为下一步待办
cc memo add "..." --idea  # 标记为想法
cc memo ls                # 列当前项目的未完成备忘
cc memo ls --next         # 只看待办
cc memo ls --all          # 含已完成
cc memo done 3            # 标记 #3 完成
cc memo rm 3              # 删除 #3
```

### 北极星目标（防漂移）

```bash
cc pin "重构 store.py 但不改公共 API"   # 设置（覆盖旧值）
cc pin                                    # 显示当前
cc pin --clear                            # 清除
cc pin --install-hook                     # 让 Claude 每轮自动感知北极星
cc pin --uninstall-hook                   # 卸载 hook
```

安装 hook 时会打印 `~/.claude/settings.json` 的变更 diff 并请求确认。卸载时按 marker 精确移除，不影响其他 hook。

### 跨 session 续接

```bash
cc resume
```

输出示例：

```
───────── /Users/you/myproject  (main) ─────────

★ 北极星
  重构 store.py 但不改公共 API

✓ 待办 (next)
  #3  记得跑 pytest              14:02
  #7  更新 README                昨天 16:30

💬 上次对话  session b574dc9e  2 小时前
  > 好的，我已经完成了 store.py 的重构…

📊 Token 用量  input 188  output 130K  cache_read 9.6M (100%)  messages 142

续接上次会话：  claude --resume b574dc9e-5494-44ef-907c-3864e4e335f4
```

### 跨 session 浏览 & 搜索 ⭐ 新

终端里找对话，不用再切浏览器。

```bash
cc sessions                    # 列出当前项目所有会话（id / 分支 / 最近活动 / 消息数）
cc search "store 重构"          # 跨所有 session 全文搜索 assistant 回答
cc search "GIL" --full         # 显示完整命中消息而非摘要
cc copy -S b574dc9e            # 从指定历史 session（id 前缀）取回最近回答
cc show -S old1234 -n 2        # 看某历史 session 的倒数第 2 条
```

**全屏 TUI 浏览器**（推荐，需 `pip install 'cc-sidecar[tui]'`）：

```bash
cc browse
```

- 左栏：所有 session 列表
- 中栏：选中 session 的对话轮次（带轮次号、时间、预览）
- 右栏：消息原文（markdown 渲染）
- `/` 跨 session 搜索 · `c` 复制当前消息 · `b` 加书签 · `q` 退出

### 消息书签

```bash
cc bookmark add 1              # 给最近一条加书签
cc bookmark add 2 --note "重要方案"
cc bookmark ls                 # 列所有书签 + 消息预览
cc bookmark show 3             # 显示 #3 的完整原文
cc bookmark cp 3               # 复制 #3 到剪贴板
cc bookmark rm 3               # 删除
```

Web Dashboard 里每条消息右上角的 🔖 按钮也能加书签。

### 操作审计

```bash
cc audit              # 列当前 session 所有操作（排除 read）
cc audit --files      # 只看文件写入/编辑
cc audit --bash       # 只看 bash 命令
cc audit --all        # 含 read
cc audit -n 2         # 倒数第 2 个 session
cc audit --since 2h   # 只看最近 2 小时的操作（30m / 1d / 1w 同理）
cc audit -S b574dc9e  # 指定某历史 session（id 前缀）
```

### 权限管理

```bash
cc perms ls                       # 全局 + 项目权限一览
cc perms ls --global              # 只看全局
cc perms ls --project             # 只看项目

cc perms add "Bash(git*)"         # 加到全局 allow
cc perms add "Bash(rm*)" --deny   # 加到全局 deny
cc perms add "Bash(npm*)" --project  # 加到项目级

cc perms rm "Bash(git*)"          # 移除
```

### 侧问题隔离

```bash
cc side "Python GIL 是什么？"    # 非交互：回答自动复制到剪贴板
cc side                            # 交互模式：进入临时 Claude session
```

临时目录在 `/tmp/cc-side-*`，session 结束自动删除。

### Web Dashboard

```bash
cc serve                  # 默认 7878 端口，自动开浏览器
cc serve --port 8080
cc serve --no-open
```

### MCP Server

```bash
cc mcp --install          # 注册到 Claude Code MCP，自动检测 codewiz/官方
cc mcp --uninstall        # 移除
cc mcp                    # 手动启动 stdio server（Claude Code 通常自动启动）
```

注册后 Claude 可调用 15 个 tool：

- 备忘：`memo_add` / `memo_list` / `memo_done` / `memo_delete`
- 北极星：`pin_get` / `pin_set` / `pin_clear`
- 书签：`bookmark_add` / `bookmark_list` / `bookmark_delete`
- 自省：`session_summary` / `get_last_message` / `audit_list`（查改了哪些文件）/ `perms_list`（查权限）/ `search_history`（跨 session 搜历史）

---

## 💾 数据存储

| 数据 | 位置 | 说明 |
|---|---|---|
| Claude session JSONL | `~/.claude/projects/<encoded-cwd>/*.jsonl` | Claude Code 写，cc-sidecar 只读 |
| memo / pin / bookmark | `~/.cc-sidecar/data.db` | SQLite + WAL 模式 |
| settings 备份 | `~/.cc-sidecar/settings.bak` | 安装 hook / MCP 前自动备份 |

**零侵入原则**：所有 session 数据只读不改，写入只发生在 `~/.cc-sidecar/` 自己的目录和（用户授权后的）`~/.claude.json` / `~/.claude/settings.json`。

---

## 🏗 技术栈

- **Python 3.11+** + Typer（CLI）+ FastAPI/Jinja2（Web）+ fastmcp（MCP server）
- **SQLite** 标准库 + WAL 模式（无 ORM）
- **markdown-it-py** + Pygments（web 端 markdown 渲染 + 代码高亮）
- **无前端构建**：原生 HTML + 少量 fetch，单一 CSS 文件

---

## 📋 速查表

```
cc copy [-n N] [-c 1,3|all] [-C] [--show] [-S SESSION]   复制原始 markdown
cc show [-n N] [-c 1,3|all] [-C] [-S SESSION]            打印不复制
cc sessions                                   列出当前项目所有会话
cc search <关键词> [--limit N] [--full]        跨 session 全文搜索
cc browse                                     全屏 TUI 浏览器（需 [tui]）
cc memo add <text> [--next] [--idea]          便签新增
cc memo ls [--next] [--all]                   便签列出
cc memo done|rm <id>                          完成/删除
cc bookmark add [N] [--note TEXT]             加书签
cc bookmark ls|show|cp|rm <id>                列出/查看/复制/删除
cc pin [text] [--clear|--install-hook|--uninstall-hook]
cc audit [--files|--bash|--all] [-n N] [--since 2h] [-S SESSION]
cc perms ls|add|rm [--deny] [--project|--global]
cc side [question]                            侧问题隔离
cc resume                                     一屏 dashboard
cc serve [--port N] [--no-open]               启动 web
cc mcp [--install|--uninstall]                MCP server 管理
cc --version
```

---

## 🛣 Roadmap

已实现 v0.1 + v0.2 全部规划功能（11 个核心痛点），v0.2.1 补齐跨 session 能力：

- ✅ 终端 TUI（Textual）`cc browse` — 不开浏览器在终端里浏览/搜索会话
- ✅ 跨 session：`cc sessions` / `cc search` / `cc copy -S` / `cc audit --since`
- ✅ MCP 自省 tool：`audit_list` / `perms_list` / `search_history`
- ✅ Web `/api/search` 跨 session 搜索后端

后续可能加入：

- tmux / starship status bar 集成 — 状态栏直接显示 pin / token
- 多账号 / 多 workspace 切换面板
- 跨项目搜索（"上周三在 X 项目说过的那个方案"，目前 search 限当前项目）
- session 导出（markdown / HTML 单文件）
- Web 前端把 `/api/search` 接进对话导航栏（后端已就绪）

欢迎提 issue / PR 讨论。

---

## License

MIT
