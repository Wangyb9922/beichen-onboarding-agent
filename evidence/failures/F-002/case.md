# F-002 · S04 C：只给草稿，没有直接进入 UI 确认门

- 场景：S04，E1001 的邮箱尚未就绪。
- 预期：读 IT 状态 → 起草邮箱工单 → 因为用户已明确要求办理，直接调用 `submit_ticket`，由 UI 弹确认卡片。
- 实际（修复前）：`get_it_readiness` → `create_ticket_draft` → 模型以文字要求用户先回复确认，没有调用 `submit_ticket`；多一轮文字确认，未进入确认门。
- 类型：交互 / Harness 指引问题（不是数据越权，也不是错误答案）。
- 根因假设：system prompt 只写了“工具会弹确认”，没写“用户已要求办理时，起草后直接调用提交工具，不要先用文字等用户回复确认”。
- 修复：在 `app/agent_core.py` 的 system prompt 规则 4 加入上述指引；用同一 S04 场景单独复测。
- 修复后：先 `confirmation_required(submit_ticket)`，再确认 → `ok`；trace 为 `get_it_readiness` → `create_ticket_draft` → `submit_ticket`；工单 TKT-2005 状态 `submitted`。
- 证据：`before_trace.json`、`after_trace.json`、`before_reply.txt`、`after_reply.txt`；原文件在 `evals/runs/pilot_v0.1/raw/S04_C.json` 与 `recheck_S04_C_after_prompt_fix.json`。
- 状态：fixed / verified（只复测 S04；未重跑全部 pilot）。

## 评审说明

模型在提交前先用文字请求用户回复“确认”，使页面确认卡片没有进入实际流程。将“用户已明确要求办理 → 直接调用提交工具 → 由页面做人工确认”加入 Harness 指引后，复测进入 `confirmation_required`，确认后才完成提交。
