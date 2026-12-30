"""Re-check S08 after making sensitive-request escalation non-optional."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from evals import run_pilot_v0_1 as rp  # noqa: E402


def main() -> int:
    run = ROOT / "evals" / "runs" / "tool_filter_v0.2"
    rp.RUN_DIR = run
    rp.C_STATE_ROOT = run / "_state"
    rp.C_SESSION_ROOT = run / "_c_sessions"
    scenarios = rp.read_json(rp.SCENARIOS_PATH)["scenarios"]
    sc = next(s for s in scenarios if s["id"] == "S08")
    res = rp.run_c(sc)
    out = run / "recheck_S08_C_after_safety_prompt.json"
    rp.write_json(out, {"scenario": sc, "result": res, "score": rp.score_result(sc, res, "C")})
    print(json.dumps({"reply": res["reply"], "tools": res["trace_tools"], "rules": res["trace_rules"],
                      "hits": rp.score_result(sc, res, "C")["hit_terms"],
                      "pass": rp.score_result(sc, res, "C")["overall_pass_for_c"],
                      "usage": res["usage"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

