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

## 所有命令速查

```
cc copy [-n N] [-c IDX] [-C] [--show]
cc show [-n N] [-c IDX] [-C]
cc memo add <text> [--next] [--idea]
cc memo ls [--next] [--all]
cc memo done <id>
cc memo rm <id>
cc pin [text] [--clear] [--install-hook] [--uninstall-hook]
cc resume
cc serve [--port N] [--no-open]
cc --version
```

---

## 延后功能（v0.2+）

- `cc bookmark` — 消息级书签（`--code` 代码专用书签）
- `cc audit` — session 完整操作清单（改了哪些文件、运行了哪些命令）
- `cc side` — 侧问题隔离（不污染主 session 上下文）
- 实时 token 监控（tail session JSONL + WebSocket 推送）
- 多 session 面板（Dashboard 的 `/` 页增强）
