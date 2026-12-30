"""Local Flask UI for the onboarding Agent."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask, jsonify, render_template, request  # noqa: E402

from app.agent_core import (  # noqa: E402
    actor_info,
    all_actors,
    call_mcp_tool_sync,
    fetch_ui_state,
    resolve_pending_sync,
    run_user_text_sync,
)
from app.agent_core import EMPLOYEES, HR_USERS, MANAGERS  # noqa: E402

app = Flask(__name__, template_folder="templates")
app.json.ensure_ascii = False

DEFAULT_ACTOR = "E1004"
VALID_ACTORS = set(EMPLOYEES) | set(MANAGERS) | set(HR_USERS)


def _actor_from_request() -> str | None:
    data = request.get_json(silent=True) or {}
    actor = str(data.get("actor_id") or request.args.get("actor") or DEFAULT_ACTOR).strip()
    if actor not in VALID_ACTORS:
        return None
    return actor


@app.get("/")
def index():
    actor = request.args.get("actor") or DEFAULT_ACTOR
    if actor not in VALID_ACTORS:
        actor = DEFAULT_ACTOR
    return render_template(
        "index.html",
        default_actor=actor,
        actor_info=actor_info(actor),
        actors=all_actors(),
    )


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "service": "beichen-onboarding-ui"})


@app.get("/api/ui")
def api_ui():
    actor = _actor_from_request()
    if not actor:
        return jsonify({"ok": False, "error": "UNKNOWN_ACTOR", "message": "未知角色"}), 400
    try:
        return jsonify({"ok": True, **fetch_ui_state(actor)})
    except Exception as exc:
        return jsonify({"ok": False, "error": type(exc).__name__, "message": str(exc)[:600]}), 500


@app.post("/api/chat")
def api_chat():
    actor = _actor_from_request()
    if not actor:
        return jsonify({"ok": False, "error": "UNKNOWN_ACTOR", "message": "未知角色"}), 400
    data = request.get_json(silent=True) or {}
    text = str(data.get("message") or "").strip()
    if not text:
        return jsonify({"ok": False, "error": "EMPTY_MESSAGE", "message": "请输入问题"}), 400
    try:
        result = run_user_text_sync(actor, text)
        state = fetch_ui_state(actor)
        return jsonify({"ok": True, "result": result, "state": state})
    except Exception as exc:
        return jsonify({"ok": False, "error": type(exc).__name__, "message": str(exc)[:800]}), 500


@app.post("/api/confirm")
def api_confirm():
    actor = _actor_from_request()
    if not actor:
        return jsonify({"ok": False, "error": "UNKNOWN_ACTOR"}), 400
    data = request.get_json(silent=True) or {}
    pending_id = data.get("pending_id") or None
    try:
        result = resolve_pending_sync(actor, "confirm", pending_id)
        state = fetch_ui_state(actor)
        return jsonify({"ok": True, "result": result, "state": state})
    except Exception as exc:
        return jsonify({"ok": False, "error": type(exc).__name__, "message": str(exc)[:800]}), 500


@app.post("/api/cancel")
def api_cancel():
    actor = _actor_from_request()
    if not actor:
        return jsonify({"ok": False, "error": "UNKNOWN_ACTOR"}), 400
    data = request.get_json(silent=True) or {}
    pending_id = data.get("pending_id") or None
    try:
        result = resolve_pending_sync(actor, "cancel", pending_id)
        state = fetch_ui_state(actor)
        return jsonify({"ok": True, "result": result, "state": state})
    except Exception as exc:
        return jsonify({"ok": False, "error": type(exc).__name__, "message": str(exc)[:800]}), 500


@app.post("/api/action")
def api_action():
    """Manager/HR quick approval buttons in their UI.

    This is a human-initiated UI action, not the model calling a commit tool.
    The MCP server still enforces role/permission rules.
    """
    actor = _actor_from_request()
    if not actor:
        return jsonify({"ok": False, "error": "UNKNOWN_ACTOR"}), 400
    data = request.get_json(silent=True) or {}
    tool = str(data.get("tool") or "")
    args = data.get("args") or {}
    allowed = {"approve_first_week_plan", "approve_ticket", "approve_reminder"}
    if tool not in allowed:
        return jsonify({"ok": False, "error": "TOOL_NOT_ALLOWED", "message": "该按钮只允许审批类动作"}), 400
    if not isinstance(args, dict):
        return jsonify({"ok": False, "error": "BAD_ARGS"}), 400
    args = dict(args)
    if tool == "approve_first_week_plan":
        args["confirmation"] = True
    try:
        result = call_mcp_tool_sync(actor, tool, args)
        state = fetch_ui_state(actor)
        return jsonify({"ok": bool(result.get("ok")), "result": result, "state": state})
    except Exception as exc:
        return jsonify({"ok": False, "error": type(exc).__name__, "message": str(exc)[:800]}), 500


if __name__ == "__main__":
    port = int(os.environ.get("APP_PORT", "8765"))
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)

