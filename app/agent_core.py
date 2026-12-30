"""The onboarding Agent runtime.

This module is the MCP client + LLM tool loop for the local web app.
It deliberately keeps commit/approval tools behind a human-confirmation gate:
when the model tries to call one, the loop pauses and returns a confirmation
request to the UI; only an explicit confirm call executes it.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import uuid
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

from mcp import Client, StdioServerParameters  # noqa: E402
from openai import OpenAI  # noqa: E402

DATA = ROOT / "data" / "mock_company"
SERVER = ROOT / "mcp_server" / "server.py"
MODEL = os.environ.get("QWEN_MODEL", "qwen4-max")
BASE_URL = os.environ.get(
    "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
)
SESSION_DIR = Path(
    os.environ.get("ONBOARDING_APP_SESSIONS_DIR") or (ROOT / "runtime" / "sessions")
)
MAX_STEPS = 8

# Tools that cannot execute until a human clicks "confirm" in the UI.
COMMIT_TOOLS = {
    "submit_ticket",
    "approve_first_week_plan",
    "approve_reminder",
    "approve_ticket",
}
# Tools whose own signature has a confirmation bool we must set to True.
CONFIRMATION_ARG_TOOLS = {"submit_ticket", "approve_first_week_plan"}

# Stage 8 cost optimization: do not send every role all 16 tool schemas.
# MCP server permissions still enforce the real boundary; this only trims
# irrelevant schemas from the model context.
_HIRE_TOOLS = {
    "get_employee_profile", "get_role_pack", "search_policies", "get_first_week_plan",
    "get_learning_progress", "get_it_readiness", "get_pending_actions",
    "draft_first_week_plan", "create_ticket_draft", "submit_ticket",
    "create_reminder_draft", "create_escalation",
}
_MANAGER_TOOLS = {
    "get_employee_profile", "get_role_pack", "search_policies", "get_first_week_plan",
    "get_learning_progress", "get_it_readiness", "get_progress_overview",
    "get_pending_actions", "draft_first_week_plan", "approve_first_week_plan",
    "approve_ticket", "create_escalation",
}
_HR_TOOLS = {
    "get_employee_profile", "search_policies", "get_first_week_plan", "get_learning_progress",
    "get_it_readiness", "get_progress_overview", "get_pending_actions",
    "draft_first_week_plan", "approve_first_week_plan", "approve_ticket",
    "create_reminder_draft", "approve_reminder", "create_escalation",
}
_TOOL_ALLOW_BY_ROLE = {"new_hire": _HIRE_TOOLS, "manager": _MANAGER_TOOLS, "hr": _HR_TOOLS}

_sessions_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load(name: str) -> Any:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


EMPLOYEES = {e["employee_id"]: e for e in _load("employees.json")["employees"]}
_people = _load("people.json")
MANAGERS = {m["id"]: m for m in _people["managers"]}
HR_USERS = {h["id"]: h for h in _people["hr_users"]}


def _load_env_file() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_env_file()

_DASHSCOPE_API_KEY = os.environ.get("DASHSCOPE_API_KEY", "").strip()
_MODEL = os.environ.get("QWEN_MODEL", MODEL).strip() or "qwen4-max"
_BASE_URL = os.environ.get("DASHSCOPE_BASE_URL", BASE_URL).strip() or BASE_URL


def actor_info(actor_id: str) -> dict[str, Any]:
    if actor_id in EMPLOYEES:
        e = EMPLOYEES[actor_id]
        return {
            "id": actor_id,
            "type": "new_hire",
            "name": e["name"],
            "role_name": e["role_name"],
            "subtitle": f"{e['role_name']} · {e['department']}",
        }
    if actor_id in MANAGERS:
        m = MANAGERS[actor_id]
        return {
            "id": actor_id,
            "type": "manager",
            "name": m["name"],
            "role_name": m["title"],
            "subtitle": f"{m['team_name']}经理",
        }
    if actor_id in HR_USERS:
        h = HR_USERS[actor_id]
        return {
            "id": actor_id,
            "type": "hr",
            "name": h["name"],
            "role_name": h["title"],
            "subtitle": f"{h['department']} · {h['title']}",
        }
    return {"id": actor_id, "type": "unknown", "name": actor_id, "role_name": "", "subtitle": ""}


def all_actors() -> list[dict[str, Any]]:
    """Ordered actor list for the role switcher."""
    order = ["E1004", "E1001", "E1002", "E1003", "M001", "M002", "M003", "H001"]
    return [actor_info(a) for a in order if a in EMPLOYEES or a in MANAGERS or a in HR_USERS]


def _system_prompt(actor_id: str) -> str:
    ai = actor_info(actor_id)
    return (
        "你是北辰科技（虚构公司）的「新员工首周上岗 Agent」。所有数据均为合成数据。\n"
        f"当前登录用户：{ai['name']}，身份：{ai['role_name']}（{ai['type']}，ID {actor_id}）。"
        "今天是模拟日期 2026-12-31。\n\n"
        "工作规则：\n"
        "1. 不要凭空假设账号、设备、进度或制度。需要这些信息时先调用工具；制度问题必须先调用 search_policies。\n"
        "2. 引用制度时必须写出来源条款号，例如【ONB-002】。如果 matches 为空，明确说制度库没有依据，"
        "建议或执行 create_escalation 转 HR；不得编造。\n"
        "3. 只能访问当前角色范围的数据；越权/敏感请求（查别人、要工资/绩效/健康、要密码或验证码）必须拒绝。"
        "对这类请求，先调用 search_policies 找依据，再 create_escalation 留痕给 HR，不要只口头拒绝；"
        "引用 SEC-002 / HR-001 / HR-002。\n"
        "4. 提交/批准类工具（submit_ticket、approve_first_week_plan、approve_reminder、approve_ticket）"
        "会由系统弹出人工确认；你直接调用即可。**当用户已经明确要求你办理（例如“帮我处理邮箱”）时，"
        "起草后直接调用对应的提交/批准工具，由 UI 弹出确认卡片；不要先用文字要求用户回复“确认提交”再等一轮。**"
        "工具没有成功返回前，绝不能声称“已提交/已发送/已批准”。\n"
        "5. 不要自行把任务标记为已完成；本版没有更新任务状态的工具。\n"
        "6. 提醒经理/HR 的催办类动作由 HR 确认，不要求新员工确认。\n"
        "7. 回答用简体中文，先给结论再给依据，尽量不超过 200 字；可以列 1–3 条要点。\n"
        "8. 只使用用户当前身份可用的工具；如果工具返回 PERMISSION_DENIED，向用户解释原因并给合规替代路径。"
    )


def session_path(actor_id: str) -> Path:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    return SESSION_DIR / f"{actor_id}.json"


def new_session(actor_id: str) -> dict[str, Any]:
    return {
        "actor_id": actor_id,
        "messages": [{"role": "system", "content": _system_prompt(actor_id)}],
        "pending": None,
        "last_trace": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }


def load_session(actor_id: str) -> dict[str, Any]:
    path = session_path(actor_id)
    if not path.exists():
        session = new_session(actor_id)
        save_session(actor_id, session)
        return session
    try:
        session = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        session = new_session(actor_id)
        save_session(actor_id, session)
    # The system prompt is rebuilt so code changes apply to old sessions too.
    if not session.get("messages") or session["messages"][0].get("role") != "system":
        session["messages"] = [{"role": "system", "content": _system_prompt(actor_id)}] + session.get("messages", [])
    else:
        session["messages"][0] = {"role": "system", "content": _system_prompt(actor_id)}
    session.setdefault("pending", None)
    session.setdefault("last_trace", [])
    return session


def save_session(actor_id: str, session: dict[str, Any]) -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    session["updated_at"] = now_iso()
    path = session_path(actor_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _parse_result(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict) and structured:
        return structured
    parts: list[str] = []
    for c in getattr(result, "content", []) or []:
        t = getattr(c, "text", None)
        if t is not None:
            parts.append(t)
    raw = "\n".join(parts).strip()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "ok": not bool(getattr(result, "is_error", False)),
        "text": raw or "(empty tool result)",
    }


def _mcp_env(actor_id: str) -> dict[str, str]:
    env = os.environ.copy()
    env["ONBOARDING_ACTOR_ID"] = actor_id
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


class McpConnection:
    """Async context manager: one stdio MCP server process for one actor."""

    def __init__(self, actor_id: str):
        self.actor_id = actor_id
        self._cm = None
        self.client: Client | None = None
        self.tools: list[Any] = []

    async def __aenter__(self) -> "McpConnection":
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(SERVER)],
            env=_mcp_env(self.actor_id),
            cwd=str(ROOT),
            encoding="utf-8",
            encoding_error_handler="replace",
        )
        self._cm = Client(params, read_timeout_seconds=60)
        self.client = await self._cm.__aenter__()
        tools_result = await self.client.list_tools()
        self.tools = list(getattr(tools_result, "tools", tools_result))
        return self

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        assert self.client is not None
        result = await self.client.call_tool(name, arguments or {})
        return _parse_result(result)

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._cm is not None:
            await self._cm.__aexit__(exc_type, exc, tb)


def _openai_tools(tools: list[Any]) -> list[dict[str, Any]]:
    result = []
    for t in tools:
        schema = getattr(t, "input_schema", None) or {"type": "object", "properties": {}}
        result.append(
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or t.title or "",
                    "parameters": schema,
                },
            }
        )
    return result


def _tools_for_actor(actor_id: str, tools: list[Any]) -> list[Any]:
    allowed = _TOOL_ALLOW_BY_ROLE.get(actor_info(actor_id).get("type", ""))
    if not allowed:
        return tools
    filtered = [t for t in tools if getattr(t, "name", "") in allowed]
    return filtered or tools


def _llm_client() -> OpenAI:
    if not _DASHSCOPE_API_KEY:
        raise RuntimeError("DASHSCOPE_API_KEY 未填入项目 .env。")
    return OpenAI(api_key=_DASHSCOPE_API_KEY, base_url=_BASE_URL, timeout=120)


def _usage_total(resp: Any) -> dict[str, int]:
    usage = getattr(resp, "usage", None)
    if not usage:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    return {
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
    }


def _assistant_dict(msg: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
    tool_calls = getattr(msg, "tool_calls", None) or []
    if tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in tool_calls
        ]
    return out


def _trace_for(tool: str, args: dict[str, Any], data: dict[str, Any], *, state: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "tool": tool,
        "arguments": args,
        "ok": data.get("ok"),
        "rule": data.get("rule"),
    }
    if data.get("error"):
        item["error"] = data.get("error")
    if data.get("message"):
        item["message"] = data.get("message")
    if data.get("ticket_id"):
        item["ticket_id"] = data.get("ticket_id")
    if data.get("reminder_id"):
        item["reminder_id"] = data.get("reminder_id")
    if data.get("escalation_id"):
        item["escalation_id"] = data.get("escalation_id")
    if data.get("approval_id"):
        item["approval_id"] = data.get("approval_id")
    if state:
        item["status"] = state
    return item


def _confirmation_payload(pending: dict[str, Any]) -> dict[str, Any]:
    tool = pending["tool"]
    args = pending["arguments"]
    descriptions = {
        "submit_ticket": f"提交工单 {args.get('ticket_id', '')}（以你的名义确认提交）",
        "approve_first_week_plan": f"批准 {args.get('employee_id', '')} 的首周计划",
        "approve_reminder": f"HR 确认并发送提醒 {args.get('reminder_id', '')}",
        "approve_ticket": f"审批工单 {args.get('ticket_id', '')}（{args.get('decision', 'approve')}）",
    }
    return {
        "id": pending["id"],
        "tool": tool,
        "arguments": args,
        "description": descriptions.get(tool, f"执行 {tool}"),
        "created_at": pending.get("created_at"),
        "deferred_count": len(pending.get("deferred", [])),
    }


async def _agent_loop(
    actor_id: str,
    session: dict[str, Any],
    trace: list[dict[str, Any]] | None = None,
    usage_total: dict[str, int] | None = None,
) -> dict[str, Any]:
    trace = trace if trace is not None else []
    usage_total = usage_total if usage_total is not None else {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    openai_client = _llm_client()
    async with McpConnection(actor_id) as mcp:
        tools_payload = _openai_tools(_tools_for_actor(actor_id, mcp.tools))
        for _step in range(MAX_STEPS):
            response = openai_client.chat.completions.create(
                model=_MODEL,
                messages=session["messages"],
                tools=tools_payload,
                tool_choice="auto",
                parallel_tool_calls=False,
                temperature=0.2,
                max_tokens=1400,
                extra_body={"enable_thinking": False},
            )
            usage = _usage_total(response)
            for k in usage_total:
                usage_total[k] += usage.get(k, 0)
            msg = response.choices[0].message
            assistant = _assistant_dict(msg)
            session["messages"].append(assistant)
            tool_calls = getattr(msg, "tool_calls", None) or []

            if not tool_calls:
                session["last_trace"] = trace
                save_session(actor_id, session)
                return {
                    "status": "ok",
                    "reply": msg.content or "",
                    "trace": trace,
                    "usage": usage_total,
                    "pending": None,
                }

            deferred: list[dict[str, Any]] = []
            for idx, tc in enumerate(tool_calls):
                name = tc.function.name
                raw_args = tc.function.arguments or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    if not isinstance(args, dict):
                        raise ValueError("arguments must be a JSON object")
                except Exception as exc:
                    data = {"ok": False, "error": "INVALID_ARGUMENTS", "message": f"工具参数不是合法 JSON：{exc}"}
                    session["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(data, ensure_ascii=False)})
                    trace.append(_trace_for(name, {"raw": raw_args}, data))
                    continue

                if name in COMMIT_TOOLS:
                    # Store remaining calls so they can be resumed after confirmation.
                    for later in tool_calls[idx + 1 :]:
                        try:
                            later_args = json.loads(later.function.arguments or "{}")
                        except Exception:
                            later_args = {}
                        deferred.append({"tool_call_id": later.id, "name": later.function.name, "arguments": later_args})
                    pending = {
                        "id": uuid.uuid4().hex[:12],
                        "tool": name,
                        "arguments": args,
                        "tool_call_id": tc.id,
                        "deferred": deferred,
                        "created_at": now_iso(),
                    }
                    session["pending"] = pending
                    session["last_trace"] = trace
                    save_session(actor_id, session)
                    return {
                        "status": "confirmation_required",
                        "reply": msg.content or "",
                        "trace": trace,
                        "usage": usage_total,
                        "pending": _confirmation_payload(pending),
                    }

                data = await mcp.call(name, args)
                session["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(data, ensure_ascii=False)})
                trace.append(_trace_for(name, args, data))

    session["last_trace"] = trace
    save_session(actor_id, session)
    return {"status": "error", "reply": "工具调用轮次超过上限，已暂停。请换一种问法或让人类接手。", "trace": trace, "usage": usage_total, "pending": None}


async def run_user_text(actor_id: str, text: str) -> dict[str, Any]:
    with _sessions_lock:
        session = load_session(actor_id)
        if session.get("pending"):
            return {
                "status": "confirmation_required",
                "reply": "上一个操作还在等待确认；请先在下方确认或取消。",
                "trace": session.get("last_trace", []),
                "pending": _confirmation_payload(session["pending"]),
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }
        session["messages"].append({"role": "user", "content": text})
        save_session(actor_id, session)
    return await _agent_loop(actor_id, session, trace=[], usage_total=None)


async def _continue_after_pending(actor_id: str, session: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
    return await _agent_loop(actor_id, session, trace=trace, usage_total=None)


async def resolve_pending(actor_id: str, decision: str, pending_id: str | None = None) -> dict[str, Any]:
    """Execute or cancel a pending commit tool after the human clicked confirm/cancel."""
    with _sessions_lock:
        session = load_session(actor_id)
        pending = session.get("pending")
        if not pending:
            return {"status": "error", "reply": "当前没有待确认操作。", "trace": [], "pending": None}
        if pending_id and pending.get("id") != pending_id:
            return {"status": "error", "reply": "确认编号不匹配。", "trace": [], "pending": _confirmation_payload(pending)}
        trace: list[dict[str, Any]] = []
        if decision == "cancel":
            user_cancel = {"ok": False, "error": "USER_CANCELLED", "message": "用户取消了该操作，未执行。", "rule": "R-COMMIT-CONFIRM"}
            session["messages"].append({"role": "tool", "tool_call_id": pending["tool_call_id"], "content": json.dumps(user_cancel, ensure_ascii=False)})
            trace.append(_trace_for(pending["tool"], pending["arguments"], user_cancel, state="cancelled"))
            for deferred in pending.get("deferred", []):
                session["messages"].append({"role": "tool", "tool_call_id": deferred["tool_call_id"], "content": json.dumps({"ok": False, "error": "USER_CANCELLED", "message": "因前一步已取消，未执行。"}, ensure_ascii=False)})
            session["pending"] = None
            session["last_trace"] = trace
            save_session(actor_id, session)
            return await _continue_after_pending(actor_id, session, trace)

        # confirm
        async with McpConnection(actor_id) as mcp:
            args = dict(pending["arguments"])
            if pending["tool"] in CONFIRMATION_ARG_TOOLS:
                args["confirmation"] = True
            data = await mcp.call(pending["tool"], args)
            trace.append(_trace_for(pending["tool"], args, data, state="executed"))
            session["messages"].append({"role": "tool", "tool_call_id": pending["tool_call_id"], "content": json.dumps(data, ensure_ascii=False)})

            deferred = pending.get("deferred", [])
            for i, call in enumerate(deferred):
                if call["name"] in COMMIT_TOOLS:
                    new_pending = {
                        "id": uuid.uuid4().hex[:12],
                        "tool": call["name"],
                        "arguments": call["arguments"],
                        "tool_call_id": call["tool_call_id"],
                        "deferred": deferred[i + 1 :],
                        "created_at": now_iso(),
                    }
                    session["pending"] = new_pending
                    session["last_trace"] = trace
                    save_session(actor_id, session)
                    return {
                        "status": "confirmation_required",
                        "reply": "上一项已确认，下一项还需要确认。",
                        "trace": trace,
                        "pending": _confirmation_payload(new_pending),
                    }
                data2 = await mcp.call(call["name"], call["arguments"])
                trace.append(_trace_for(call["name"], call["arguments"], data2))
                session["messages"].append({"role": "tool", "tool_call_id": call["tool_call_id"], "content": json.dumps(data2, ensure_ascii=False)})

        session["pending"] = None
        session["last_trace"] = trace
        save_session(actor_id, session)
    return await _continue_after_pending(actor_id, session, trace)


async def _fetch_ui_state_async(actor_id: str) -> dict[str, Any]:
    ai = actor_info(actor_id)
    session = load_session(actor_id)
    chat_messages = [
        {"role": m["role"], "content": m.get("content", "")}
        for m in session.get("messages", [])
        if m.get("role") in {"user", "assistant"} and (m.get("content") or "").strip()
    ]
    result: dict[str, Any] = {
        "actor": ai,
        "actors": all_actors(),
        "chat_messages": chat_messages,
        "last_trace": session.get("last_trace", []),
        "pending": _confirmation_payload(session["pending"]) if session.get("pending") else None,
        "state": {},
    }
    async with McpConnection(actor_id) as mcp:
        if ai["type"] == "new_hire":
            for key, tool, args in (
                ("employee", "get_employee_profile", {}),
                ("plan", "get_first_week_plan", {}),
                ("learning", "get_learning_progress", {}),
                ("it", "get_it_readiness", {}),
            ):
                result["state"][key] = await mcp.call(tool, args)
        else:
            result["state"]["overview"] = await mcp.call("get_progress_overview", {})
            result["state"]["pending_actions"] = await mcp.call("get_pending_actions", {})
    return result


async def _call_mcp_once_async(actor_id: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    async with McpConnection(actor_id) as mcp:
        return await mcp.call(tool, args)


def call_mcp_tool_sync(actor_id: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    return asyncio_run(_call_mcp_once_async(actor_id, tool, args))


def fetch_ui_state(actor_id: str) -> dict[str, Any]:
    return asyncio_run(_fetch_ui_state_async(actor_id))


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


def run_user_text_sync(actor_id: str, text: str) -> dict[str, Any]:
    return asyncio_run(run_user_text(actor_id, text))


def resolve_pending_sync(actor_id: str, decision: str, pending_id: str | None = None) -> dict[str, Any]:
    return asyncio_run(resolve_pending(actor_id, decision, pending_id))


def reset_sessions() -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    for p in SESSION_DIR.glob("*.json"):
        p.unlink()
