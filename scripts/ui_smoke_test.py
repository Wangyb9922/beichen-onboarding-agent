"""Flask UI/API smoke test using the Flask test client."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "runtime" / "_ui_smoke_state"
SESS = ROOT / "runtime" / "_ui_smoke_sessions"
os.environ["ONBOARDING_STATE_DIR"] = str(STATE)
os.environ["ONBOARDING_APP_SESSIONS_DIR"] = str(SESS)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
for p in (ROOT, ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if p.exists():
        sys.path.insert(0, str(p))

for p in (STATE, SESS):
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)

from app.server import app  # noqa: E402


def main() -> int:
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 200 and "北辰科技".encode("utf-8") in r.data, r.status_code
    print("GET / OK", len(r.data))

    r = c.get("/api/ui?actor=E1004")
    j = r.get_json()
    assert j["ok"] and j["actor"]["id"] == "E1004", j
    st = j["state"]
    assert st["employee"]["ok"] and st["plan"]["ok"]
    assert j["pending"] is None
    print("UI state E1004 OK:", st["plan"]["plan_status"], "tasks", len(st["plan"]["tasks"]))

    r = c.get("/api/ui?actor=H001")
    j = r.get_json()
    assert j["ok"] and j["actor"]["type"] == "hr"
    assert "pending_actions" in j["state"] and j["state"]["overview"]["ok"]
    print("UI state H001 OK, pending plans:", j["state"]["pending_actions"].get("pending_plans"))

    # Real LLM call via the Flask chat endpoint: HR asks to approve E1001's plan.
    r = c.post("/api/chat", json={"actor_id": "H001", "message": "请帮我确认 E1001 的首周计划"})
    j = r.get_json()
    assert r.status_code == 200 and j["ok"], j
    res = j["result"]
    print("chat status:", res.get("status"), "pending:", bool(res.get("pending")))
    if res.get("pending"):
        r = c.post("/api/confirm", json={"actor_id": "H001", "pending_id": res["pending"]["id"]})
        j = r.get_json()
        assert r.status_code == 200 and j["ok"], j
        print("confirm result:", j["result"].get("status"))

    # Check that the persisted state now shows E1001 approved for the manager view.
    r = c.get("/api/ui?actor=M001")
    j = r.get_json()
    assert j["ok"]
    e1001 = next(e for e in j["state"]["overview"]["employees"] if e["employee_id"] == "E1001")
    print("E1001 after UI chat/confirm:", e1001["plan_status"])
    assert e1001["plan_status"] == "approved"

    # Refresh twice to confirm persisted state survives page reload.
    r = c.get("/api/ui?actor=E1004")
    j2 = r.get_json()
    assert j2["state"]["plan"]["plan_status"] == "approved"
    print("UI SMOKE TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

