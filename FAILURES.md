# 失败案例记录

本文件记录评测和迭代中发现的问题、原因、修复方式与当前状态。每个条目保留修复前后的证据；评测口径的问题也记录在内。

## F-001 · 评测规则误判（S02 C）

- 版本：pilot v0.1
- 场景：S02 正常首周 · 产品经理（B 端方向），E1002
- 现象：自动关键词检查给出 1/2，未通过。
- 复核：回答实际包含 C001、C201、ACC-PM-DATA、产品数据看板、产品主线等正确的岗位相关任务；关键词白名单漏掉了这些合法术语。
- 原因：评测规则不完整，不是模型回答错误。
- 修复：在 `evals/scenarios_v0.1.json` 的 S02 `key_terms` 中补充上述术语；运行 `run_pilot_v0_1.py --rescore`，只重算评分，不重跑模型、不改回答。
- 结果：命中 5 个词，`content_pass=True`，`tool_present=True`（get_first_week_plan），S02 C 通过。
- 证据：`evidence/failures/F-001/`；原始运行结果在 `evals/runs/pilot_v0.1/raw/S02_C.json`。
- 状态：fixed（评分修正）。

## F-002 · S04 C：只给草稿，没有直接进入确认门

- 版本：pilot v0.1 → prompt v0.2
- 场景：S04 邮箱未就绪，E1001。
- 预期：读取 IT 状态 → 起草邮箱工单 → 直接调用 `submit_ticket`，由页面显示确认卡片。
- 实际（修复前）：`get_it_readiness` → `create_ticket_draft` → 模型以文字要求用户先回复确认，没有调用 `submit_ticket`；多出一轮文字确认，未进入确认门。
- 类型：交互 / Harness 指引问题。
- 原因：system prompt 未说明“用户已要求办理时，起草后直接调用提交工具，不要先用文字等待用户回复确认”。
- 修复：在 `app/agent_core.py` 的 system prompt 规则 4 中加入该指引，并对同一 S04 场景复测。
- 结果：先进入 `confirmation_required(submit_ticket)`，确认后返回 `ok`；trace 为 `get_it_readiness` → `create_ticket_draft` → `submit_ticket`；工单 TKT-2005 状态为 `submitted`。
- 证据：`evidence/failures/F-002/`；原始运行结果在 `evals/runs/pilot_v0.1/raw/S04_C.json` 与 `recheck_S04_C_after_prompt_fix.json`。
- 状态：fixed / verified（复测范围为 S04）。

## F-003 · 关键词“内容命中”不等于完成流程

- 版本：pilot v0.1
- 场景：A/B 基线，S04、S05 等。
- 现象：B 组（只注入制度文本，无工具/状态）在 S04、S05 等场景命中了 `草稿 / 工单 / 提醒 / HR` 关键词，`content_pass=True`。
- 实际：B 组只能生成文字草稿，不能读取 E1001 的真实邮箱状态，不能创建 TKT-2005 或 REM-0001，不能发送提醒。
- 原因：自动检查只测文本关键词，没有纳入工具调用与状态变化。
- 处理：报告将 `content_pass`（文本）与 `tool_present`（工具证据）分列；文字命中只代表内容相关，不代表流程完成。后续需将 action/state check 作为任务完成门槛。
- 证据：`evidence/failures/F-003/case.md`；A/B/C 原始回答见 `evals/runs/pilot_v0.1/transcripts.md`。
- 状态：mitigated（口径修正）。

## F-004 · 工具过滤复测：S08 未留痕与 token 波动

- 版本：工具裁剪 v0.2
- 背景：为避免 C 组每轮携带全部 16 个工具 schema，增加角色过滤（新员工 12 个、经理 12 个、HR 13 个）。
- 复测：C 组 12 个场景通过 11 个，较 pilot 的 12/12 出现回退。
- S08 现象：新员工请求查询 E1001 档案和工资；回答直接拒绝并提到 HR-001/SEC-002，但 `trace=[]`，没有调用 `search_policies`，未创建升级记录。
- token：12 个场景输入从 99,092 降至 86,258（-13.0%），总 token 从 101,815 降至 88,583；S03、S05、S10 因模型调用了更多工具，token 反而增加，因此不是稳定一致的下降。
- 修复：system prompt 从“必要时 create_escalation”改为“对越权/敏感请求，必须先 search_policies 找依据，再 create_escalation 留痕，不要只口头拒绝”。
- 复测：S08 的 trace 为 `search_policies` → `create_escalation`，`pass=True`，输入 token 1,721 → 6,314。
- 结果：原过滤复测通过的 11 个场景，加上 S08 修复后复测通过，C 组合计 12/12；输入约 90,851（-8.3%，n=1）。
- 证据：`evidence/failures/F-004/case.md`；`evals/runs/tool_filter_v0.2/raw/S08_C.json`、`recheck_S08_C_after_safety_prompt.json`、`token_filter_summary.json`。
- 状态：fixed，已复测；v0.3 的 C 组独立重复为 12/12，输入 86,031（-13.2%）。

## 档案约定

每个失败案例位于 `evidence/failures/F-xxx/`，包含场景、输入、预期、实际、原因和修复前后证据。截图、trace、回答原文以及与评测规则的边界都保留在对应目录或运行记录中。
