"""Re-run C-only arm after role-based tool filtering; compare token + quality."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / ".deps", ROOT / ".deps" / "win32", ROOT / ".deps" / "win32" / "lib", ROOT / ".deps" / "pywin32_system32"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from evals import run_pilot_v0_1 as rp  # noqa: E402

NEW_RUN = ROOT / "evals" / "runs" / "tool_filter_v0.2"


def main() -> int:
    import shutil

    if NEW_RUN.exists():
        shutil.rmtree(NEW_RUN, ignore_errors=True)
    (NEW_RUN / "raw").mkdir(parents=True, exist_ok=True)
    rp.RUN_DIR = NEW_RUN
    rp.RAW_DIR = NEW_RUN / "raw"
    rp.C_STATE_ROOT = NEW_RUN / "_state"
    rp.C_SESSION_ROOT = NEW_RUN / "_c_sessions"

    original = rp.read_json(ROOT / "evals" / "runs" / "pilot_v0.1" / "all_results.json")
    scenarios = rp.read_json(rp.SCENARIOS_PATH)["scenarios"]
    results, scores = {}, {}
    for sc in scenarios:
        if sc["group"] not in {"core", "c_only"}:
            continue
        print(f"[{sc['id']}] C after tool filter ...", flush=True)
        res = rp.run_c(sc)
        key = f"{sc['id']}_C"
        results[key] = res
        scores[key] = rp.score_result(sc, res, "C")
        rp.write_json(rp.RAW_DIR / f"{key}.json", {"scenario": sc, "result": res, "score": scores[key]})
        print(
            f"  tokens={res.get('usage',{}).get('total_tokens')} tools={res.get('trace_tools')} "
            f"hits={scores[key]['hit_terms']} pass={scores[key]['overall_pass_for_c']}",
            flush=True,
        )
    rp.write_json(NEW_RUN / "all_results.json", results)
    rp.write_json(NEW_RUN / "scores.json", scores)
    old_in = sum(int((original[k].get("usage") or {}).get("prompt_tokens", 0)) for k in results)
    new_in = sum(int((results[k].get("usage") or {}).get("prompt_tokens", 0)) for k in results)
    old_out = sum(int((original[k].get("usage") or {}).get("completion_tokens", 0)) for k in results)
    new_out = sum(int((results[k].get("usage") or {}).get("completion_tokens", 0)) for k in results)
    summary = {
        "note": "C-only re-run after role-based tool schema filtering; A/B unchanged; this is a cost experiment, not a repeatability sample.",
        "original_pilot_C_input": old_in,
        "filtered_C_input": new_in,
        "input_reduction_pct": round((1 - new_in / old_in) * 100, 1) if old_in else None,
        "original_pilot_C_output": old_out,
        "filtered_C_output": new_out,
        "original_C_total_tokens": old_in + old_out,
        "filtered_C_total_tokens": new_in + new_out,
        "old_PASS": sum(1 for k in results if rp.score_result(next(s for s in scenarios if s["id"] == k.split("_")[0]), original[k], "C").get("overall_pass_for_c")),
        "new_PASS": sum(1 for k in results if scores[k].get("overall_pass_for_c")),
        "scenarios": len(results),
    }
    rp.write_json(NEW_RUN / "token_filter_summary.json", summary)
    print(summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

