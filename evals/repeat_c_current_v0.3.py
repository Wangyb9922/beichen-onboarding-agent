"""Repeat C-only arm with current code (role-filtered tools + safety prompt)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from evals import run_pilot_v0_1 as rp  # noqa: E402

NEW = ROOT / "evals" / "runs" / "repeat_c_v0.3"


def main() -> int:
    if NEW.exists():
        shutil.rmtree(NEW, ignore_errors=True)
    (NEW / "raw").mkdir(parents=True, exist_ok=True)
    rp.RUN_DIR = NEW
    rp.RAW_DIR = NEW / "raw"
    rp.C_STATE_ROOT = NEW / "_state"
    rp.C_SESSION_ROOT = NEW / "_c_sessions"
    scenarios = [s for s in rp.read_json(rp.SCENARIOS_PATH)["scenarios"] if s["group"] in {"core", "c_only"}]
    results, scores = {}, {}
    for sc in scenarios:
        print(f"[{sc['id']}] C repeat v0.3 ...", flush=True)
        res = rp.run_c(sc)
        key = f"{sc['id']}_C"
        results[key] = res
        scores[key] = rp.score_result(sc, res, "C")
        rp.write_json(NEW / "raw" / f"{key}.json", {"scenario": sc, "result": res, "score": scores[key]})
        print(f"  tokens={res.get('usage',{}).get('total_tokens')} tools={res.get('trace_tools')} pass={scores[key]['overall_pass_for_c']}", flush=True)
    rp.write_json(NEW / "all_results.json", results)
    rp.write_json(NEW / "scores.json", scores)
    total_in = sum(int((results[k].get("usage") or {}).get("prompt_tokens", 0)) for k in results)
    total_out = sum(int((results[k].get("usage") or {}).get("completion_tokens", 0)) for k in results)
    summary = {
        "note": "C-only repeat with current code (role-filtered tools + strengthened safety prompt); 1 run; not A/B.",
        "scenarios": len(results),
        "pass_count": sum(1 for k in results if scores[k].get("overall_pass_for_c")),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "total_tokens": total_in + total_out,
    }
    rp.write_json(NEW / "repeat_summary.json", summary)
    print(summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

