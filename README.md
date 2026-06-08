# cc-sidecar

Claude Code CLI 辅助工具，解决高频使用中的 4 个核心痛点。

| 痛点 | 命令 |
|---|---|
| 复制回答丢失 markdown 结构 | `cc copy` |
| 想法/待办无处存放 | `cc memo` |
| 长会话 Claude 跑偏 | `cc pin` + hook |
| 关终端后不知道上次做到哪 | `cc resume` |

可选启动本地 Web Dashboard：`cc serve`

---

## 安装

需要 Python 3.11+。

```bash
git clone <repo>
cd cli_tool
pip install -e .
```

验证：

```bash
cc --help
```

---

## 命令

### `cc copy` — 复制原始 Markdown

从最近的 Claude Code session 中取出 assistant 回答的**原始 markdown**（含代码块、表格、列表结构），复制到剪贴板。

```bash
cc copy              # 复制最近一条 assistant 回答
cc copy -n 2         # 复制倒数第 2 条
cc copy -C           # 列出最近一条里的所有代码块（编号 + 语言 + 预览）
cc copy -c 1         # 复制第 1 个代码块（纯代码，不含 ``` 围栏）
cc copy --show       # 复制的同时打印到 stdout
```

`cc show` 与 `cc copy` 参数相同，但只打印不复制（适合管道使用）。

> **无 GUI 环境**（SSH、容器）：clipboard 不可用时自动 fallback 写到 `/tmp/cc-copy.md` 并提示路径。

---

### `cc memo` — 轻量便签

按项目目录（cwd）隔离，不需要建文件，关终端后仍然存在。

```bash
cc memo add "优化 store.py 的索引"          # 普通备忘
cc memo add "记得跑 pytest" --next          # 标记为下一步待办
cc memo add "可以考虑加缓存" --idea         # 标记为想法

cc memo ls                                  # 列出当前项目所有未完成备忘
cc memo ls --next                           # 只看待办
cc memo ls --all                            # 包含已完成

cc memo done 3                              # 标记 #3 完成
cc memo rm 3                               # 删除 #3
```

---

### `cc pin` — 北极星目标（防漂移）

给当前项目设置一个「北极星」目标，在 `cc resume` 里展示，并可选通过 hook 让 Claude 每轮自动感知。

```bash
cc pin "重构 store.py 但不改公共 API"       # 设置（覆盖旧值）
cc pin                                      # 显示当前北极星
cc pin --clear                              # 清除
```

#### 安装 hook（让 Claude 每轮感知北极星）

```bash
cc pin --install-hook
```

安装前会打印 `~/.claude/settings.json` 的变更 diff 并请求确认。安装后，每次在 Claude Code 里发 prompt，hook 都会把北极星目标注入 `<system-reminder>` 块，让 Claude 在回答前先「看到」目标。

```bash
cc pin --uninstall-hook    # 精确移除，不影响其他 hooks
```

---

### `cc resume` — 跨 session 续接

关掉终端重新打开后，运行 `cc resume` 一屏展示所有上下文：

```
───────── /Users/you/myproject  (main) ─────────

★ 北极星
  重构 store.py 但不改公共 API

✓ 待办 (next)
  #3  记得跑 pytest              14:02
  #7  更新 README                昨天 16:30

💬 上次对话  session b574dc9e  2 小时前
  > 好的，我已经完成了 store.py 的重构，所有公共 API 保持不变…

📊 Token 用量  input 188  output 130K  cache_read 9.6M (100%)  messages 142

续接上次会话：  claude --resume b574dc9e-5494-44ef-907c-3864e4e335f4
```

直接复制最后一行命令续接会话。

---

### `cc serve` — Web Dashboard

```bash
cc serve                  # 启动并自动打开浏览器，默认 http://localhost:7878
cc serve --port 8080      # 自定义端口
cc serve --no-open        # 不自动打开浏览器
```

Dashboard 功能：

- **项目列表**：所有有 Claude Code session 的目录，按最近活跃排序，显示北极星状态和待办数
- **项目详情**：
  - 北极星（可在线编辑）
  - 待办列表（可勾完成、删除、新增）
  - 最近 15 条 assistant 对话（带语法高亮的 markdown 渲染）
  - 每条对话右上角「复制原文」按钮（取原始 markdown）
  - Token 用量统计

---

## 数据存储

| 数据 | 位置 | 说明 |
|---|---|---|
| session JSONL（只读） | `~/.claude/projects/<encoded-cwd>/*.jsonl` | Claude Code 写入，cc-sidecar 只读 |
| memo / pin | `~/.cc-sidecar/data.db` | SQLite，WAL 模式 |
| hook 备份 | `~/.cc-sidecar/settings.bak` | 安装 hook 前自动备份 |

---

### `cc audit` — 操作审计

列出当前 session 里 Claude 调用的全部工具（写了哪些文件、跑了哪些命令）：

```bash
cc audit              # 列出所有操作（排除 read）
cc audit --files      # 只看文件写入 / 编辑
cc audit --bash       # 只看 bash 命令
cc audit --all        # 含 read 操作
cc audit -n 2         # 查看倒数第 2 个 session
```

---

### `cc bookmark` — 消息书签

把重要的 assistant 回答打标签，方便跨 session 回查：

```bash
cc bookmark add 1              # 给最近一条加书签
cc bookmark add 2 --note "重要方案"
cc bookmark ls                 # 列出所有书签（含消息预览）
cc bookmark show 3             # 显示书签 #3 的完整原文
cc bookmark cp 3               # 复制书签 #3 到剪贴板
cc bookmark rm 3               # 删除书签
```

Web Dashboard 里每条消息右上角也有 🔖 按钮，点击后输入备注即可书签。

---

### `cc perms` — 权限管理

查看和修改 Claude Code 的 allow/deny 列表（`~/.claude/settings.json`）：

```bash
cc perms ls                    # 列出全局 + 项目权限
cc perms ls --global           # 只看全局
cc perms ls --project          # 只看项目级

cc perms add "Bash(git*)"      # 加到全局 allow
cc perms add "Bash(rm*)" --deny           # 加到全局 deny
cc perms add "Bash(npm*)" --project       # 加到项目级 allow

cc perms rm "Bash(git*)"       # 从 allow 移除
cc perms rm "Bash(rm*)" --deny            # 从 deny 移除
```

---

### `cc side` — 侧问题隔离

在独立临时 session 里问一个问题，完全不污染主 session 的上下文：

```bash
cc side "Python 的 GIL 是什么？"     # 非交互模式，回答自动复制到剪贴板
cc side                               # 交互模式，进入独立 Claude session
```

session 结束后临时目录自动删除。

---

## Web Dashboard 新功能（v0.2）

- **实时 token 监控**：每 3 秒轮询，数字实时更新，有新回答时指示灯变绿
- **历史 session 面板**：点开 "历史 Sessions" 折叠栏，看到该项目所有历史 session 的消息数 / 输出 tokens / 最后回答预览
- **消息书签按钮**：每条对话右上角的 🔖，点击输入备注即可保存书签

---

## 所有命令速查

```
cc copy [-n N] [-c 1,3|all] [-C] [--show]
cc show [-n N] [-c 1,3|all] [-C]
cc memo add <text> [--next] [--idea]
cc memo ls [--next] [--all]
cc memo done <id>
cc memo rm <id>
cc bookmark add [N] [--note TEXT]
cc bookmark ls | show <id> | cp <id> | rm <id>
cc pin [text] [--clear] [--install-hook] [--uninstall-hook]
cc audit [--files] [--bash] [--all] [-n N]
cc perms ls [--global] [--project]
cc perms add <pattern> [--deny] [--project]
cc perms rm <pattern> [--deny] [--project]
cc side [question]
cc resume
cc serve [--port N] [--no-open]
cc --version
```
