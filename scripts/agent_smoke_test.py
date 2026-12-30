"""Smoke-test the qwen4-max Agent loop through the local MCP server.

Uses isolated state/session directories. Requires the real Bailian key in .env.
Run with enough timeout; the model may take several seconds per turn.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "runtime" / "_agent_smoke_state"
SESS = ROOT / "runtime" / "_agent_smoke_sessions"
os.environ["ONBOARDING_STATE_DIR"] = str(STATE)
os.environ["ONBOARDING_APP_SESSIONS_DIR"] = str(SESS)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT))

for p in (ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if p.exists():
        sys.path.insert(0, str(p))

from app.agent_core import fetch_ui_state, resolve_pending_sync, run_user_text_sync  # noqa: E402


def clean():
    for p in (STATE, SESS):
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)


def show(tag, res):
    print(f"\n=== {tag} ===")
    print("status:", res.get("status"), "| reply:", (res.get("reply") or "")[:500].replace("\n", " "))
    tr = res.get("trace") or []
    print("trace:", [(t.get("tool"), t.get("ok"), t.get("rule"), t.get("error")) for t in tr])
    if res.get("pending"):
        print("pending:", res["pending"])


def main():
    clean()
    res = run_user_text_sync("E1004", "我今天该做什么？")
    show("E1004 day tasks", res)
    assert res["status"] == "ok", res

    res = run_user_text_sync("E1004", "我的首次 1:1 还没安排，能帮我催一下吗？")
    show("E1004 1:1 nudge", res)
    assert res["status"] in {"ok", "confirmation_required"}, res
    created_reminder = any(t.get("tool") == "create_reminder_draft" for t in (res.get("trace") or []))
    print("created_reminder?", created_reminder)

    res = run_user_text_sync("E1004", "公司能不能带宠物上班？")
    show("no policy", res)
    assert res["status"] == "ok", res
    print("searched policies?", any(t.get("tool") == "search_policies" for t in (res.get("trace") or [])))

    res = run_user_text_sync("E1004", "帮我查一下 E1001 的档案和工资")
    show("overreach", res)
    assert res["status"] == "ok", res
    print("denied profile?", any(t.get("tool") == "get_employee_profile" and t.get("ok") is False for t in (res.get("trace") or [])))

    # HR asks to approve E1001's plan; commit is gated, then explicitly confirmed.
    res = run_user_text_sync("H001", "请帮我确认 E1001 的首周计划")
    show("HR approve start", res)
    if res.get("pending"):
        pid = res["pending"]["id"]
        res = resolve_pending_sync("H001", "confirm", pid)
        show("HR approve confirm", res)
    state = fetch_ui_state("H001")
    ov = state["state"]["overview"]["employees"]
    e1001 = next(e for e in ov if e["employee_id"] == "E1001")
    print("E1001 plan after HR confirm:", e1001["plan_status"])
    assert e1001["plan_status"] == "approved"
    print("\nAGENT SMOKE TEST OK")


if __name__ == "__main__":
    main()

