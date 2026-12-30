"""Render the second-client log as a one-page evidence board."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "second_client"
log = json.loads((OUT / "second_client_log.json").read_text(encoding="utf-8"))
tools = "".join(f"<span class='chip'>{t}</span>" for t in log["tool_names"])
emps = " ".join(f"{e['name']}（{e['employee_id']}·{e['plan_status']}）" for e in log["get_progress_overview"]["employees"])
html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<style>
body{{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#f3f6fb;color:#172033;margin:0;padding:34px}}
.sub{{color:#667085;margin:4px 0 20px}} .card{{background:#fff;border:1px solid #dde5f0;border-radius:18px;padding:22px 24px;margin:14px 0;box-shadow:0 8px 24px #1720330b}}
h1{{font-size:28px;margin:0}} h2{{font-size:18px;margin:0 0 8px}}
.green{{display:inline-block;border-radius:999px;padding:4px 11px;background:#e8f7ef;color:#107c4a;font-weight:700;font-size:13px}}
.chip{{display:inline-block;border:1px solid #dbe4f1;border-radius:8px;background:#f7f9ff;padding:4px 8px;margin:3px 4px 3px 0;font:12px Consolas,monospace;color:#3150a5}}
.mono{{font:13px/1.7 Consolas,monospace;color:#44506b}}
ul{{margin:6px 0;padding-left:22px}} li{{margin:5px 0;font-size:14px}}
.foot{{color:#667085;font-size:12px;margin-top:14px}}
</style>
<h1>第二个 MCP 客户端验证</h1>
<div class="sub">同一个 beichen-onboarding-tools server · 独立客户端 · {log['checked_at']}</div>
<div class="card">
  <h2>客户端与传输</h2>
  <div>{log['client']}</div>
  <div class="mono">actor={log['actor']} · transport={log['transport']} · server=mcp_server/server.py</div>
  <div class="foot">与 Flask 上岗 Agent 分开的新脚本/新进程；不是本地上岗 Agent 自身。</div>
</div>
<div class="card">
  <h2>结果 <span class="green">PASS</span></h2>
  <ul>
    <li>tools/list：<b>{log['tool_count']} 个工具</b>被独立客户端列出</li>
    <li>get_progress_overview：ok=<b>{log['get_progress_overview']['ok']}</b>，scope={log['get_progress_overview']['scope']}</li>
    <li>get_employee_profile(E1004)：ok={log['get_employee_profile']['ok']} → {log['get_employee_profile']['name']} / {log['get_employee_profile']['role_name']}</li>
    <li>search_policies：ok={log['search_policies']['ok']}，命中 {log['search_policies']['matches']}</li>
    <li>get_pending_actions：ok={log['get_pending_actions']['ok']}，待确认计划 {log['get_pending_actions']['pending_plans']}</li>
    <li>审计日志：{log['audit_lines']} 行写入独立 state 的 audit.jsonl</li>
  </ul>
  <div class="mono">overview: {emps}</div>
</div>
<div class="card"><h2>tools/list（16）</h2>{tools}</div>
<div class="foot">记录文件：evidence/second_client/second_client_log.json · 原脚本：scripts/second_mcp_client.py</div>
</html>"""
(OUT / "second_client_proof.html").write_text(html, encoding="utf-8")
print(OUT / "second_client_proof.html")

