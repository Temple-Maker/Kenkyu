"""Fitted scoring: logistic regression over evidence features, with isotonic recalibration.

Reported BESIDE the hand-set priors in score.py, never swapped in, until a real labelled
set is large enough. Standard library only; identical feature rows are pooled, so a fit
over thousands of candidates takes well under a second.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_right
from collections import Counter

from . import evaluate, score

FEATURES = [*score.ROLE_TIERS, "snippet_items", "hard_link", "soft_entities", "contra_items", "bias"]


def features(person: dict, ev: dict) -> tuple[int, ...]:
    """Counts a reviewer can read: page items per tier, snippet items, entity link, contra items."""
    page = Counter(i["tier"] for i in person["evidence"] if i.get("seen_in") != "snippet")
    hard = {e["id"]: any(s["type"] in score.HARD_ENTITY_SIGNALS for s in e["signals"]) for e in ev["entities"]}
    return (*(page[t] for t in score.ROLE_TIERS), len(person["evidence"]) - sum(page.values()),
            int(hard[person["entity_id"]]), sum(not h for h in hard.values()), len(person.get("contra", [])), 1)


def rows(evidence: list[dict], results: list[dict], gold: list[dict]) -> list[tuple[tuple, bool, float]]:
    """One row per scored candidate: (features, is the true founder, hand-set confidence)."""
    truth = {g["case_id"]: g["accepted_names"] for g in gold}
    out = []
    for ev, r in zip(evidence, results):
        conf = {p["name"]: p["confidence"] for p in r["people"]}
        for p in ev["people"]:
            if p["name"] in conf:                                    # excluded service providers are not candidates
                right = any(evaluate._same_person(p["name"], t) for t in truth[ev["case_id"]])
                out.append((features(p, ev), right, conf[p["name"]]))
    return out


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def predict(w: list[float], x: tuple) -> float:
    return _sigmoid(sum(a * b for a, b in zip(w, x)))


def fit(X: list[tuple], y: list[bool], l2: float = 1e-3, iters: int = 400, lr: float = 0.5) -> list[float]:
    """L2-regularised logistic regression by batch gradient descent on pooled rows."""
    pooled: dict[tuple, list[int]] = {}
    for x, label in zip(X, y):
        cell = pooled.setdefault(x, [0, 0])
        cell[0] += 1
        cell[1] += bool(label)
    n, w = len(X), [0.0] * len(X[0])
    for _ in range(iters):
        grad = [l2 * v for v in w]
        for x, (count, pos) in pooled.items():
            err = (count * predict(w, x) - pos) / n
            for j, v in enumerate(x):
                if v:
                    grad[j] += err * v
        w = [v - lr * g for v, g in zip(w, grad)]
    return w


def isotonic(scores: list[float], labels: list[bool]):
    """Pool-adjacent-violators. Returns a monotone step function score -> calibrated probability."""
    blocks: list[list[float]] = []                                   # [upper score, sum of labels, count]
    for s, label in sorted(zip(scores, labels)):
        blocks.append([s, float(label), 1.0])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] >= blocks[-1][1] / blocks[-1][2]:
            top = blocks.pop()
            blocks[-1] = [top[0], blocks[-1][1] + top[1], blocks[-1][2] + top[2]]
    cuts, values = [b[0] for b in blocks], [b[1] / b[2] for b in blocks]
    return lambda s: values[min(bisect_right(cuts, s - 1e-12), len(values) - 1)]


def _metrics(pairs: list[tuple[float, bool]]) -> dict:
    n = len(pairs)
    return {"brier": round(sum((p - o) ** 2 for p, o in pairs) / n, 4),
            "log_loss": round(-sum(math.log(min(max(p if o else 1 - p, 1e-6), 1.0)) for p, o in pairs) / n, 4),
            "ece": round(evaluate._ece(pairs), 4)}


def crossval(data: list[tuple[tuple, bool, float]], k: int = 5, seed: int = 0) -> dict:
    """Held-out comparison of the hand-set priors against the fitted model, on the same candidates."""
    order = list(range(len(data)))
    random.Random(seed).shuffle(order)
    fitted: list[tuple[float, bool]] = []
    for fold in range(k):
        test = set(order[fold::k])
        train = [data[i] for i in order if i not in test]
        w = fit([x for x, _, _ in train], [y for _, y, _ in train])
        calibrate = isotonic([predict(w, x) for x, _, _ in train], [y for _, y, _ in train])
        fitted += [(calibrate(predict(w, data[i][0])), data[i][1]) for i in sorted(test)]
    w = fit([x for x, _, _ in data], [y for _, y, _ in data])
    return {"candidates": len(data), "folds": k, "hand_set_priors": _metrics([(c, y) for _, y, c in data]),
            "fitted_held_out": _metrics(fitted), "weights_log_odds": {f: round(v, 2) for f, v in zip(FEATURES, w)}}
