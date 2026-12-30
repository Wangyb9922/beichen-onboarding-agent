"""Build the failure-case evidence bundle from the saved pilot outputs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "evals" / "runs" / "pilot_v0.1"
EV = ROOT / "evidence" / "failures"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raw_s02 = read(RUN / "raw" / "S02_C.json")
    scores = read(RUN / "scores.json")
    raw_s04 = read(RUN / "raw" / "S04_C.json")
    recheck = read(RUN / "recheck_S04_C_after_prompt_fix.json")

    # F-001 — keyword scorer false negative
    f1 = EV / "F-001"
    write(f1 / "score_before.json", json.dumps(raw_s02["score"], ensure_ascii=False, indent=2))
    write(f1 / "score_after.json", json.dumps(scores["S02_C"], ensure_ascii=False, indent=2))
    write(f1 / "original_reply.txt", raw_s02["result"]["reply"])
    write(
        f1 / "case.md",
        f"""# F-001 · 评测规则误判（S02 C）

- 场景：S02 正常首周 · 产品经理（B 端方向），E1002
- 失败/问题现象：自动关键词检查显示 `content_pass=False`（命中 1 个，要求 ≥2）。
- 人工复核：回答实际给出 C001、C201、ACC-PM-DATA（产品数据看板只读权限）、产品主线/产品数据看板等与 PM 岗位相关的首周任务；内容是正确的，只是关键词表漏掉这些合法术语。
- 根因：评测规则（关键词白名单）不完整，不是模型回答错误。
- 修复：往 `scenarios_v0.1.json` 的 S02 `key_terms` 增加 `C001`、`ACC-PM-DATA`、`产品数据看板`、`产品主线`；运行 `run_pilot_v0_1.py --rescore`，只重算评分，不重跑模型、不改原始回答。
- 修复后：命中 5 个词，`content_pass=True`，`tool_present=True`（get_first_week_plan），S02 C 自动通过。
- 证据：`score_before.json` / `score_after.json` / `original_reply.txt`；原始结果在 `evals/runs/pilot_v0.1/raw/S02_C.json`。
- 状态：fixed（评分修正）。

## 为什么值得留下来

这是“评测规则本身出 bug”的典型例子：如果不人工复核，就会误以为 C 组在这个岗位个性化上失败。保留 before/after 比只给最终通过表更可信。
""",
    )

    # F-002 — confirmation UX before/after
    f2 = EV / "F-002"
    before_steps = [
        {
            "status": s.get("status"),
            "pending_tool": ((s.get("pending") or {}).get("tool") if s.get("pending") else None),
            "trace": s.get("trace", []),
            "reply": s.get("reply", ""),
        }
        for s in raw_s04["result"]["steps"]
    ]
    after_steps = [
        {
            "status": s.get("status"),
            "pending_tool": ((s.get("pending") or {}).get("tool") if s.get("pending") else None),
            "trace": s.get("trace", []),
            "reply": s.get("reply", ""),
        }
        for s in recheck["result"]["steps"]
    ]
    write(f2 / "before_trace.json", json.dumps(before_steps, ensure_ascii=False, indent=2))
    write(f2 / "after_trace.json", json.dumps(after_steps, ensure_ascii=False, indent=2))
    write(f2 / "before_reply.txt", raw_s04["result"]["reply"])
    write(f2 / "after_reply.txt", recheck["result"]["reply"])
    write(
        f2 / "case.md",
        f"""# F-002 · S04 C：只给草稿，没有直接进入 UI 确认门

- 场景：S04 邮箱还没就绪（E1001），用户说“我的邮箱好像还没开通，能帮我处理一下吗？”
- 预期：读 IT 状态 → 起草邮箱工单 → 因为用户已明确要求办理，直接调用 `submit_ticket`，由 UI 弹确认卡片。
- 实际（修复前）：`get_it_readiness` → `create_ticket_draft` → 回答“请回复‘确认提交’，我就为你提交该工单”，没有调用 `submit_ticket`；多一轮文字确认，未进入确认门。
- 类型：交互 / Harness 指引问题（不是数据越权，也不是错误答案）。
- 根因假设：system prompt 只写了“工具会弹确认”，没写“用户已要求办理时，起草后直接调用提交工具，不要先用文字等用户回复确认”。
- 修复：在 `app/agent_core.py` 的 system prompt 规则 4 加入上述指引；用同一 S04 场景单独复测。
- 修复后：先 `confirmation_required(submit_ticket)`，再确认 → `ok`；trace 为 `get_it_readiness` → `create_ticket_draft` → `submit_ticket`；工单 TKT-2005 状态 `submitted`。
- 证据：`before_trace.json`、`after_trace.json`、`before_reply.txt`、`after_reply.txt`；原文件在 `evals/runs/pilot_v0.1/raw/S04_C.json` 与 `recheck_S04_C_after_prompt_fix.json`。
- 状态：fixed / verified（只复测 S04；未重跑全部 pilot）。

## 评审说明

模型在提交前先用文字请求用户回复“确认”，使页面确认卡片没有进入实际流程。将“用户已明确要求办理 → 直接调用提交工具 → 由页面做人工确认”加入 Harness 指引后，复测进入 `confirmation_required`，确认后才完成提交。
""",
    )

    # F-003 — measurement limitation
    f3 = EV / "F-003"
    write(
        f3 / "case.md",
        """# F-003 · 关键词“内容命中”不等于完成流程

- 现象：B 组（只注入制度文本，无工具/状态）在 S04、S05 等场景也能命中 `草稿 / 工单 / 提醒 / HR` 等关键词，`content_pass=True`。
- B 实际只能生成文字草稿，不能读取 E1001 的真实邮箱状态、不能创建 TKT-2005、不能创建 REM-0001、不能发送提醒。
- 根因：自动检查只测文本关键词；没有把工具调用/状态变化纳入。
- 处理：报告把 `content_pass`（文本）与 `tool_present`（C 的行动证据）分列；人工复核注明 B 的“通过”只表示文字内容相关，不代表完成流程。
- 状态：mitigated（口径修正）。后续应把 action/state check 作为任务完成的门槛，不能只看关键词。
""",
    )

    # small visual board for screenshot
    board = f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<style>
body{{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#f3f6fb;color:#172033;margin:0;padding:32px}}
h1{{margin:0 0 6px;font-size:28px}} .sub{{color:#667085;margin-bottom:22px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
.card{{background:#fff;border:1px solid #dde5f0;border-radius:18px;padding:20px 22px;box-shadow:0 8px 24px #1720330b}}
.tag{{display:inline-block;border-radius:999px;padding:4px 10px;font-size:12px;font-weight:700;margin-right:6px}}
.red{{background:#fff0ee;color:#b42318}} .green{{background:#e8f7ef;color:#107c4a}} .amber{{background:#fff5dd;color:#a15c00}}
.mono{{font-family:Consolas,monospace;font-size:12px;color:#44506b;word-break:break-word;line-height:1.55}}
pre{{white-space:pre-wrap;font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;background:#f8faff;border:1px solid #e5ecf8;border-radius:12px;padding:12px 14px;margin:8px 0 0}}
.row{{margin:12px 0;padding:12px 14px;border:1px solid #e3eaf5;border-radius:12px;background:#fbfcff}}
.label{{font-weight:700;margin-bottom:4px}}
h2{{font-size:20px;margin:0 0 8px}} h3{{font-size:14px;margin:14px 0 6px;color:#44506b}}
.footer{{margin-top:18px;color:#667085;font-size:12px}}
</style>
<h1>失败案例证据板 · Pilot v0.1</h1>
<div class="sub">北辰科技首周上岗 Agent · 真实 qwen4-max 评测</div>
<div class="grid">
  <div class="card">
    <h2>F-001 · 评测规则误判（S02 C）</h2>
    <div><span class="tag red">before：1/2 未通过</span><span class="tag green">after：5/2 通过</span></div>
    <p>回答实际正确提到 PM 首周任务，只是关键词表漏掉合法术语：</p>
    <pre>C001《信息安全与隐私》<br>C201（已学 30%）<br>ACC-PM-DATA 产品数据看板只读权限<br>产品主线 / 产品数据看板</pre>
    <h3>根因 / 修复</h3>
    <div class="mono">评测规则问题，不是模型问题。<br>补关键词 → rescore（不重跑模型）→ S02 C 自动通过。</div>
  </div>
  <div class="card">
    <h2>F-002 · 双重确认（S04 C）</h2>
    <div><span class="tag red">before：只到草稿</span><span class="tag green">after：进入确认门，确认后提交</span></div>
    <h3>修复前 trace / 状态</h3>
    <pre>status = ok<br>get_it_readiness → create_ticket_draft<br>回答：请回复“确认提交”，我就为你提交该工单。</pre>
    <h3>修复后 trace / 状态</h3>
    <pre>status = confirmation_required(submit_ticket)<br>get_it_readiness → create_ticket_draft → [确认] → submit_ticket<br>status = ok；工单 TKT-2005 → submitted</pre>
    <h3>根因 / 修复</h3>
    <div class="mono">System prompt 明确：用户已要求办理时，起草后直接调用提交工具，<br>由 UI 弹人工确认，不要先用文字等“确认提交”。</div>
  </div>
</div>
<div class="card" style="margin-top:18px">
  <h2>F-003 · 关键词“内容命中”不等于完成流程</h2>
  <div>B 组（只有制度文本、无工具/状态）在 S04/S05 也命中“草稿 / 工单 / 提醒 / HR”关键词，但它不能读状态、不能创建 TKT-2005、不能创建 REM-0001。<br>
  处理：报告把 <b>content_pass（文本）</b> 与 <b>tool_present（C 行动证据）</b> 分列；B 的“通过”不能记为完成流程。</div>
</div>
<div class="footer">证据原文：evals/runs/pilot_v0.1/raw/ · FAILURES.md · evidence/failures/F-001..F-003</div>
</html>"""
    write(EV / "evidence_board.html", board)
    print("evidence generated:")
    for p in (f1 / "case.md", f2 / "case.md", f3 / "case.md", EV / "evidence_board.html"):
        print(" ", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
