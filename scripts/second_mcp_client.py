"""Stage 6: prove the SAME MCP server is usable by a second, independent client.

This script is deliberately NOT the Flask Agent: it uses a fresh official MCP
Python SDK client + stdio to list tools and call read-only tools as HR H001.
It writes a machine-readable log under evidence/second_client/.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "second_client"
STATE = ROOT / "runtime" / "_second_client_state"
SERVER = ROOT / "mcp_server" / "server.py"

for _p in (ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if _p.exists():
        sys.path.insert(0, str(_p))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from mcp import Client, StdioServerParameters  # noqa: E402


def parse_result(result):
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict) and structured:
        return structured
    text = "\n".join(getattr(c, "text", "") or "" for c in (result.content or []))
    try:
        return json.loads(text)
    except Exception:
        return {"ok": not bool(getattr(result, "is_error", False)), "text": text}


async def run() -> int:
    if STATE.exists():
        shutil.rmtree(STATE, ignore_errors=True)
    env = os.environ.copy()
    env["ONBOARDING_ACTOR_ID"] = "H001"
    env["ONBOARDING_STATE_DIR"] = str(STATE)
    env["PYTHONUTF8"] = "1"

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER)],
        env=env,
        cwd=str(ROOT),
        encoding="utf-8",
        encoding_error_handler="replace",
    )
    record = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "client": "official MCP Python SDK Client (separate script, not Flask Agent)",
        "server": str(SERVER),
        "actor": "H001 (HRBP)",
        "transport": "stdio",
    }
    async with Client(params, read_timeout_seconds=60) as client:
        tools_result = await client.list_tools()
        tools = list(getattr(tools_result, "tools", tools_result))
        record["tool_count"] = len(tools)
        record["tool_names"] = sorted(t.name for t in tools)

        overview = parse_result(await client.call_tool("get_progress_overview", {}))
        record["get_progress_overview"] = {
            "ok": overview.get("ok"),
            "scope": overview.get("scope"),
            "employees": [
                {"employee_id": e["employee_id"], "name": e["name"], "role_name": e["role_name"], "plan_status": e["plan_status"]}
                for e in overview.get("employees", [])
            ],
        }
        profile = parse_result(await client.call_tool("get_employee_profile", {"employee_id": "E1004"}))
        record["get_employee_profile"] = {
            "ok": profile.get("ok"),
            "employee_id": (profile.get("employee") or {}).get("employee_id"),
            "name": (profile.get("employee") or {}).get("name"),
            "role_name": (profile.get("employee") or {}).get("role_name"),
        }
        policies = parse_result(await client.call_tool("search_policies", {"query": "信息安全必修课能不能跳过"}))
        record["search_policies"] = {
            "ok": policies.get("ok"),
            "matches": [m.get("clause_id") for m in policies.get("matches", [])],
        }
        pending = parse_result(await client.call_tool("get_pending_actions", {}))
        record["get_pending_actions"] = {
            "ok": pending.get("ok"),
            "pending_plans": pending.get("pending_plans"),
            "pending_ticket_count": len(pending.get("pending_tickets", [])),
        }
    # Check that our "second client" call was recorded in the separate state's audit log.
    audit = STATE / "audit.jsonl"
    record["audit_file"] = str(audit)
    record["audit_lines"] = len(audit.read_text(encoding="utf-8").splitlines()) if audit.exists() else 0
    record["ok"] = bool(
        record.get("tool_count") == 16
        and record["get_progress_overview"]["ok"]
        and record["get_employee_profile"]["ok"]
        and record["search_policies"]["ok"]
    )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "second_client_log.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0 if record["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
