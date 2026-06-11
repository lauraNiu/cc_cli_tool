# cc-sidecar Backlog

> 待办需求池。按痛点梯队分级。每项含：现象 / 价值 / 可做方案 / 状态 / 依赖。
> 状态图例：⬜ 未开始 · 🚧 进行中 · ✅ 已完成 · 🅿️ 阻塞（依赖 Claude Code 本身）

---

## 🔴 第一梯队：高频高痛，可独立实现

### B1. 上下文窗口逼近预警 ⬜
- **现象**：cache hit 掉到 60%、token 烧到 180K，但用户毫无察觉；Claude 开始重复、忘记早期决策、给出已否决的方案。
- **现状**：cc-sidecar 只显示总 token，不提示"该开新 session 了"。
- **可做**：
  - `cc resume` / web dashboard 加警戒线（如 output > 150K 或 cache hit < 70% 时红字）。
  - 进一步：在 `UserPromptSubmit` hook 里主动注入"context 紧张，回答请精简"给 Claude。
- **依赖**：`jsonl.session_usage`（已有）。需定义阈值常量 + 在 resume/web/hook 三处接入。

### B2. per-turn token 成本可见 ⬜
- **现象**：一个 prompt 让 Claude 读 8 文件 + 跑 3 次 bash，这一轮单独烧多少？不知道。
- **价值**：识别"贵但低价值"模式（如每次都先 ls 整个项目）。
- **可做**：`cc audit` 增加 per-turn token 列；找出 top 5 最贵 prompt。
- **依赖**：需把 user prompt 与其后续 assistant.usage 关联（按 parentUuid 链）。`jsonl` 需扩展 turn 级聚合。

### B3. 跨 session / 跨项目全文搜索 ✅（当前项目维度已完成 v0.2.1）
- **现象**："上周三写过的 retry 装饰器在哪个 session？"→ 翻 50 个文件。
- **已实现**：`cc search "..."`（跨当前项目所有 session）、`cc browse` 的 `/` 搜索、Web `/api/search`、MCP `search_history`。
- **剩余**：① 跨**项目**搜索（目前限当前 cwd）；② Web 前端把 `/api/search` 接进顶栏搜索框（后端已就绪）。
- **依赖**：跨项目需遍历 `~/.claude/projects/*`，结果带项目名。

### B4. 反馈沉淀到下一个 session ⬜
- **现象**："不要用 jest，用 vitest" — 本 session 听懂，新 session 又写 jest。
- **现状**：Claude Code Memory 部分解决，但用户看不到、改不了、不知存了什么。
- **可做**：
  - `cc memory ls / edit / rm` — 把 Memory 文件变成可审计的。
  - 或 cc-sidecar 自维护"项目级 feedback"，通过 hook 注入。
- **依赖**：需定位 Claude Code Memory 文件路径与格式（待调研）。

### B5. 决策抽取：session → PR 描述 / 日报 ⬜
- **现象**：讨论 2 小时拍板"用 SSE 不用 WebSocket"，写 PR 时要重新组织"为什么"。
- **可做**：`cc digest` — 让 Claude 读 session JSONL，生成决策记录 / 日报 / PR 描述草稿。
- **定位**：MCP `get_last_message` 的自然延伸；可做成 MCP tool + CLI 双入口。
- **依赖**：需调 LLM（或让 Claude 自己读）；考虑用 `cc side` 的隔离机制跑摘要。

---

## 🟡 第二梯队：高痛但需更大动作

### B6. session fork 🅿️
- **现象**：聊到一半想"如果用方案 B 会怎样"，只能复制 prompt 重开，丢上下文。
- **限制**：Claude Code 本身缺失。cc-sidecar 顶多做"导出 session 状态 → 重建 prompt 链"，精度有限。
- **依赖**：Claude Code 无 fork API；属阻塞项。

### B7. compact 前保护关键决策 ⬜
- **现象**：200 轮自动 compact 后，Claude 忘了"已否决 Redux"。
- **可做**：把 pin + 高优先级 bookmark 在 compact 前通过 hook 注入 system reminder，使其必然保留。
- **依赖**：需 Claude Code 有 PreCompact hook（待确认）；否则降级为每轮 hook 注入。

### B8. 危险操作风险评估 + 回滚 ⬜
- **现象**：Claude 跑 `rm -rf node_modules && git clean -fd`，用户想"删了什么、能恢复吗"。
- **现状**：`cc audit` 只列举，无危险等级。
- **可做**：
  - audit 给每条 bash 打分（rm / git reset / force push 标红）。
  - `cc undo` 基于 git reflog 给出回滚建议。
- **依赖**：bash 危险模式规则表；reflog 解析。`audit.py` 扩展。

---

## 🟢 第三梯队：小但有趣

### B9. 多 session 并发状态面板 ⬜
- **现象**：同开 3 个 Claude Code 终端，不知哪个在跑 / 挂在权限确认 / 空闲。
- **可做**：Web dashboard 加"状态"列（基于 JSONL 最后写入时间 + 是否有 pending tool_use）。
- **依赖**：`list_sessions` 已有 mtime；需检测末行是否为未配对 tool_use。

### B10. CLAUDE.md / Skills 漂移检测 ⬜
- **现象**：CLAUDE.md 写"用 Pinia"，实际早改成 Zustand。
- **可做**：`cc lint` 比对 CLAUDE.md 与真实代码（package.json / 文件结构），提示过时条目。
- **依赖**：解析 CLAUDE.md + package.json；启发式匹配。

### B11. 大段粘贴 / 截图工作流 ⬜
- **现象**：粘 1000 行 log 卡 2 秒；给 Claude 看截图要先存盘再输路径。
- **可做**：`cc paste` 接管系统剪贴板写到 `/tmp/cc-paste-*` 并返回路径（含图片）。
- **依赖**：剪贴板图片读取（pyperclip 不支持图片，需 PIL / pngpaste）。

### B12. cc-sidecar 自身元痛点 ⬜
- **memo 归档**：完成 7 天后自动收起（`list_memos` 加时间过滤 / `cc memo archive`）。
- **MCP 触发指引**：system reminder 加"长任务每 30 分钟主动调 session_summary"等提示。
- **多目标 pin**：pin 现为单值，支持"本周做 A 和 B"（schema 改为多行 / 多条）。
- **依赖**：store schema 微调；hook/MCP instructions 文案。

---

## 优先级建议（实现成本 vs 价值）

| 优先 | 项 | 理由 |
|---|---|---|
| P0 | B1 上下文预警 | 价值最高、成本低，复用现有 usage |
| P0 | B3 剩余（跨项目搜索 + Web 前端接线） | 已有底座，补全收益大 |
| P1 | B8 危险操作标红 | audit 扩展，安全价值高 |
| P1 | B12 memo 归档 + 多目标 pin | 自身体验，成本低 |
| P2 | B2 per-turn token | 需 turn 聚合，中等成本 |
| P2 | B5 cc digest | 需 LLM 调用，体验亮点 |
| P3 | B9/B10/B11 | 独立小功能，按需 |
| 阻塞 | B6 fork / B7 compact | 依赖 Claude Code 能力 |
