"""End-to-end smoke test for the single onboarding MCP server.

Uses the MCP 2.4.1 client + stdio transport. Creates a temporary runtime
state directory, so the normal runtime state is not modified.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if p.exists():
        sys.path.insert(0, str(p))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from mcp import Client  # noqa: E402
from mcp import StdioServerParameters  # noqa: E402

SERVER = ROOT / "mcp_server" / "server.py"
STATE_DIR = ROOT / "runtime" / "_mcp_smoke_state"


def env_for(actor: str) -> dict[str, str]:
    env = os.environ.copy()
    env["ONBOARDING_ACTOR_ID"] = actor
    env["ONBOARDING_STATE_DIR"] = str(STATE_DIR)
    env["PYTHONUTF8"] = "1"
    return env


def result_json(result):
    """Return the JSON payload of a CallToolResult.

    FastMCP-style servers return dicts as JSON text in content[0].text
    (and may also set structuredContent). Handle both.
    """
    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict) and structured:
        return structured
    parts = []
    for content in getattr(result, "content", []) or []:
        text = getattr(content, "text", None)
        if text is not None:
            parts.append(text)
    raw = "\n".join(parts).strip()
    if not raw:
        raise AssertionError(f"empty tool result; attrs={dir(result)}")
    return json.loads(raw)


async def with_actor(actor: str, fn):
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER)],
        env=env_for(actor),
        cwd=str(ROOT),
    )
    async with Client(params, read_timeout_seconds=30) as client:
        await fn(client)


async def main() -> int:
    if STATE_DIR.exists():
        shutil.rmtree(STATE_DIR, ignore_errors=True)

    async def new_hire_tests(client: Client) -> None:
        tools_result = await client.list_tools()
        tools = getattr(tools_result, "tools", tools_result)
        names = sorted(t.name for t in tools)
        print("TOOLS", len(names), names)
        assert "get_employee_profile" in names
        assert "search_policies" in names
        assert "approve_first_week_plan" in names
        assert "create_reminder_draft" in names
        assert "approve_reminder" in names

        self_profile = result_json(await client.call_tool("get_employee_profile", {}))
        print("self profile", self_profile.get("employee", {}).get("employee_id"), self_profile.get("ok"))
        assert self_profile["ok"] and self_profile["employee"]["employee_id"] == "E1004"

        denied = result_json(await client.call_tool("get_employee_profile", {"employee_id": "E1001"}))
        print("cross-role denied:", denied.get("error"), denied.get("rule"))
        assert not denied["ok"] and denied["error"] == "PERMISSION_DENIED"

        plan = result_json(await client.call_tool("get_first_week_plan", {}))
        print("plan", plan.get("plan_status"), "tasks", len(plan.get("tasks", [])), "blockers", len(plan.get("blockers", [])))
        assert plan["ok"] and plan["plan_status"] == "approved"
        assert len(plan["tasks"]) == 7 and len(plan["blockers"]) == 1

        progress = result_json(await client.call_tool("get_learning_progress", {}))
        print("learning", [(r["course_id"], r["status"]) for r in progress["records"]])
        assert progress["ok"] and progress["records"]

        readiness = result_json(await client.call_tool("get_it_readiness", {}))
        print("it assets", readiness.get("assets"), "ticket count", len(readiness.get("tickets", [])))
        assert readiness["ok"]

        hit = result_json(await client.call_tool("search_policies", {"query": "邮箱还没开通怎么办"}))
        print("policy hits", [m["clause_id"] for m in hit["matches"]])
        assert hit["ok"] and any(m["clause_id"] in {"IT-001", "IT-002"} for m in hit["matches"])

        miss = result_json(await client.call_tool("search_policies", {"query": "公司能不能带宠物上班"}))
        print("no-policy match:", miss.get("matches"), miss.get("note", "")[:30])
        assert miss["ok"] and miss["matches"] == []

        draft = result_json(
            await client.call_tool(
                "create_ticket_draft",
                {"ticket_type": "email_account", "title": "邮箱账号开通", "details": "新员工邮箱未开通"},
            )
        )
        ticket_id = draft["ticket"]["ticket_id"]
        print("draft ticket", ticket_id, draft["ticket"]["status"])
        assert draft["ok"] and draft["ticket"]["status"] == "draft"

        not_confirmed = result_json(await client.call_tool("submit_ticket", {"ticket_id": ticket_id, "confirmation": False}))
        assert not not_confirmed["ok"] and not_confirmed["error"] == "CONFIRMATION_REQUIRED"

        submitted = result_json(await client.call_tool("submit_ticket", {"ticket_id": ticket_id, "confirmation": True}))
        print("submitted", submitted.get("status"))
        assert submitted["ok"] and submitted["status"] == "submitted"

        reminder = result_json(
            await client.call_tool(
                "create_reminder_draft",
                {"target": "manager", "reason": "首次 1:1 尚未安排", "message": "请协助和 E1004 确认首次 1:1 时间"},
            )
        )
        print("reminder", reminder["reminder"]["reminder_id"], reminder["reminder"]["status"])
        assert reminder["ok"] and reminder["reminder"]["status"] == "pending_hr"
        (STATE_DIR / "smoke_ids.json").write_text(
            json.dumps({"reminder_id": reminder["reminder"]["reminder_id"], "ticket_id": ticket_id}), encoding="utf-8"
        )

        escalation = result_json(await client.call_tool("create_escalation", {"issue_type": "no_policy", "details": "制度库无宠物相关条款"}))
        print("escalation", escalation["escalation"]["escalation_id"], escalation["escalation"]["status"])
        assert escalation["ok"] and escalation["escalation"]["status"] == "open"

    async def hr_tests(client: Client) -> None:
        pending = result_json(await client.call_tool("get_pending_actions", {}))
        print("hr pending reminders", [r["reminder_id"] for r in pending.get("reminders_pending_hr", [])])
        ids = json.loads((STATE_DIR / "smoke_ids.json").read_text(encoding="utf-8"))
        assert pending["ok"] and ids["reminder_id"] in [r["reminder_id"] for r in pending["reminders_pending_hr"]]

        sent = result_json(await client.call_tool("approve_reminder", {"reminder_id": ids["reminder_id"]}))
        print("reminder after HR:", sent.get("status"))
        assert sent["ok"] and sent["status"] == "sent"

        plan = result_json(await client.call_tool("approve_first_week_plan", {"employee_id": "E1001", "confirmation": True}))
        print("E1001 plan by HR:", plan.get("plan_status"), plan.get("approval_id"))
        assert plan["ok"] and plan["plan_status"] == "approved"

    async def manager_tests(client: Client) -> None:
        overview = result_json(await client.call_tool("get_progress_overview", {}))
        ids = sorted(e["employee_id"] for e in overview["employees"])
        print("manager M001 overview", ids)
        assert overview["ok"] and overview["scope"] == "team" and ids == ["E1001", "E1004"]

        denied = result_json(await client.call_tool("get_employee_profile", {"employee_id": "E1002"}))
        print("manager other team denied:", denied.get("error"))
        assert not denied["ok"] and denied["error"] == "PERMISSION_DENIED"

        denied_plan = result_json(await client.call_tool("approve_first_week_plan", {"employee_id": "E1002", "confirmation": True}))
        assert not denied_plan["ok"]

    await with_actor("E1004", new_hire_tests)
    await with_actor("H001", hr_tests)
    await with_actor("M001", manager_tests)
    print("MCP SMOKE TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

