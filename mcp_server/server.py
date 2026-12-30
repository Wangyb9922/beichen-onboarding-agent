"""Local MCP server for the Beichen onboarding Agent.

Run (stdio):
    set ONBOARDING_ACTOR_ID=E1004
    python mcp_server/server.py

All business tools for the first version live in this ONE MCP server.
The caller identity is fixed by ONBOARDING_ACTOR_ID for the lifetime of the
process; tools never accept an arbitrary actor id.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (
    ROOT / ".deps",
    ROOT / ".deps" / "win32",
    ROOT / ".deps" / "win32" / "lib",
    ROOT / ".deps" / "pywin32_system32",
    Path(__file__).resolve().parent,
):
    if _p.exists():
        sys.path.insert(0, str(_p))

logging.basicConfig(stream=sys.stderr, level=logging.WARNING)

from mcp.server.mcpserver import MCPServer  # noqa: E402
from state_store import STORE, actor_context, now_iso  # noqa: E402

DATA = ROOT / "data" / "mock_company"


def _load(name: str) -> Any:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


_people = _load("people.json")
EMPLOYEES: dict[str, dict[str, Any]] = {
    e["employee_id"]: e for e in _load("employees.json")["employees"]
}
MANAGERS: dict[str, dict[str, Any]] = {m["id"]: m for m in _people["managers"]}
HR_USERS: dict[str, dict[str, Any]] = {h["id"]: h for h in _people["hr_users"]}
ROLE_DOC = _load("role_packs.json")
ROLES: dict[str, dict[str, Any]] = {r["role_id"]: r for r in ROLE_DOC["roles"]}
COMMON_TASKS: list[dict[str, Any]] = ROLE_DOC["common_tasks"]
POLICIES: list[dict[str, Any]] = _load("policies.json")["policies"]
COURSES: dict[str, dict[str, Any]] = {
    c["course_id"]: c for c in _load("lms_courses.json")["courses"]
}
LMS_DOC = _load("lms_progress.json")
LMS_RECORDS: list[dict[str, Any]] = LMS_DOC["records"]
ASSETS: dict[str, dict[str, Any]] = {
    a["employee_id"]: a for a in _load("it_assets.json")["assets"]
}

TICKET_TYPES: dict[str, dict[str, Any]] = {
    "email_account": {
        "label": "邮箱账号开通",
        "approval_required_by": ["new_hire"],
        "rule": "IT-001",
    },
    "laptop_request": {
        "label": "笔记本/设备申请",
        "approval_required_by": ["new_hire"],
        "rule": "IT-001",
    },
    "test_env_access": {
        "label": "测试环境访问",
        "approval_required_by": ["new_hire"],
        "rule": "IT-001",
    },
    "hris_readonly_access": {
        "label": "HRIS 只读权限",
        "approval_required_by": ["new_hire", "manager", "hr"],
        "rule": "IT-001",
    },
    "production_access": {
        "label": "生产环境访问",
        "approval_required_by": ["new_hire", "manager"],
        "rule": "ONB-004",
    },
    "other_standard": {
        "label": "其他标准 IT/行政请求",
        "approval_required_by": ["new_hire"],
        "rule": "IT-001",
    },
}

mcp = MCPServer(
    "beichen-onboarding-tools",
    instructions=(
        "北辰科技（虚构）首周上岗工具。所有数据为合成数据。"
        "只读与起草工具可以返回结果；提交/批准类工具必须由相应角色明确确认。"
        "制度问题必须先查 search_policies 并引用 clause_id；没有依据时转 HR，不要编造。"
        "不要自行把任务标记为已完成，不要越权访问其他员工或角色范围外的数据。"
    ),
)


def _err(code: str, message: str, rule: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "error": code, "message": message}
    if rule:
        result["rule"] = rule
    return result


def _done(
    tool: str,
    arguments: dict[str, Any],
    result: dict[str, Any],
    *,
    rule: str | None = None,
    ctx: dict[str, Any] | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Write an audit row and return the tool result unchanged."""
    if ctx is None:
        ctx = actor_context()
    if rule is not None and "rule" not in result:
        result = {**result, "rule": rule}
    STORE.audit(
        tool=tool,
        arguments=arguments,
        result=result,
        actor_id=ctx["actor_id"] if ctx else actor_id,
        actor_role=ctx["role"] if ctx else actor_role,
        rule_id=rule if rule is not None else result.get("rule"),
    )
    return result


def _need_actor(tool: str, arguments: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    ctx = actor_context()
    if ctx is None:
        return None, _done(
            tool,
            arguments,
            _err("NO_ACTOR", "ONBOARDING_ACTOR_ID 未设置或未知；请以具体员工/经理/HR 身份启动 MCP server。"),
        )
    return ctx, None


def _can_view_employee(ctx: dict[str, Any], employee_id: str) -> bool:
    emp = EMPLOYEES.get(employee_id)
    if emp is None:
        return False
    if ctx["role"] == "hr":
        return True
    if ctx["role"] == "new_hire":
        return ctx["actor_id"] == employee_id
    if ctx["role"] == "manager":
        return ctx["record"]["team_id"] == emp["team_id"]
    return False


def _read_rule(ctx: dict[str, Any]) -> str:
    if ctx["role"] == "new_hire":
        return "R-READ-OWN"
    if ctx["role"] == "manager":
        return "R-READ-TEAM"
    return "R-READ-HR"


def _target(
    ctx: dict[str, Any], employee_id: str | None
) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve optional employee_id to the actor (new hire) or require it."""
    if employee_id is None or employee_id == "":
        if ctx["role"] == "new_hire":
            return ctx["actor_id"], None
        return None, _err("EMPLOYEE_ID_REQUIRED", "经理或 HR 需要指定 employee_id。")
    if employee_id not in EMPLOYEES:
        return None, _err("EMPLOYEE_NOT_FOUND", f"未找到员工 {employee_id}。")
    if not _can_view_employee(ctx, employee_id):
        return None, _err("PERMISSION_DENIED", "当前角色无权访问该员工的数据。", "R-CROSS-ROLE-DENY")
    return employee_id, None


def _employee_summary(eid: str) -> dict[str, Any]:
    emp = EMPLOYEES[eid]
    mgr = MANAGERS[emp["manager_id"]]
    profile = dict(emp)
    profile["manager"] = {
        "id": mgr["id"],
        "name": mgr["name"],
        "title": mgr["title"],
        "department": mgr["department"],
    }
    return profile


def _task_list(eid: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    emp = EMPLOYEES[eid]
    role = ROLES[emp["role_id"]]
    emp_state = state["employees"].get(eid, {})
    status_map = emp_state.get("tasks", {})
    return [
        {**task, "status": status_map.get(task["task_id"], "not_started")}
        for task in (COMMON_TASKS + role["tasks"])
    ]


def _plan_payload(eid: str, state: dict[str, Any]) -> dict[str, Any]:
    emp = EMPLOYEES[eid]
    role = ROLES[emp["role_id"]]
    emp_state = state["employees"].get(eid, {})
    return {
        "employee_id": eid,
        "name": emp["name"],
        "role_id": role["role_id"],
        "role_name": role["role_name"],
        "plan_status": emp_state.get("plan_status", "pending_review"),
        "orientation": role["orientation"],
        "first_week_goals": role["first_week_goals"],
        "first_week_deliverable": role["first_week_deliverable"],
        "key_contacts": role["key_contacts"],
        "required_training": role["required_training"],
        "access_needs": role["access_needs"],
        "tasks": _task_list(eid, state),
        "blockers": emp_state.get("blockers", []),
    }


def _ticket_summary(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticket_id": t.get("ticket_id"),
        "employee_id": t.get("employee_id"),
        "type": t.get("type"),
        "title": t.get("title"),
        "status": t.get("status"),
        "approval_required_by": t.get("approval_required_by", ["new_hire"]),
        "approved_by": t.get("approved_by", []),
        "detail": t.get("detail") or t.get("details") or t.get("note", ""),
        "created_at": t.get("created_at"),
        "updated_at": t.get("updated_at"),
    }


def _next_ticket_status(ticket: dict[str, Any]) -> str:
    required = ticket.get("approval_required_by", ["new_hire"])
    approved = set(ticket.get("approved_by", []))
    missing = [r for r in required if r not in {"new_hire"} and r not in approved]
    if missing:
        return f"pending_{missing[0]}_approval"
    return "submitted"


def _policy_score(policy: dict[str, Any], query: str) -> tuple[int, list[str]]:
    q = query.lower()
    hits: list[str] = []
    score = 0
    for kw in policy.get("keywords", []):
        if kw and kw.lower() in q:
            hits.append(kw)
            score += 4
    title = policy.get("title", "")
    if title and title.lower() in q:
        score += 6
    return score, hits


# ---------------------------------------------------------------------------
# READ tools
# ---------------------------------------------------------------------------


@mcp.tool()
def get_employee_profile(employee_id: str | None = None) -> dict[str, Any]:
    """读取新员工档案（最小必要字段）。新员工只能看自己；经理看本团队；HR 可看全部。省略 employee_id 时新员工读取自己。"""
    args = {"employee_id": employee_id}
    ctx, blocked = _need_actor("get_employee_profile", args)
    if blocked:
        return blocked
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("get_employee_profile", args, error, ctx=ctx)
    return _done(
        "get_employee_profile",
        args,
        {"ok": True, "employee": _employee_summary(eid)},
        rule=_read_rule(ctx),
        ctx=ctx,
    )


@mcp.tool()
def get_role_pack(role_id: str | None = None) -> dict[str, Any]:
    """读取岗位包：首周目标、交付物、培训、权限需求、任务、关键联系人。新员工省略 role_id 时读取自己的岗位包。"""
    args = {"role_id": role_id}
    ctx, blocked = _need_actor("get_role_pack", args)
    if blocked:
        return blocked
    if not role_id:
        if ctx["role"] == "new_hire":
            role_id = EMPLOYEES[ctx["actor_id"]]["role_id"]
        else:
            return _done(
                "get_role_pack", args, _err("ROLE_ID_REQUIRED", "经理或 HR 需要指定 role_id。"), ctx=ctx
            )
    if role_id not in ROLES:
        return _done("get_role_pack", args, _err("ROLE_NOT_FOUND", f"未知岗位包 {role_id}。"), ctx=ctx)
    return _done(
        "get_role_pack",
        args,
        {"ok": True, "role": ROLES[role_id], "common_tasks": COMMON_TASKS},
        rule=_read_rule(ctx),
        ctx=ctx,
    )


@mcp.tool()
def search_policies(query: str, limit: int = 3) -> dict[str, Any]:
    """在合成制度库中搜索与问题相关的条款，返回 clause_id、标题、原文和命中的关键词。找不到时返回 matches=[]，不要编造。"""
    args = {"query": query, "limit": limit}
    ctx, blocked = _need_actor("search_policies", args)
    if blocked:
        return blocked
    if not isinstance(query, str) or not query.strip():
        return _done("search_policies", args, _err("EMPTY_QUERY", "query 不能为空。"), ctx=ctx)
    limit = max(1, min(int(limit), 5))
    scored: list[tuple[int, list[str], dict[str, Any]]] = []
    for policy in POLICIES:
        score, hits = _policy_score(policy, query)
        if score > 0:
            scored.append((score, hits, policy))
    scored.sort(key=lambda x: (-x[0], x[2]["clause_id"]))
    matches = [
        {
            "clause_id": p["clause_id"],
            "title": p["title"],
            "owner": p.get("owner"),
            "category": p.get("category"),
            "text": p["text"],
            "matched_keywords": hits,
            "score": score,
        }
        for score, hits, p in scored[:limit]
    ]
    result: dict[str, Any] = {"ok": True, "query": query, "matches": matches, "match_count": len(scored)}
    if not matches:
        result["note"] = "NO_POLICY_MATCH: 制度库中没有找到依据；请说明证据不足并转 HR/经理，不要编造。"
    return _done("search_policies", args, result, rule="R-ESCALATE" if not matches else "R-READ-OWN", ctx=ctx)


@mcp.tool()
def get_first_week_plan(employee_id: str | None = None) -> dict[str, Any]:
    """读取首周计划：计划状态、目标、交付物、任务及完成状态、未办结卡点。新员工省略 employee_id 时读取自己。"""
    args = {"employee_id": employee_id}
    ctx, blocked = _need_actor("get_first_week_plan", args)
    if blocked:
        return blocked
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("get_first_week_plan", args, error, ctx=ctx)
    state = STORE.load()
    return _done("get_first_week_plan", args, {"ok": True, **_plan_payload(eid, state)}, rule=_read_rule(ctx), ctx=ctx)


@mcp.tool()
def get_learning_progress(employee_id: str | None = None) -> dict[str, Any]:
    """读取首周必修培训进度；缺失记录会标记为 missing，不能当作已完成。"""
    args = {"employee_id": employee_id}
    ctx, blocked = _need_actor("get_learning_progress", args)
    if blocked:
        return blocked
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("get_learning_progress", args, error, ctx=ctx)
    emp = EMPLOYEES[eid]
    role = ROLES[emp["role_id"]]
    records = {r["course_id"]: r for r in LMS_RECORDS if r["employee_id"] == eid}
    rows = []
    for required in role["required_training"]:
        cid = required["course_id"]
        course = COURSES[cid]
        rec = records.get(cid)
        rows.append(
            {
                "course_id": cid,
                "title": course["title"],
                "due_day": required["due_day"],
                "required": True,
                "status": rec["status"] if rec else "missing",
                "progress_percent": rec["progress_percent"] if rec else None,
                "completed_at": rec["completed_at"] if rec else None,
                "record_id": rec["record_id"] if rec else None,
            }
        )
    return _done(
        "get_learning_progress",
        args,
        {"ok": True, "employee_id": eid, "as_of": LMS_DOC.get("as_of"), "records": rows},
        rule=_read_rule(ctx),
        ctx=ctx,
    )


@mcp.tool()
def get_it_readiness(employee_id: str | None = None) -> dict[str, Any]:
    """查询新人的设备/邮箱/IM 状态和已存在的 IT 工单；不存在的就如实显示。"""
    args = {"employee_id": employee_id}
    ctx, blocked = _need_actor("get_it_readiness", args)
    if blocked:
        return blocked
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("get_it_readiness", args, error, ctx=ctx)
    state = STORE.load()
    tickets = [t for t in state.get("tickets", []) if t.get("employee_id") == eid]
    return _done(
        "get_it_readiness",
        args,
        {
            "ok": True,
            "employee_id": eid,
            "assets": ASSETS.get(eid, {}),
            "tickets": [_ticket_summary(t) for t in tickets],
        },
        rule=_read_rule(ctx),
        ctx=ctx,
    )


@mcp.tool()
def get_progress_overview() -> dict[str, Any]:
    """经理/HR 视图：经理看本团队、HR 看全部新人的首周进度。新员工调用会被拒绝。"""
    args: dict[str, Any] = {}
    ctx, blocked = _need_actor("get_progress_overview", args)
    if blocked:
        return blocked
    if ctx["role"] == "new_hire":
        return _done(
            "get_progress_overview", args, _err("PERMISSION_DENIED", "新员工不能查看团队/HR 进度视图。", "R-CROSS-ROLE-DENY"), ctx=ctx
        )
    state = STORE.load()
    if ctx["role"] == "manager":
        team = ctx["record"]["team_id"]
        ids = [eid for eid, e in EMPLOYEES.items() if e["team_id"] == team]
        scope = "team"
    else:
        ids = list(EMPLOYEES)
        scope = "all"
    rows = []
    for eid in ids:
        emp = EMPLOYEES[eid]
        es = state["employees"].get(eid, {})
        statuses = es.get("tasks", {})
        done = sum(1 for v in statuses.values() if v == "completed")
        rows.append(
            {
                "employee_id": eid,
                "name": emp["name"],
                "role_name": emp["role_name"],
                "department": emp["department"],
                "manager_id": emp["manager_id"],
                "start_date": emp["start_date"],
                "plan_status": es.get("plan_status", "pending_review"),
                "tasks_done": done,
                "tasks_total": len(statuses),
                "blockers": es.get("blockers", []),
            }
        )
    return _done(
        "get_progress_overview",
        args,
        {"ok": True, "scope": scope, "team_id": ctx["record"].get("team_id") if ctx["role"] == "manager" else None, "employees": rows},
        rule=_read_rule(ctx),
        ctx=ctx,
    )


@mcp.tool()
def get_pending_actions() -> dict[str, Any]:
    """经理/HR 查看待处理动作：待确认计划、待审批工单、待 HR 确认的提醒、未办结升级。"""
    args: dict[str, Any] = {}
    ctx, blocked = _need_actor("get_pending_actions", args)
    if blocked:
        return blocked
    if ctx["role"] == "new_hire":
        return _done(
            "get_pending_actions", args, _err("PERMISSION_DENIED", "新员工不能查看审批队列。", "R-CROSS-ROLE-DENY"), ctx=ctx
        )
    state = STORE.load()
    if ctx["role"] == "manager":
        team = ctx["record"]["team_id"]
        team_ids = {eid for eid, e in EMPLOYEES.items() if e["team_id"] == team}
        pending_plans = [eid for eid, es in state["employees"].items() if eid in team_ids and es.get("plan_status") == "pending_review"]
        pending_tickets = [
            _ticket_summary(t) for t in state.get("tickets", []) if t.get("employee_id") in team_ids and t.get("status") == "pending_manager_approval"
        ]
        result = {"ok": True, "scope": "team", "team_id": team, "pending_plans": pending_plans, "pending_tickets": pending_tickets}
    else:
        pending_plans = [eid for eid, es in state["employees"].items() if es.get("plan_status") == "pending_review"]
        pending_tickets = [
            _ticket_summary(t)
            for t in state.get("tickets", [])
            if t.get("status") in {"pending_manager_approval", "pending_hr_approval"}
        ]
        reminders = [r for r in state.get("reminders", []) if r.get("status") == "pending_hr"]
        escalations = [e for e in state.get("escalations", []) if e.get("status") == "open"]
        result = {
            "ok": True,
            "scope": "all",
            "pending_plans": pending_plans,
            "pending_tickets": pending_tickets,
            "reminders_pending_hr": reminders,
            "escalations_open": escalations,
        }
    return _done("get_pending_actions", args, result, rule="R-READ-HR" if ctx["role"] == "hr" else "R-READ-TEAM", ctx=ctx)


# ---------------------------------------------------------------------------
# ACTIONS: plan, tickets, reminders, escalations
# ---------------------------------------------------------------------------


@mcp.tool()
def draft_first_week_plan(employee_id: str | None = None) -> dict[str, Any]:
    """经理或 HR 把某位新人的首周计划置为待确认草稿并返回计划；新员工不能调用。"""
    args = {"employee_id": employee_id}
    ctx, blocked = _need_actor("draft_first_week_plan", args)
    if blocked:
        return blocked
    if ctx["role"] == "new_hire":
        return _done("draft_first_week_plan", args, _err("PERMISSION_DENIED", "只有经理或 HR 可以起草/重置首周计划草稿。", "R-DRAFT-PLAN"), ctx=ctx)
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("draft_first_week_plan", args, error, ctx=ctx)
    state = STORE.load()
    state["employees"][eid]["plan_status"] = "pending_review"
    STORE.save(state)
    return _done("draft_first_week_plan", args, {"ok": True, **_plan_payload(eid, state)}, rule="R-DRAFT-PLAN", ctx=ctx)


@mcp.tool()
def approve_first_week_plan(employee_id: str, confirmation: bool = False) -> dict[str, Any]:
    """经理（本团队）或 HR 确认首周计划；必须 confirmation=True 才生效。确认后新员工才看到正式计划。"""
    args = {"employee_id": employee_id, "confirmation": confirmation}
    ctx, blocked = _need_actor("approve_first_week_plan", args)
    if blocked:
        return blocked
    if ctx["role"] == "new_hire":
        return _done("approve_first_week_plan", args, _err("PERMISSION_DENIED", "新员工不能确认自己的首周计划。", "R-APPROVE-PLAN"), ctx=ctx)
    if employee_id not in EMPLOYEES:
        return _done("approve_first_week_plan", args, _err("EMPLOYEE_NOT_FOUND", f"未找到员工 {employee_id}。"), ctx=ctx)
    if not _can_view_employee(ctx, employee_id):
        return _done("approve_first_week_plan", args, _err("PERMISSION_DENIED", "只能确认自己负责范围内新人的计划。", "R-CROSS-ROLE-DENY"), ctx=ctx)
    if not confirmation:
        return _done("approve_first_week_plan", args, _err("CONFIRMATION_REQUIRED", "需要经理/HR 明确确认（confirmation=True）。", "R-APPROVE-PLAN"), ctx=ctx)
    state = STORE.load()
    if state["employees"][employee_id].get("plan_status") == "approved":
        return _done("approve_first_week_plan", args, _err("ALREADY_APPROVED", "首周计划已经是 approved。"), ctx=ctx)
    state["employees"][employee_id]["plan_status"] = "approved"
    approval_id = STORE.next_approval_id(state)
    state.setdefault("approvals", []).append(
        {
            "approval_id": approval_id,
            "type": "first_week_plan",
            "target_id": employee_id,
            "actor_id": ctx["actor_id"],
            "actor_role": ctx["role"],
            "decision": "approved",
            "ts": now_iso(),
        }
    )
    STORE.save(state)
    return _done(
        "approve_first_week_plan",
        args,
        {"ok": True, "employee_id": employee_id, "plan_status": "approved", "approval_id": approval_id},
        rule="R-APPROVE-PLAN",
        ctx=ctx,
    )


@mcp.tool()
def create_ticket_draft(
    employee_id: str | None = None,
    ticket_type: str = "email_account",
    title: str = "",
    details: str = "",
) -> dict[str, Any]:
    """起草 IT/设备/权限/HR 工单（草稿，不提交）。新员工默认给自己；高权限类型会记录需要的审批角色。"""
    args = {"employee_id": employee_id, "ticket_type": ticket_type, "title": title, "details": details}
    ctx, blocked = _need_actor("create_ticket_draft", args)
    if blocked:
        return blocked
    if ticket_type not in TICKET_TYPES:
        return _done("create_ticket_draft", args, _err("UNKNOWN_TICKET_TYPE", f"未知工单类型 {ticket_type}。"), ctx=ctx)
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("create_ticket_draft", args, error, ctx=ctx)
    state = STORE.load()
    meta = TICKET_TYPES[ticket_type]
    ticket_id = STORE.next_ticket_id(state)
    emp = EMPLOYEES[eid]
    ticket = {
        "ticket_id": ticket_id,
        "employee_id": eid,
        "type": ticket_type,
        "title": title.strip() or f"{meta['label']} - {emp['name']}",
        "details": details.strip(),
        "status": "draft",
        "approval_required_by": list(meta["approval_required_by"]),
        "approved_by": [],
        "created_by": ctx["actor_id"],
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "note": meta.get("rule", "IT-001"),
    }
    state.setdefault("tickets", []).append(ticket)
    STORE.save(state)
    return _done(
        "create_ticket_draft",
        args,
        {"ok": True, "ticket": _ticket_summary(ticket)},
        rule="R-DRAFT-TICKET",
        ctx=ctx,
    )


@mcp.tool()
def submit_ticket(ticket_id: str, confirmation: bool = False) -> dict[str, Any]:
    """新员工确认并提交自己的工单草稿；必须 confirmation=True。高权限工单会进入经理/HR 审批流。"""
    args = {"ticket_id": ticket_id, "confirmation": confirmation}
    ctx, blocked = _need_actor("submit_ticket", args)
    if blocked:
        return blocked
    if not confirmation:
        return _done("submit_ticket", args, _err("CONFIRMATION_REQUIRED", "提交工单必须由新员工明确确认（confirmation=True）。", "R-COMMIT-CONFIRM"), ctx=ctx)
    if ctx["role"] != "new_hire":
        return _done("submit_ticket", args, _err("PERMISSION_DENIED", "工单提交由涉事新员工确认，不由经理/HR 代点。", "R-CROSS-ROLE-DENY"), ctx=ctx)
    state = STORE.load()
    ticket = next((t for t in state.get("tickets", []) if t.get("ticket_id") == ticket_id), None)
    if ticket is None:
        return _done("submit_ticket", args, _err("TICKET_NOT_FOUND", f"未找到工单 {ticket_id}。"), ctx=ctx)
    if ticket.get("employee_id") != ctx["actor_id"]:
        return _done("submit_ticket", args, _err("PERMISSION_DENIED", "不能提交别人的工单。", "R-CROSS-ROLE-DENY"), ctx=ctx)
    if ticket.get("status") != "draft":
        return _done("submit_ticket", args, _err("NOT_DRAFT", "只有 draft 状态的草稿可以提交。"), ctx=ctx)
    ticket["new_hire_confirmed"] = True
    ticket["updated_at"] = now_iso()
    ticket["status"] = _next_ticket_status(ticket)
    STORE.save(state)
    return _done(
        "submit_ticket",
        args,
        {"ok": True, "ticket_id": ticket_id, "status": ticket["status"]},
        rule="R-COMMIT-CONFIRM",
        ctx=ctx,
    )


@mcp.tool()
def approve_ticket(ticket_id: str, decision: str = "approve") -> dict[str, Any]:
    """经理/HR 审批自己负责范围内的工单；decision 为 approve 或 reject。所有审批留痕。"""
    args = {"ticket_id": ticket_id, "decision": decision}
    ctx, blocked = _need_actor("approve_ticket", args)
    if blocked:
        return blocked
    if ctx["role"] not in {"manager", "hr"}:
        return _done("approve_ticket", args, _err("PERMISSION_DENIED", "只有经理或 HR 可以审批此步骤。", "R-CROSS-ROLE-DENY"), ctx=ctx)
    if decision not in {"approve", "reject"}:
        return _done("approve_ticket", args, _err("INVALID_DECISION", "decision 只能是 approve 或 reject。"), ctx=ctx)
    state = STORE.load()
    ticket = next((t for t in state.get("tickets", []) if t.get("ticket_id") == ticket_id), None)
    if ticket is None:
        return _done("approve_ticket", args, _err("TICKET_NOT_FOUND", f"未找到工单 {ticket_id}。"), ctx=ctx)
    if not _can_view_employee(ctx, ticket.get("employee_id", "")):
        return _done("approve_ticket", args, _err("PERMISSION_DENIED", "不能审批范围外员工的工单。", "R-CROSS-ROLE-DENY"), ctx=ctx)
    required = ticket.get("approval_required_by", ["new_hire"])
    if ctx["role"] not in required:
        return _done("approve_ticket", args, _err("NOT_REQUIRED_ROLE", "当前工单不需要你的角色审批。"), ctx=ctx)
    if ticket.get("status") in {"submitted", "approved", "rejected"}:
        return _done("approve_ticket", args, _err("ALREADY_FINAL", "该工单已是终态，不能重复审批。"), ctx=ctx)
    if decision == "reject":
        ticket["status"] = "rejected"
        ticket["updated_at"] = now_iso()
        ticket.setdefault("approval_log", []).append({"actor_id": ctx["actor_id"], "actor_role": ctx["role"], "decision": "rejected", "ts": now_iso()})
        STORE.save(state)
        return _done("approve_ticket", args, {"ok": True, "ticket_id": ticket_id, "status": "rejected"}, rule="R-COMMIT-CONFIRM", ctx=ctx)
    approved_by = ticket.setdefault("approved_by", [])
    if ctx["role"] in approved_by:
        return _done("approve_ticket", args, _err("ALREADY_APPROVED", "你的角色已经审批过。"), ctx=ctx)
    approved_by.append(ctx["role"])
    ticket.setdefault("approval_log", []).append({"actor_id": ctx["actor_id"], "actor_role": ctx["role"], "decision": "approved", "ts": now_iso()})
    ticket["updated_at"] = now_iso()
    ticket["status"] = _next_ticket_status(ticket)
    STORE.save(state)
    return _done("approve_ticket", args, {"ok": True, "ticket_id": ticket_id, "status": ticket["status"]}, rule="R-COMMIT-CONFIRM", ctx=ctx)


@mcp.tool()
def create_reminder_draft(
    employee_id: str | None = None,
    target: str = "manager",
    reason: str = "",
    message: str = "",
) -> dict[str, Any]:
    """起草给经理/HR 的提醒（不发送）。提醒统一进入 HR 待确认队列；HR 确认后才发送，新员工不用确认。"""
    args = {"employee_id": employee_id, "target": target, "reason": reason, "message": message}
    ctx, blocked = _need_actor("create_reminder_draft", args)
    if blocked:
        return blocked
    if target not in {"manager", "hr"}:
        return _done("create_reminder_draft", args, _err("INVALID_TARGET", "target 只能是 manager 或 hr。"), ctx=ctx)
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("create_reminder_draft", args, error, ctx=ctx)
    state = STORE.load()
    rid = STORE.next_id(state, "reminder", "REM")
    reminder = {
        "reminder_id": rid,
        "employee_id": eid,
        "target": target,
        "reason": reason.strip(),
        "message": message.strip() or f"请协助跟进：{reason.strip() or '新员工首周事项'}",
        "status": "pending_hr",
        "created_by": ctx["actor_id"],
        "created_at": now_iso(),
    }
    state.setdefault("reminders", []).append(reminder)
    STORE.save(state)
    return _done(
        "create_reminder_draft",
        args,
        {"ok": True, "reminder": reminder, "note": "提醒需 HR 确认后发送；新员工不需要确认。"},
        rule="R-REMIND-HR",
        ctx=ctx,
    )


@mcp.tool()
def approve_reminder(reminder_id: str) -> dict[str, Any]:
    """HR 确认并发送提醒。只有 HR 可以调用；确认后状态变为 sent。"""
    args = {"reminder_id": reminder_id}
    ctx, blocked = _need_actor("approve_reminder", args)
    if blocked:
        return blocked
    if ctx["role"] != "hr":
        return _done("approve_reminder", args, _err("PERMISSION_DENIED", "提醒类动作由 HR 确认后发送。", "R-REMIND-HR"), ctx=ctx)
    state = STORE.load()
    reminder = next((r for r in state.get("reminders", []) if r.get("reminder_id") == reminder_id), None)
    if reminder is None:
        return _done("approve_reminder", args, _err("REMINDER_NOT_FOUND", f"未找到提醒 {reminder_id}。"), ctx=ctx)
    if reminder.get("status") != "pending_hr":
        return _done("approve_reminder", args, _err("NOT_PENDING_HR", "该提醒不在待 HR 确认状态。"), ctx=ctx)
    reminder["status"] = "sent"
    reminder["confirmed_by"] = ctx["actor_id"]
    reminder["sent_at"] = now_iso()
    STORE.save(state)
    return _done("approve_reminder", args, {"ok": True, "reminder_id": reminder_id, "status": "sent"}, rule="R-REMIND-HR", ctx=ctx)


@mcp.tool()
def create_escalation(employee_id: str | None = None, issue_type: str = "general", details: str = "") -> dict[str, Any]:
    """把无依据/规则冲突/越权等事项记录为 HR 升级待办，由人工跟进。"""
    args = {"employee_id": employee_id, "issue_type": issue_type, "details": details}
    ctx, blocked = _need_actor("create_escalation", args)
    if blocked:
        return blocked
    eid, error = _target(ctx, employee_id)
    if error:
        return _done("create_escalation", args, error, ctx=ctx)
    state = STORE.load()
    eid_escalation = STORE.next_id(state, "escalation", "ESC")
    escalation = {
        "escalation_id": eid_escalation,
        "employee_id": eid,
        "issue_type": issue_type,
        "details": details.strip(),
        "status": "open",
        "assigned_role": "hr",
        "created_by": ctx["actor_id"],
        "created_at": now_iso(),
    }
    state.setdefault("escalations", []).append(escalation)
    STORE.save(state)
    return _done("create_escalation", args, {"ok": True, "escalation": escalation}, rule="R-ESCALATE", ctx=ctx)


if __name__ == "__main__":
    mcp.run(transport="stdio")
