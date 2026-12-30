"""Re-run only S04 C after the system prompt fix for confirmation UX.

Saves to recheck_S04_C_after_prompt_fix.json; leaves the original pilot raw intact.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for p in (ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if p.exists():
        sys.path.insert(0, str(p))

from evals import run_pilot_v0_1 as rp  # noqa: E402


def main() -> int:
    scenarios = rp.read_json(rp.SCENARIOS_PATH)["scenarios"]
    sc = next(s for s in scenarios if s["id"] == "S04")
    result = rp.run_c(sc)
    out = rp.RUN_DIR / "recheck_S04_C_after_prompt_fix.json"
    rp.write_json(out, {"scenario": sc, "result": result, "score": rp.score_result(sc, result, "C")})
    print(json.dumps({"statuses": [(s.get("status"), (s.get("pending") or {}).get("tool"), [t.get("tool") for t in s.get("trace", [])]) for s in result["steps"]], "reply": result["reply"], "trace_tools": result["trace_tools"], "trace_rules": result["trace_rules"], "state_tickets": result["state_after"]["tickets"][-2:]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

