"""Step 5: evaluation harness.

Scores pipeline output against a labelled gold file. Not run in this take-home
(three unlabelled cases are too few), but it defines exactly how the tool will be
judged once a gold set exists.

    python -m founder_finder.evaluate --results out/results.json --gold data/gold.json

gold.json: [{"case_id": "...", "accepted_names": ["Jane Example", ...], "entity": "optional: true company name"}]
An empty accepted_names list means "no founder is publicly identifiable". Put nicknames
and alternative spellings in accepted_names; middle names and initials are ignored.

Calibration (Brier, ECE) is computed only on cases that have a candidate, and ECE is
reported with a bootstrap interval because binned ECE is biased upwards on small samples.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import math
import random
import re
import unicodedata

from .score import REPORT_THRESHOLD

BINS = 5
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "esq"}


def _norm(name: str) -> str:
    """Fold accents and case, drop bracketed notes, punctuation and generational suffixes."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    if "," in s and len(s.split(",")) == 2 and s.split(",")[1].strip() not in _SUFFIXES:
        s = " ".join(reversed(s.split(",")))                      # "Smith, Jane" -> "Jane Smith"
    tokens = [t for t in re.sub(r"[^a-z ]", " ", s.replace("-", " ").replace(".", "")).split() if t not in _SUFFIXES]
    return " ".join(tokens)


def _same_person(a: str, b: str) -> bool:
    """Equal after normalisation, or same first and last token (middle names and initials ignored)."""
    x, y = _norm(a).split(), _norm(b).split()
    return bool(x and y) and (x == y or (len(x) > 1 and len(y) > 1 and (x[0], x[-1]) == (y[0], y[-1])))


def _ece(rows: list[tuple[float, bool]]) -> float | None:
    if not rows:
        return None
    bins: dict[int, list[tuple[float, bool]]] = {}
    for conf, ok in rows:
        bins.setdefault(min(max(int(conf * BINS), 0), BINS - 1), []).append((conf, ok))
    return sum(len(b) / len(rows) * abs(sum(c for c, _ in b) / len(b) - sum(o for _, o in b) / len(b)) for b in bins.values())


def _ci(rows: list[tuple[float, bool]], reps: int = 1000, seed: int = 0) -> list[float] | None:
    """Bootstrap 90% interval. Binned ECE is biased upwards on small samples; never quote it bare."""
    if len(rows) < 2:
        return None
    rng = random.Random(seed)
    xs = sorted(_ece([rng.choice(rows) for _ in rows]) for _ in range(reps))
    return [round(xs[int(0.05 * reps)], 3), round(xs[int(0.95 * reps) - 1], 3)]


def _boot(rows: list[tuple], stat, reps: int, seed: int = 0) -> list[float] | None:
    """Bootstrap 90% interval over cases for any statistic of the per-case outcome rows."""
    if reps <= 0 or len(rows) < 2:
        return None
    rng = random.Random(seed)
    xs = sorted(x for x in (stat([rng.choice(rows) for _ in rows]) for _ in range(reps)) if x is not None)
    return [round(xs[int(0.05 * len(xs))], 4), round(xs[max(int(0.95 * len(xs)) - 1, 0)], 4)] if xs else None


def evaluate(results: list[dict], gold: list[dict], threshold: float = REPORT_THRESHOLD, reps: int = 200) -> dict:
    gold_ids = [g["case_id"] for g in gold]
    if len(set(gold_ids)) != len(gold_ids):
        raise ValueError("duplicate case_id in gold")
    by_id = {r["case_id"]: r for r in results}
    answered = correct = wrong = abstained = unavoidable = findable = no_result = wrong_company = 0
    outcomes: list[tuple[bool, bool]] = []           # per case: (reported, all reported names right)
    scored: list[tuple[float, bool]] = []            # top candidates only; cases without one are excluded
    for g in gold:
        truth = g["accepted_names"]
        findable += bool(truth)
        r = by_id.get(g["case_id"])
        if r is None or r.get("status", "ok") != "ok":
            no_result += 1                           # a crashed or rejected case is a miss, not a non-event
            outcomes.append((False, False))
            abstained += 1
            unavoidable += not truth
            continue
        top = r["people"][0] if r["people"] else None
        conf = top["confidence"] if top else 0.0
        top_names = [top["name"], *top.get("aliases", [])] if top else []
        is_right = any(_same_person(n, t) for n in top_names for t in truth)
        if top:
            scored.append((conf, is_right))
        # "Reported" means what the pipeline itself would report, not just a score over the bar.
        reported = r["identified"] if "identified" in r and threshold == REPORT_THRESHOLD else bool(
            top and conf >= threshold and top.get("name_complete", True))
        if reported:
            # Co-founders: every person the pipeline reports is checked; one wrong name is a false attribution.
            named = [p for p in r["people"] if p.get("verdict") == "IDENTIFIED"] or [top]
            all_right = all(any(_same_person(n, t) for n in [p["name"], *p.get("aliases", [])] for t in truth) for p in named)
            answered += 1
            correct += all_right
            wrong += not all_right
            # Right kind of error to know about: a real founder of the WRONG company.
            wrong_company += not all_right and "entity" in g and any(p.get("entity") != g["entity"] for p in named)
        outcomes.append((bool(reported), bool(reported and all_right)))
        if not reported:
            abstained += 1
            unavoidable += not truth
    n = len(gold)
    ece = _ece(scored)
    far = lambda rows: sum(a and not ok for a, ok in rows) / len(rows)
    prec = lambda rows: (sum(ok for _, ok in rows) / sum(a for a, _ in rows)) if any(a for a, _ in rows) else None
    cov = lambda rows: sum(a for a, _ in rows) / len(rows)
    table = {}
    for b in range(BINS):
        rows = [(c, o) for c, o in scored if min(max(int(c * BINS), 0), BINS - 1) == b]
        if rows:
            table[f"{b * 20}-{b * 20 + 20}%"] = {"n": len(rows), "mean_conf": round(sum(c for c, _ in rows) / len(rows), 3),
                                                 "accuracy": round(sum(o for _, o in rows) / len(rows), 3)}
    return {
        "cases": n,
        "cases_without_result": no_result,
        "coverage": answered / n if n else 0.0,                            # share of all cases with a reported person
        "precision": correct / answered if answered else None,             # of reported, share correct
        "recall_on_findable": correct / findable if findable else None,    # of cases with a known founder, share reported correctly
        "false_attribution_rate": wrong / n if n else 0.0,                 # THE metric to minimise
        "unavoidable_abstention_share": unavoidable / abstained if abstained else None,  # of abstentions, share with nobody findable
        "wrong_company": wrong_company,                                     # of the wrong answers, how many named the wrong company's person
        "wrong_person": wrong - wrong_company,
        "intervals_90pct": {"false_attribution_rate": _boot(outcomes, far, reps), "precision": _boot(outcomes, prec, reps),
                            "coverage": _boot(outcomes, cov, reps)},
        "log_loss": -sum(math.log(min(max(c if o else 1 - c, 1e-6), 1.0)) for c, o in scored) / len(scored) if scored else None,
        "calibration_n": len(scored),                                      # cases that had a top candidate
        "brier": sum((c - o) ** 2 for c, o in scored) / len(scored) if scored else None,
        "expected_calibration_error": ece,
        "ece_90pct_interval": _ci(scored),
        "reliability_bins": table,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--gold", type=Path, required=True)
    ap.add_argument("--threshold", type=float, default=REPORT_THRESHOLD)
    a = ap.parse_args()
    print(json.dumps(evaluate(json.loads(a.results.read_text(encoding="utf-8")), json.loads(a.gold.read_text(encoding="utf-8")), a.threshold), indent=2))


if __name__ == "__main__":
    main()
