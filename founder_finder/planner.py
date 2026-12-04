"""Which route to try next, and when to stop.

plan.PLAYBOOKS orders routes by hand and gives their yield in words. This module turns
those words into Beta priors, updates them from logged outcomes, picks the next route by
expected yield, and stops when no remaining route is worth an action.

replay() scores that policy offline against the recorded step logs: it may only take
steps that were really taken, in their logged order within a route. That assumes a
step's outcome does not depend on what ran before it, and three cases are an
illustration, not a measurement.

    python3 -m founder_finder.planner
"""
from __future__ import annotations

import json
import random
import re
from urllib.parse import urlsplit

from . import classify, pipeline, plan, score

YIELD = {"very high": 0.85, "high": 0.70, "medium": 0.45, "low to medium": 0.30, "low": 0.20}
PRIOR_STRENGTH = 2.0          # a prior counts as two observations
DEFAULT_PRIOR = 0.20          # routes the playbook does not list
STOP_BELOW = 0.20             # stop when the best remaining route is expected to pay off less than this
# The route each PLAYBOOKS row belongs to, in the same order as plan.PLAYBOOKS.
PLAYBOOK_ROUTES = {
    "registry_record": ["registry", "name_search", "registry", "sec", "company_site", "listings", "ip_filings"],
    "website_domain": ["company_site", "company_site", "name_search", "domain_records", "domain_records", "registry", "lookalike_check"],
    "linkedin_company_url": ["input_page", "company_site", "name_search", "lookalike_check", "registry"],
}
_REGISTRY_HOSTS = ("opencorporates.com", "bizfileonline.sos.ca.gov")
_RULES = [  # (route, pattern on a search query), first match wins
    ("registry", r"bizfileonline|statement of information|\bB2026\d+|\bformed in\b"),
    ("listings", r"\bjobs?\b|career|hiring|internship|ytjobs|\bfair\b"),
    ("aggregators", r"rocketreach|zoominfo|crunchbase|apollo|funding"),
]


def route_of(step: dict, own_hosts: set[str]) -> str:
    """Deterministic route label for a logged step. An explicit step['route'] wins."""
    if step.get("route"):
        return step["route"]
    tool, target = step["tool"], step["target"]
    if tool == "GrokXSearch":
        return "social_search"
    if tool == "LocalDocument":
        return "registry"
    if tool == "WebSearch":
        return next((r for r, pat in _RULES if re.search(pat, target, flags=re.I)), "name_search")
    host = (urlsplit(target).hostname or "").lower().removeprefix("www.")
    if host in _REGISTRY_HOSTS:
        return "registry"
    if host.endswith("sec.gov"):
        return "sec"
    if host.endswith("linkedin.com"):
        return "input_page"
    if host in ("rdap.org", "crt.sh", "web.archive.org"):
        return "domain_records"
    if host == "ytjobs.co":
        return "listings"
    return "company_site" if host in own_hosts else "lookalike_check"


def own_hosts(case: dict, ev: dict) -> set[str]:
    urls = [case["raw_input"].get("url", ""), case["raw_input"].get("domain", "")]
    urls += [s.get("source", "") for e in ev["entities"] if any(t["type"] in score.HARD_ENTITY_SIGNALS | {"name_tagline_product_city_match"} for t in e["signals"]) for s in e["signals"]]
    hosts = {(urlsplit(u if "://" in u else "https://" + u).hostname or "").lower().removeprefix("www.") for u in urls if u}
    return hosts - {"", "linkedin.com", *_REGISTRY_HOSTS}


def priors(input_type: str) -> dict[str, list[float]]:
    """Beta(a, b) per route, from the playbook's stated yield."""
    out: dict[str, float] = {}
    for route, row in zip(PLAYBOOK_ROUTES.get(input_type, []), plan.playbook_for(input_type)):
        word = next((w for w in YIELD if row[3].startswith(w)), None)       # 'very high' is listed before 'high'
        if word:
            out[route] = max(out.get(route, 0.0), YIELD[word])
    return {r: [PRIOR_STRENGTH * p, PRIOR_STRENGTH * (1 - p)] for r, p in out.items()}


def update(beta: list[float], outcome: str) -> None:
    gain = {"hit": 1.0, "partial": 0.5}.get(outcome, 0.0)
    beta[0] += gain
    beta[1] += 1.0 - gain


def choose(state: dict[str, list[float]], available: list[str], rng: random.Random | None = None) -> tuple[str, float]:
    """Greedy on the posterior mean; pass rng for Thompson sampling (explores uncertain routes)."""
    value = (lambda b: rng.betavariate(*b)) if rng else (lambda b: b[0] / (b[0] + b[1]))
    best = max(sorted(available), key=lambda r: value(state[r]))
    return best, state[best][0] / (state[best][0] + state[best][1])


def replay(case: dict, ev: dict, rng: random.Random | None = None) -> dict:
    """How many of the logged actions the planner would have spent to reach the same result."""
    hosts, input_type = own_hosts(case, ev), classify.detect_input_type(case["raw_input"])
    queues: dict[str, list[dict]] = {}
    for s in ev["steps"]:
        queues.setdefault(route_of(s, hosts), []).append(s)
    state = priors(input_type)
    for r in queues:
        state.setdefault(r, [PRIOR_STRENGTH * DEFAULT_PRIOR, PRIOR_STRENGTH * (1 - DEFAULT_PRIOR)])
    # The step that settled the case: the read behind self-sufficient evidence, if there is one.
    goal = {i["step"] for p in ev["people"] for i in p["evidence"] if i["tier"] in score.SELF_SUFFICIENT_TIERS and i.get("seen_in") == "page"}
    taken, useful, reached, stopped = [], 0, False, "ran out of logged steps"
    while any(queues.values()):
        route, expected = choose(state, [r for r, q in queues.items() if q], rng)
        if expected < STOP_BELOW:
            stopped = f"best remaining route ({route}) expected under {STOP_BELOW:.0%}"
            break
        step = queues[route].pop(0)
        update(state[route], step["outcome"])
        taken.append(step["n"])
        useful += step["outcome"] in ("hit", "partial")
        if step["n"] in goal:
            reached, stopped = True, "reached the deciding step"
            break
    logged_useful = sum(s["outcome"] in ("hit", "partial") for s in ev["steps"])
    return {"case_id": ev["case_id"], "logged_actions": len(ev["steps"]), "planner_actions": len(taken),
            "deciding_step": min(goal) if goal else None, "reached_deciding_step": reached if goal else None,
            "useful_steps_kept": f"{useful} of {logged_useful}", "stopped_because": stopped, "order": taken}


def observed(cases: list[dict], evidence: list[dict]) -> list[dict]:
    """Measured outcomes per route across the logs: the numbers that should replace the priors."""
    table: dict[str, dict[str, int]] = {}
    for case, ev in zip(cases, evidence):
        hosts = own_hosts(case, ev)
        for s in ev["steps"]:
            row = table.setdefault(route_of(s, hosts), dict.fromkeys(("hit", "partial", "miss", "blocked"), 0))
            row[s["outcome"]] += 1
    return [{"route": r, **row, "actions": sum(row.values()),
             "useful_rate": round((row["hit"] + row["partial"]) / sum(row.values()), 2)}
            for r, row in sorted(table.items(), key=lambda kv: -sum(kv[1].values()))]


def build(data_dir=pipeline.ROOT / "data") -> dict:
    cases = json.loads((data_dir / "cases.json").read_text(encoding="utf-8"))
    evidence = [json.loads((data_dir / "evidence" / f"{c['id']}.json").read_text(encoding="utf-8")) for c in cases]
    return {"replay": [replay(c, e) for c, e in zip(cases, evidence)], "observed": observed(cases, evidence)}


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
