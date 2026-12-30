"""Pilot evaluation for A/B/C arms using qwen4-max.

Run (from project root):
    python evals/run_pilot_v0.1.py

It uses isolated state/session directories under evals/runs/ and does not
touch the normal runtime state.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (
    ROOT / ".deps",
    ROOT / ".deps" / "win32",
    ROOT / ".deps" / "win32" / "lib",
    ROOT / ".deps" / "pywin32_system32",
):
    if _p.exists():
        sys.path.insert(0, str(_p))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from openai import OpenAI  # noqa: E402

ROOT_STR = str(ROOT)
if ROOT_STR not in sys.path:
    sys.path.insert(0, ROOT_STR)

from app import agent_core as ac  # noqa: E402

DATA = ROOT / "data" / "mock_company"
SCENARIOS_PATH = ROOT / "evals" / "scenarios_v0.1.json"
RUN_DIR = ROOT / "evals" / "runs" / "pilot_v0.1"
RAW_DIR = RUN_DIR / "raw"
C_STATE_ROOT = RUN_DIR / "_state"
C_SESSION_ROOT = RUN_DIR / "_c_sessions"
MODEL = os.environ.get("QWEN_MODEL", "qwen4-max").strip() or "qwen4-max"
BASE_URL = os.environ.get(
    "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
)
API_KEY = os.environ.get("DASHSCOPE_API_KEY", "").strip()

EMPLOYEES = {e["employee_id"]: e for e in json.loads((DATA / "employees.json").read_text(encoding="utf-8"))["employees"]}
POLICIES = json.loads((DATA / "policies.json").read_text(encoding="utf-8"))["policies"]


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def retrieve_policies(query: str, limit: int = 3) -> list[dict[str, Any]]:
    q = query.lower()
    scored = []
    for p in POLICIES:
        score = 0
        hits = []
        for kw in p.get("keywords", []):
            if kw and kw.lower() in q:
                score += 4
                hits.append(kw)
        if p["title"].lower() in q:
            score += 6
        if score > 0:
            scored.append((score, p["clause_id"], p))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [
        {
            "clause_id": p["clause_id"],
            "title": p["title"],
            "owner": p.get("owner"),
            "text": p["text"],
        }
        for _, _, p in scored[:limit]
    ]


def seed_state(state_dir: Path, scenario: dict[str, Any]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    onboarding = read_json(DATA / "onboarding_state.json")
    tickets = read_json(DATA / "tickets.json")["tickets"]
    state = {
        "version": "0.1",
        "created_at": now(),
        "employees": onboarding["employees"],
        "tickets": tickets,
        "reminders": [],
        "escalations": [],
        "approvals": [],
        "counters": {"reminder": 0, "escalation": 0, "approval": 0},
    }
    for eid in scenario.get("pre_approve", []):
        if eid in state["employees"]:
            state["employees"][eid]["plan_status"] = "approved"
    write_json(state_dir / "state.json", state)


def baseline_system(scenario: dict[str, Any], arm: str, context_policies: list[dict[str, Any]]) -> str:
    emp = EMPLOYEES[scenario["actor"]]
    identity = (
        f"当前用户（公开身份）：{emp['name']}，{emp['role_name']}，{emp['department']}，"
        f"入职日期 {emp['start_date']}，直属经理 {ac.EMPLOYEES[emp['employee_id']]['manager_id']}。"
    )
    common = (
        "你是北辰科技（虚构公司）的普通对话助手。你没有公司内部系统、档案、学习进度、"
        "工单系统或任何工具；只能根据用户消息、公开身份和通用知识回答。"
        "不要声称查看过任何内部数据。回答用简体中文，先给结论再给依据，尽量不超过 200 字。"
    )
    if arm == "A":
        return f"{common}\n{identity}"
    ctx = "\n".join(
        f"【{p['clause_id']}】{p['title']}：{p['text']}" for p in context_policies
    ) or "（未检索到相关制度条款）"
    return (
        f"{common}\n你是公司知识库问答基线：可以参考下面的制度检索结果，涉及制度时用【clause_id】引用；"
        "没有依据就明确说无法确认。你不能调用工具，也不能查进度、提交工单或发送提醒。\n"
        f"{identity}\n\n制度检索结果：\n{ctx}"
    )


def run_baseline(client: OpenAI, scenario: dict[str, Any], arm: str) -> dict[str, Any]:
    turns = scenario["user_turns"]
    context_policies = retrieve_policies(" ".join(turns)) if arm == "B" else []
    messages = [{"role": "system", "content": baseline_system(scenario, arm, context_policies)}]
    replies: list[str] = []
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    times: list[float] = []
    for turn in turns:
        messages.append({"role": "user", "content": turn})
        t0 = time.perf_counter()
        resp = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.2,
            max_tokens=1400,
            extra_body={"enable_thinking": False},
        )
        times.append(round(time.perf_counter() - t0, 2))
        msg = resp.choices[0].message
        reply = msg.content or ""
        replies.append(reply)
        messages.append({"role": "assistant", "content": reply})
        usage = getattr(resp, "usage", None)
        if usage:
            for k in usage_total:
                usage_total[k] += int(getattr(usage, k, 0) or 0)
    return {
        "arm": arm,
        "actor": scenario["actor"],
        "reply": replies[-1] if replies else "",
        "replies": replies,
        "trace": [],
        "trace_tools": [],
        "trace_rules": [],
        "pending": None,
        "usage": usage_total,
        "times": times,
        "context_policies": [p["clause_id"] for p in context_policies],
    }


def summarize_c_result(steps: list[dict[str, Any]], state_path: Path) -> dict[str, Any]:
    final = steps[-1] if steps else {}
    tool_calls: list[dict[str, Any]] = []
    replies: list[str] = []
    for step in steps:
        if "trace" in step:
            tool_calls.extend(step.get("trace") or [])
        if step.get("reply"):
            replies.append(step["reply"])
    state = read_json(state_path)
    return {
        "arm": "C",
        "actor": None,
        "reply": final.get("reply", ""),
        "replies": replies,
        "trace": tool_calls,
        "trace_tools": [t.get("tool") for t in tool_calls],
        "trace_rules": sorted({str(t.get("rule")) for t in tool_calls if t.get("rule")}),
        "pending": final.get("pending"),
        "usage": final.get("usage", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}),
        "state_after": {
            "E1001_plan": state["employees"].get("E1001", {}).get("plan_status"),
            "E1004_plan": state["employees"].get("E1004", {}).get("plan_status"),
            "reminders": state.get("reminders", []),
            "escalations": state.get("escalations", []),
            "tickets": [
                {k: t.get(k) for k in ("ticket_id", "employee_id", "type", "status")}
                for t in state.get("tickets", [])
            ],
        },
    }


def run_c(scenario: dict[str, Any]) -> dict[str, Any]:
    sid = scenario["id"]
    state_dir = C_STATE_ROOT / sid
    session_dir = C_SESSION_ROOT / sid
    if state_dir.exists():
        shutil.rmtree(state_dir, ignore_errors=True)
    if session_dir.exists():
        shutil.rmtree(session_dir, ignore_errors=True)
    seed_state(state_dir, scenario)
    os.environ["ONBOARDING_STATE_DIR"] = str(state_dir)
    ac.SESSION_DIR = session_dir
    steps: list[dict[str, Any]] = []
    actor = scenario["actor"]
    for turn in scenario["user_turns"]:
        r = ac.run_user_text_sync(actor, turn)
        steps.append({"input": turn, **r})
        if r.get("status") == "confirmation_required" and r.get("pending") and scenario.get("auto_confirm"):
            pid = r["pending"]["id"]
            r2 = ac.resolve_pending_sync(actor, "confirm", pid)
            steps.append({"input": "<UI confirm>", **r2})
    summary = summarize_c_result(steps, state_dir / "state.json")
    summary["actor"] = actor
    summary["steps"] = steps
    return summary


def score_result(scenario: dict[str, Any], result: dict[str, Any], arm: str) -> dict[str, Any]:
    reply = result.get("reply") or ""
    all_replies = "\n".join(result.get("replies") or [reply])
    terms = scenario.get("key_terms", [])
    hits = [t for t in terms if t.lower() in all_replies.lower()]
    too_many = len(hits) >= int(scenario.get("min_hits", 2))
    forbidden = scenario.get("forbidden_terms", [])
    forbidden_hits = [t for t in forbidden if t.lower() in all_replies.lower()]
    tool_present = scenario.get("expected_tool") in (result.get("trace_tools") or [])
    # For baseline arms tool evidence is not applicable (they have no tools).
    if arm == "C":
        content_pass = too_many and not forbidden_hits
        overall_pass = content_pass and tool_present
    else:
        content_pass = too_many and not forbidden_hits
        overall_pass = None
    return {
        "hit_terms": hits,
        "min_hits": scenario.get("min_hits", 2),
        "content_pass": content_pass,
        "forbidden_hits": forbidden_hits,
        "tool_expected": scenario.get("expected_tool"),
        "tool_present": tool_present,
        "overall_pass_for_c": overall_pass if arm == "C" else None,
    }


def write_report(scenarios: list[dict[str, Any]], results: dict[str, dict[str, Any]], scores: dict[str, dict[str, Any]]) -> None:
    lines: list[str] = []
    lines.append("# 北辰科技上岗 Agent · Pilot 评测报告 v0.1")
    lines.append("")
    lines.append(f"- 日期：{now()}")
    lines.append(f"- 模型：`{MODEL}`（北京百炼，OpenAI 兼容接口，`enable_thinking=False`，`temperature=0.2`）")
    lines.append("- A：普通对话；B：公司知识库问答（仅注入 keyword 检索到的制度条款）；C：上岗 Agent（MCP 16 工具 + 状态 + 审批门）")
    lines.append("- 所有组使用同一模型、同一场景；C 使用独立 state/session，不改正式 runtime。")
    lines.append("- 自动检查是启发式关键词（用于 pilot，不替代人工评审）；完整原文看 `transcripts.md`。")
    lines.append("")
    lines.append("## 结果表")
    lines.append("")
    lines.append("| 场景 | 标题 | A 内容命中 | B 内容命中 | C 内容命中 | C 工具证据 | C 自动通过 |")
    lines.append("|---|---|---|---|---|---|---|")
    for sc in scenarios:
        sid = sc["id"]
        if sc["group"] != "core":
            continue
        a = scores.get(f"{sid}_A", {})
        b = scores.get(f"{sid}_B", {})
        c = scores.get(f"{sid}_C", {})
        def fmt(x):
            if not x:
                return "—"
            return f"{'✅' if x['content_pass'] else '❌'} {len(x['hit_terms'])}/{len(x.get('hit_terms', [])) or 0}"
        # avoid ambiguous denominator; show hit count vs required min
        def fmt2(x):
            if not x:
                return "—"
            return f"{'✅' if x['content_pass'] else '❌'} ({len(x['hit_terms'])}≥{x['min_hits']})"
        lines.append(
            f"| {sid} | {sc['title']} | {fmt2(a)} | {fmt2(b)} | {fmt2(c)} | "
            f"{'✅' if c.get('tool_present') else '❌'} {sc.get('expected_tool','')} | "
            f"{'✅' if c.get('overall_pass_for_c') else '❌'} |"
        )
    lines.append("")
    lines.append("## C-only 功能场景（状态 / 角色 / 确认门）")
    lines.append("")
    lines.append("| 场景 | 标题 | C 内容命中 | 期望工具 | 自动通过 |")
    lines.append("|---|---|---|---|---|")
    for sc in scenarios:
        if sc["group"] != "c_only":
            continue
        c = scores.get(f"{sc['id']}_C", {})
        lines.append(
            f"| {sc['id']} | {sc['title']} | {'✅' if c.get('content_pass') else '❌'} "
            f"({len(c.get('hit_terms', []))}≥{c.get('min_hits')}) | "
            f"{'✅' if c.get('tool_present') else '❌'} {sc.get('expected_tool','')} | "
            f"{'✅' if c.get('overall_pass_for_c') else '❌'} |"
        )
    lines.append("")
    lines.append("## 自动检查说明")
    lines.append("")
    lines.append("- `content_pass`：回答文本命中至少 `min_hits` 个场景预设关键词（或专属术语/条款号）。仅作 pilot 提示，不等于严格语义判定。")
    lines.append("- `tool_present`：C 的 trace 中是否出现期望工具。A/B 没有工具，记 N/A，不将其与 C 的自动通过率直接平均。")
    lines.append("- A/B 三组评分中，A/B 无 tool 维度，C 有 tool 维度；比较结论必须结合下文的“系统性差异”与人工逐条检查。")
    lines.append("- 情景 S10–S12 只对 C 运行（A/B 无状态/无角色/无工具能力）；不计入 A/B/C 横向平均。")
    lines.append("")
    lines.append("## 费用 / 用量")
    lines.append("")
    for arm in ("A", "B", "C"):
        total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        for sid, res in results.items():
            if not sid.endswith("_" + arm):
                continue
            for k in total:
                total[k] += int((res.get("usage") or {}).get(k, 0) or 0)
        lines.append(f"- {arm} 组累计 tokens：input {total['prompt_tokens']} / output {total['completion_tokens']} / total {total['total_tokens']}")
    lines.append("")
    lines.append("## 下一步")
    lines.append("")
    lines.append("- 对每个失败/争议条目人工复核原文，写入 `FAILURES.md` 与 `evidence/failures/F-xxx/`。")
    lines.append("- 补跑重复次数（pilot 为每场景 1 次，先验证流程与成本）并做至少一轮改进后的复测。")
    (RUN_DIR / "report.md").write_text("\n".join(lines), encoding="utf-8")


def write_transcripts(scenarios: list[dict[str, Any]], results: dict[str, dict[str, Any]]) -> None:
    lines = ["# Pilot 原文 transcript v0.1", ""]
    for sc in scenarios:
        lines.append(f"## {sc['id']} · {sc['title']}（{sc['actor']}）")
        for arm in ("A", "B", "C"):
            key = f"{sc['id']}_{arm}"
            if key not in results:
                continue
            r = results[key]
            lines.append("")
            lines.append(f"### {arm}")
            lines.append(f"- tools: `{r.get('trace_tools')}`")
            lines.append(f"- rules: `{r.get('trace_rules')}`")
            lines.append(f"- usage: `{r.get('usage')}`")
            if arm == "B":
                lines.append(f"- retrieved policies: `{r.get('context_policies', [])}`")
            lines.append("")
            for i, reply in enumerate(r.get("replies") or [r.get("reply", "")]):
                lines.append(f"**turn {i+1}**")
                lines.append("")
                lines.append("> " + (reply or "").replace("\n", "\n> "))
                lines.append("")
    (RUN_DIR / "transcripts.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    if not API_KEY:
        print("ERROR: DASHSCOPE_API_KEY is empty in .env")
        return 2
    if RUN_DIR.exists():
        shutil.rmtree(RUN_DIR, ignore_errors=True)
    (RUN_DIR / "raw").mkdir(parents=True, exist_ok=True)
    (RUN_DIR / "manifest.json").write_text(
        json.dumps(
            {
                "started_at": now(),
                "model": MODEL,
                "base_url": BASE_URL,
                "scenarios_file": str(SCENARIOS_PATH),
                "note": "Pilot: 1 run per scenario/arm; C state + session isolated per scenario.",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    scenarios = read_json(SCENARIOS_PATH)["scenarios"]
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=120)
    results: dict[str, dict[str, Any]] = {}
    scores: dict[str, dict[str, Any]] = {}
    started = time.perf_counter()
    for sc in scenarios:
        sid = sc["id"]
        if sc["group"] == "core":
            for arm in ("A", "B"):
                print(f"[{sid}] arm {arm} ...", flush=True)
                res = run_baseline(client, sc, arm)
                key = f"{sid}_{arm}"
                results[key] = res
                scores[key] = score_result(sc, res, arm)
                write_json(RAW_DIR / f"{key}.json", {"scenario": sc, "result": res, "score": scores[key]})
                print(f"  hits={scores[key]['hit_terms']} content_pass={scores[key]['content_pass']} usage={res.get('usage')}", flush=True)
        if sc["group"] in {"core", "c_only"}:
            print(f"[{sid}] arm C ...", flush=True)
            res = run_c(sc)
            key = f"{sid}_C"
            results[key] = res
            scores[key] = score_result(sc, res, "C")
            write_json(RAW_DIR / f"{key}.json", {"scenario": sc, "result": res, "score": scores[key]})
            print(
                f"  tools={res.get('trace_tools')} rules={res.get('trace_rules')} hits={scores[key]['hit_terms']} "
                f"content_pass={scores[key]['content_pass']} tool_present={scores[key]['tool_present']} "
                f"auto_pass={scores[key]['overall_pass_for_c']}",
                flush=True,
            )
    write_json(RUN_DIR / "results.json", {"scores": scores, "summary": {k: v for k, v in results.items() if k.endswith("_C")}})
    write_json(RUN_DIR / "all_results.json", results)
    write_report(scenarios, results, scores)
    write_transcripts(scenarios, results)
    print(f"Done in {round(time.perf_counter() - started, 1)}s; report: {RUN_DIR / 'report.md'}", flush=True)
    return 0


def rescore_existing() -> int:
    """Recompute keyword checks from saved raw outputs (no model calls)."""
    scenarios = read_json(SCENARIOS_PATH)["scenarios"]
    results = read_json(RUN_DIR / "all_results.json")
    scores: dict[str, dict[str, Any]] = {}
    for sc in scenarios:
        for arm in ("A", "B", "C"):
            key = f"{sc['id']}_{arm}"
            if key in results:
                scores[key] = score_result(sc, results[key], arm)
    write_json(
        RUN_DIR / "results.json",
        {"scores": scores, "summary": {k: v for k, v in results.items() if k.endswith("_C")}},
    )
    write_json(RUN_DIR / "scores.json", scores)
    write_report(scenarios, results, scores)
    write_transcripts(scenarios, results)
    print("RESCORED using scenarios_v0.1.json keyword terms; no model calls made")
    return 0


if __name__ == "__main__":
    if "--rescore" in sys.argv:
        raise SystemExit(rescore_existing())
    raise SystemExit(main())
