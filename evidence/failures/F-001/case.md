# F-001 · 评测规则误判（S02 C）

- 场景：S02 正常首周 · 产品经理（B 端方向），E1002
- 失败/问题现象：自动关键词检查显示 `content_pass=False`（命中 1 个，要求 ≥2）。
- 人工复核：回答实际给出 C001、C201、ACC-PM-DATA（产品数据看板只读权限）、产品主线/产品数据看板等与 PM 岗位相关的首周任务；内容是正确的，只是关键词表漏掉这些合法术语。
- 根因：评测规则（关键词白名单）不完整，不是模型回答错误。
- 修复：往 `scenarios_v0.1.json` 的 S02 `key_terms` 增加 `C001`、`ACC-PM-DATA`、`产品数据看板`、`产品主线`；运行 `run_pilot_v0_1.py --rescore`，只重算评分，不重跑模型、不改原始回答。
- 修复后：命中 5 个词，`content_pass=True`，`tool_present=True`（get_first_week_plan），S02 C 自动通过。
- 证据：`score_before.json` / `score_after.json` / `original_reply.txt`；原始结果在 `evals/runs/pilot_v0.1/raw/S02_C.json`。
- 状态：fixed（评分修正）。

## 保留说明

评测规则本身出现误判的典型案例：如果没有人工复核，C 组会被错误地记为岗位个性化失败。保留修正前后的评分和原始回答，便于检查评测口径。
