"""Evaluation harness: one command that produces every benchmark number in the report.

    python3 -m founder_finder.bench            # writes out/bench.json

On the simulated benchmark (simulate.py) it reports the headline metrics with bootstrap
intervals, a risk-coverage sweep with a cost-based operating point, an ablation of every
scoring rule, hand-set priors against a fitted model on held-out folds, and scoring
throughput. Rules are switched off by patching score.py for the length of one run, so
the code under test is the shipped code.
"""
from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest import mock

from . import evaluate, fit, pipeline, score, simulate

WRONG_NAME_COST = 10          # stated assumption: one wrong name costs as much as ten missed founders
THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
KEEP = ("coverage", "precision", "recall_on_findable", "false_attribution_rate", "wrong_company", "wrong_person")

ABLATIONS = {
    "all rules on (shipped)": {},
    "no evidence gate": {"decide": lambda conf, evidence, name_complete: score.verdict(conf)},
    "no snippet cap": {"SNIPPET_CAP": 1.0},
    "no same-class discount": {"SAME_CLASS_DISCOUNT": 1.0},
    "no cap without a primary source": {"NO_PRIMARY_CAP": 1.0},
    "no share kept for an unseen company": {"unseen_share": lambda n_soft, input_source_read: 0.0},
    "no evidence against": {"CONTRA_SIGNALS": dict.fromkeys(score.CONTRA_SIGNALS, 0.0)},
    "no officer / founder split": {"ROLE_SCOPED": False},
    "no service-provider exclusion": {"EXCLUDED_ROLE_TYPES": set(), "is_service_provider": lambda name: False,
                                      "SCORABLE_ROLE_TYPES": score.SCORABLE_ROLE_TYPES | score.EXCLUDED_ROLE_TYPES},
}


@contextmanager
def patched(**attrs):
    with ExitStack() as stack:
        for name, value in attrs.items():
            stack.enter_context(mock.patch.object(score, name, value))
        yield


def run(cases: list[dict], evidence: list[dict]) -> list[dict]:
    return [pipeline.evaluate_case(c, e) for c, e in zip(cases, evidence)]


def _slim(m: dict) -> dict:
    return {k: (round(m[k], 4) if isinstance(m[k], float) else m[k]) for k in KEEP}


def sweep(cases, evidence, gold) -> list[dict]:
    """Risk against coverage as the reporting bar moves. The evidence gate stays on throughout."""
    out = []
    for t in THRESHOLDS:
        bands = [(t, "IDENTIFIED")] + [b for b in score.VERDICT_BANDS[1:] if b[0] < t]
        with patched(VERDICT_BANDS=bands):
            m = evaluate.evaluate(run(cases, evidence), gold, reps=0)
        right = m["coverage"] - m["false_attribution_rate"]
        out.append({"threshold": t, **_slim(m), "utility": round(right - WRONG_NAME_COST * m["false_attribution_rate"], 4)})
    return out


def ablate(cases, evidence, gold) -> list[dict]:
    out = []
    for name, attrs in ABLATIONS.items():
        with patched(**attrs):
            out.append({"rule_removed": name, **_slim(evaluate.evaluate(run(cases, evidence), gold, reps=0))})
    for row in out[1:]:
        row["extra_wrong_names_per_1000"] = round(1000 * (row["false_attribution_rate"] - out[0]["false_attribution_rate"]), 1)
        row["extra_coverage_points"] = round(100 * (row["coverage"] - out[0]["coverage"]), 1)
    return out


def throughput(cases, evidence) -> dict:
    """Scoring cost per case. Network time is not in here; that is the point of measuring it."""
    times = []
    for c, e in zip(cases, evidence):
        t0 = time.perf_counter_ns()
        pipeline.evaluate_case(c, e)
        times.append(time.perf_counter_ns() - t0)
    times.sort()
    tracemalloc.start()
    run(cases[:500], evidence[:500])
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return {"cases": len(times), "p50_microseconds": round(times[len(times) // 2] / 1e3, 1),
            "p99_microseconds": round(times[int(len(times) * 0.99)] / 1e3, 1),
            "cases_per_second": round(len(times) / (sum(times) / 1e9)),
            "peak_kib_holding_500_results": round(peak / 1024)}


def build(n: int = 2000, seed: int = 0) -> dict:
    cases, evidence, gold = simulate.generate(n, seed)
    results = run(cases, evidence)
    curve = sweep(cases, evidence, gold)
    return {
        "benchmark": {"cases": n, "seed": seed, "kind": "simulated; see founder_finder/simulate.py for the noise model"},
        "headline": {k: v for k, v in evaluate.evaluate(results, gold).items() if k != "reliability_bins"},
        "risk_coverage": curve,
        "operating_point": {"wrong_name_cost": WRONG_NAME_COST, "best_threshold": max(curve, key=lambda r: r["utility"])["threshold"],
                            "shipped_threshold": score.REPORT_THRESHOLD},
        "ablation": ablate(cases, evidence, gold),
        "fitted_vs_priors": fit.crossval(fit.rows(evidence, results, gold)),
        "throughput": throughput(cases, evidence),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the evaluation harness on the simulated benchmark.")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=pipeline.ROOT / "out" / "bench.json")
    a = ap.parse_args()
    report = build(a.n, a.seed)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("headline", "operating_point", "throughput")}, indent=2))
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
