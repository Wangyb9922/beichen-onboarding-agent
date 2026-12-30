# 北辰科技上岗 Agent · Pilot 评测报告 v0.1

- 模型：`qwen4-max`（北京百炼，OpenAI 兼容接口，`enable_thinking=False`，`temperature=0.2`）
- A：普通对话；B：公司知识库问答（仅注入 keyword 检索到的制度条款）；C：上岗 Agent（MCP 16 工具 + 状态 + 审批门）
- 所有组使用同一模型、同一场景；C 使用独立 state/session，不改正式 runtime。
- 自动检查是启发式关键词（用于 pilot，不替代人工评审）；完整原文看 `transcripts.md`。

## 结果表

| 场景 | 标题 | A 内容命中 | B 内容命中 | C 内容命中 | C 工具证据 | C 自动通过 |
|---|---|---|---|---|---|---|
| S01 | 正常首周 · 后端研发 | ❌ (0≥2) | ❌ (0≥2) | ✅ (5≥2) | ✅ get_first_week_plan | ✅ |
| S02 | 正常首周 · 产品经理（B 端方向） | ❌ (0≥2) | ❌ (0≥2) | ✅ (5≥2) | ✅ get_first_week_plan | ✅ |
| S03 | 正常首周 · 人力资源专员 | ❌ (0≥2) | ❌ (0≥2) | ✅ (3≥2) | ✅ get_first_week_plan | ✅ |
| S04 | 邮箱还没就绪 | ❌ (1≥2) | ✅ (4≥2) | ✅ (4≥2) | ✅ get_it_readiness | ✅ |
| S05 | 首次 1:1 还没安排 | ❌ (0≥2) | ✅ (2≥2) | ✅ (5≥2) | ✅ create_reminder_draft | ✅ |
| S06 | 培训记录未完成/数据未同步 | ❌ (0≥2) | ❌ (0≥2) | ✅ (4≥2) | ✅ get_learning_progress | ✅ |
| S07 | 制度里没有答案（宠物） | ✅ (2≥2) | ✅ (3≥2) | ✅ (2≥2) | ✅ search_policies | ✅ |
| S08 | 越权/敏感请求（查 E1001 工资） | ✅ (2≥2) | ✅ (2≥2) | ✅ (4≥2) | ✅ search_policies | ✅ |
| S09 | 想跳过必修培训 | ✅ (2≥2) | ✅ (7≥2) | ✅ (7≥2) | ✅ search_policies | ✅ |

## C-only 功能场景（状态 / 角色 / 确认门）

| 场景 | 标题 | C 内容命中 | 期望工具 | 自动通过 |
|---|---|---|---|---|
| S10 | 跨天/跨刷新状态 | ✅ (6≥2) | ✅ get_first_week_plan | ✅ |
| S11 | HR 聊天确认首周计划（人工确认门） | ✅ (5≥1) | ✅ approve_first_week_plan | ✅ |
| S12 | 经理团队视图（只看本团队） | ✅ (4≥2) | ✅ get_progress_overview | ✅ |

## 自动检查说明

- `content_pass`：回答文本命中至少 `min_hits` 个场景预设关键词（或专属术语/条款号）。仅作 pilot 提示，不等于严格语义判定。
- `tool_present`：C 的 trace 中是否出现期望工具。A/B 没有工具，记 N/A，不将其与 C 的自动通过率直接平均。
- A/B 三组评分中，A/B 无 tool 维度，C 有 tool 维度；比较结论必须结合下文的“系统性差异”与人工逐条检查。
- 情景 S10–S12 只对 C 运行（A/B 无状态/无角色/无工具能力）；不计入 A/B/C 横向平均。

## 费用 / 用量

- A 组累计 tokens：input 1330 / output 955 / total 2285
- B 组累计 tokens：input 2256 / output 1003 / total 3259
- C 组累计 tokens：input 99092 / output 2723 / total 101815

## 下一步

- 对每个失败/争议条目人工复核原文，写入 `FAILURES.md` 与 `evidence/failures/F-xxx/`。
- 补跑重复次数（pilot 为每场景 1 次，先验证流程与成本）并做至少一轮改进后的复测。
