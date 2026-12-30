"""Validate the synthetic company data and cross references."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "mock_company"


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    role_packs = load("role_packs.json")
    employees = load("employees.json")["employees"]
    people = load("people.json")
    policies = load("policies.json")["policies"]
    courses = load("lms_courses.json")["courses"]
    state = load("onboarding_state.json")["employees"]
    progress = load("lms_progress.json")["records"]

    roles = {r["role_id"]: r for r in role_packs["roles"]}
    manager_ids = {m["id"] for m in people["managers"]}
    hr_ids = {h["id"] for h in people["hr_users"]}
    course_ids = {c["course_id"] for c in courses}
    clause_ids = {p["clause_id"] for p in policies}
    assert len(clause_ids) == len(policies), "duplicate clause_id"
    assert len({c["course_id"] for c in courses}) == len(courses), "duplicate course_id"

    for e in employees:
        eid = e["employee_id"]
        assert e["role_id"] in roles, f"unknown role for {eid}"
        assert e["manager_id"] in manager_ids, f"unknown manager for {eid}"
        role = roles[e["role_id"]]
        for training in role["required_training"]:
            assert training["course_id"] in course_ids, f"unknown course for {eid}"
        for contact in role["key_contacts"]:
            if "person_id" in contact:
                assert contact["person_id"] in manager_ids | hr_ids
        expected = {t["task_id"] for t in role_packs["common_tasks"] + role["tasks"]}
        actual = set(state[eid]["tasks"])
        assert expected == actual, f"task mismatch for {eid}: {expected ^ actual}"
        assert state[eid]["plan_status"] in {"pending_review", "approved"}

    for rec in progress:
        assert rec["employee_id"] in state, "unknown employee in LMS record"
        assert rec["course_id"] in course_ids, "unknown course in LMS record"

    print(
        f"OK: {len(roles)} roles, {len(employees)} employees, "
        f"{len(policies)} policies, {len(courses)} courses, "
        f"{len(progress)} LMS records, {len(state)} onboarding states"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

