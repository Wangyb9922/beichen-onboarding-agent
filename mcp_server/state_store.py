"""Persistent local state for the onboarding MCP server.

The seed files under data/mock_company remain unchanged. The first server
call copies the seed onboarding/ticket state into runtime/state.json; all
drafts, approvals and reminder/escalation records live there afterwards.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "mock_company"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class StateStore:
    def __init__(self, state_dir: str | Path | None = None):
        chosen = state_dir or os.environ.get("ONBOARDING_STATE_DIR")
        self.dir = Path(chosen) if chosen else ROOT / "runtime"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "state.json"
        self.audit_path = self.dir / "audit.jsonl"
        if not self.path.exists():
            self._bootstrap()

    def _bootstrap(self) -> None:
        onboarding = _read_json(DATA_DIR / "onboarding_state.json")
        tickets = _read_json(DATA_DIR / "tickets.json")["tickets"]
        state = {
            "version": "0.1",
            "created_at": now_iso(),
            "employees": onboarding["employees"],
            "tickets": tickets,
            "reminders": [],
            "escalations": [],
            "approvals": [],
            "counters": {"reminder": 0, "escalation": 0, "approval": 0},
        }
        self.save(state)

    def reset(self) -> None:
        if self.path.exists():
            self.path.unlink()
        self._bootstrap()

    def load(self) -> dict[str, Any]:
        return _read_json(self.path)

    def save(self, state: dict[str, Any]) -> None:
        temp = self.path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def audit(
        self,
        *,
        tool: str,
        arguments: dict[str, Any],
        result: dict[str, Any],
        actor_id: str | None,
        actor_role: str | None,
        rule_id: str | None = None,
    ) -> None:
        summary = {
            k: result.get(k)
            for k in (
                "ok",
                "error",
                "rule",
                "employee_id",
                "ticket_id",
                "reminder_id",
                "escalation_id",
                "plan_status",
                "status",
            )
            if k in result
        }
        rec = {
            "ts": now_iso(),
            "actor_id": actor_id,
            "actor_role": actor_role,
            "tool": tool,
            "arguments": arguments,
            "rule_id": rule_id if rule_id is not None else result.get("rule"),
            "result": summary,
        }
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def next_id(self, state: dict[str, Any], kind: str, prefix: str) -> str:
        counters = state.setdefault("counters", {})
        counters[kind] = int(counters.get(kind, 0)) + 1
        return f"{prefix}-{counters[kind]:04d}"

    def next_approval_id(self, state: dict[str, Any]) -> str:
        return self.next_id(state, "approval", "APR")

    def next_ticket_id(self, state: dict[str, Any]) -> str:
        nums: list[int] = []
        for t in state.get("tickets", []):
            tid = str(t.get("ticket_id", ""))
            if tid.startswith("TKT-") and tid[4:].isdigit():
                nums.append(int(tid[4:]))
        return f"TKT-{max(nums, default=2000) + 1}"


STORE = StateStore()


def actor_context() -> dict[str, Any] | None:
    """Resolve the current actor from ONBOARDING_ACTOR_ID.

    The actor is a fixed process-level identity set by the client/harness when
    starting the MCP server process. Tools never accept a free-form actor id.
    """
    actor_id = os.environ.get("ONBOARDING_ACTOR_ID", "").strip()
    if not actor_id:
        return None
    employees = _read_json(DATA_DIR / "employees.json")["employees"]
    people = _read_json(DATA_DIR / "people.json")
    for emp in employees:
        if emp["employee_id"] == actor_id:
            return {"actor_id": actor_id, "role": "new_hire", "record": emp}
    for mgr in people["managers"]:
        if mgr["id"] == actor_id:
            return {"actor_id": actor_id, "role": "manager", "record": mgr}
    for hr in people["hr_users"]:
        if hr["id"] == actor_id:
            return {"actor_id": actor_id, "role": "hr", "record": hr}
    return None

