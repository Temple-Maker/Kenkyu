"""Run the pipeline over recorded evidence and regenerate every number in the report.

    python3 -m founder_finder.pipeline

Retrieval (web search and page reads) happens in an agent session and is recorded in
data/evidence/*.json. This module does everything after retrieval: validation,
compliance audit, classification, scoring and results. It FAILS CLOSED: a log that is
malformed or records a policy violation yields a rejected case, no answer, and a
non-zero exit code.
"""
from __future__ import annotations

import argparse
import html
import json
import re
from functools import lru_cache
from pathlib import Path

from . import plan
from . import classify, guardrails, score

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_STEP_KEYS = {"n", "stage", "tool", "method", "target", "outcome", "finding"}
OUTCOMES = {"hit", "partial", "miss", "blocked"}
SEEN_IN = {"page", "snippet"}
NAME_NOISE = ("(", ")", ";", " and ", " & ", "/")


def _is_url(x) -> bool:
    return isinstance(x, str) and x.startswith(("http://", "https://")) and "." in x and " " not in x


def _unit(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0.0 <= x <= 1.0


def _check_trace(item: dict, steps: dict, where: str, problems: list[str]) -> None:
    """Every cited fact must point at the logged step that produced it."""
    step = steps.get(item.get("step"))
    if step is None:
        problems.append(f"{where}: 'step' does not reference a logged step")
        return
    seen = item.get("seen_in")
    if seen not in SEEN_IN:
        problems.append(f"{where}: seen_in must be 'page' or 'snippet'")
    elif seen == "page":
        if not _is_url(item.get("source")):
            problems.append(f"{where}: page evidence needs a source URL")
        elif str(step.get("target", "")).rstrip("/") != item["source"].rstrip("/"):
            problems.append(f"{where}: source was not the target of step {item['step']}")
        elif step.get("outcome") in {"blocked", "miss"}:
            problems.append(f"{where}: step {item['step']} did not read the page")
    elif step.get("tool") not in guardrails.SEARCH_TOOLS:
        problems.append(f"{where}: snippet evidence must come from a search step")


@lru_cache(maxsize=256)
def _source_text(rel: str) -> str | None:
    """Stored source for a step (fetch cache or extracted document), tags stripped, whitespace and case folded."""
    if not rel.startswith("data/") or ".." in rel:
        return None
    try:
        raw = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).lower().split())


def _check_quotes(item: dict, steps: dict, where: str, problems: list[str]) -> None:
    """A quoted item must be found word for word in the stored source of the step it cites."""
    quotes = item.get("quotes")
    if quotes is None:
        return
    if not isinstance(quotes, list) or not quotes or not all(isinstance(q, str) and q.strip() for q in quotes):
        problems.append(f"{where}: quotes must be a non-empty list of strings")
        return
    rel = (steps.get(item.get("step")) or {}).get("text")
    text = _source_text(rel) if isinstance(rel, str) else None
    if text is None:
        problems.append(f"{where}: quoted, but step {item.get('step')} has no stored source text")
        return
    for q in quotes:
        if " ".join(q.lower().split()) not in text:
            problems.append(f"{where}: quote {q[:40]!r} is not in the stored source")


def cost(steps: list[dict]) -> dict:
    """What a case cost to research. 'ms' is present only for steps the fetch client made itself."""
    seen, repeats = set(), 0
    for s in steps:
        if s.get("tool") in guardrails.FETCH_TOOLS:
            key = str(s.get("target", "")).rstrip("/")
            repeats += key in seen and s.get("outcome") != "blocked"
            seen.add(key)
    outcomes = [s.get("outcome") for s in steps]
    return {"actions": len(steps), "useful": outcomes.count("hit") + outcomes.count("partial"),
            "misses": outcomes.count("miss"), "blocked": outcomes.count("blocked"), "repeat_reads": repeats,
            "by_hand": sum(s.get("tool") in {"OwnerBrowser", "GrokXSearch"} for s in steps),
            "timed_ms": sum(s["ms"] for s in steps if isinstance(s.get("ms"), (int, float)))}


def validate(ev: dict, case_id: str | None = None) -> list[str]:
    """Schema and integrity checks. Never raises; returns a list of problems (empty = clean)."""
    problems: list[str] = []
    for key in ("steps", "entities", "people", "excluded", "open_routes"):
        if not isinstance(ev.get(key), list):
            problems.append(f"missing or non-list section {key!r}")
    if problems:
        return problems
    if case_id is not None and ev.get("case_id") != case_id:
        problems.append(f"case_id {ev.get('case_id')!r} does not match the case {case_id!r}")
    if not isinstance(ev.get("input_source_read"), bool):
        problems.append("input_source_read must be true or false")
    if not _unit(ev.get("correlation_discount", 0.0)):
        problems.append("correlation_discount must be a number in [0, 1]")

    for s in ev["steps"]:
        missing = REQUIRED_STEP_KEYS - s.keys()
        if missing:
            problems.append(f"step {s.get('n')}: missing {sorted(missing)}")
        if s.get("outcome") not in OUTCOMES:
            problems.append(f"step {s.get('n')}: bad outcome {s.get('outcome')!r}")
    if [s.get("n") for s in ev["steps"]] != list(range(1, len(ev["steps"]) + 1)):
        problems.append("steps are not numbered 1..N in order")
    steps = {s.get("n"): s for s in ev["steps"]}

    entity_ids = [e.get("id") for e in ev["entities"]]
    if len(set(entity_ids)) != len(entity_ids) or None in entity_ids:
        problems.append("entity ids are missing or not unique")
    hard_linked = 0
    for e in ev["entities"]:
        types = [sig.get("type") for sig in e.get("signals", [])]
        if not types:
            problems.append(f"entity {e.get('id')}: no signals")
        if len(set(types)) != len(types):
            problems.append(f"entity {e.get('id')}: a signal type is repeated")
        hard_linked += any(t in score.HARD_ENTITY_SIGNALS for t in types)
        for sig in e.get("signals", []):
            if sig.get("type") not in score.ENTITY_SIGNALS:
                problems.append(f"entity {e.get('id')}: unknown signal {sig.get('type')}")
            _check_trace(sig, steps, f"entity {e.get('id')} signal {sig.get('type')}", problems)
            _check_quotes(sig, steps, f"entity {e.get('id')} signal {sig.get('type')}", problems)
    if hard_linked > 1:
        problems.append("more than one hard-linked entity: merge them or downgrade one")

    for p in ev["people"]:
        name = p.get("name")
        if not isinstance(name, str) or not name.strip():
            problems.append("person without a name")
            continue
        if any(tok in name for tok in NAME_NOISE):
            problems.append(f"person {name}: one person per record; put annotations in 'note'")
        if p.get("entity_id") not in entity_ids:
            problems.append(f"person {name}: unknown entity {p.get('entity_id')}")
        if not isinstance(p.get("name_complete"), bool):
            problems.append(f"person {name}: name_complete must be true or false")
        if p.get("role_type") not in score.SCORABLE_ROLE_TYPES | score.EXCLUDED_ROLE_TYPES:
            problems.append(f"person {name}: unknown role_type {p.get('role_type')!r}")
        if not p.get("evidence"):
            problems.append(f"person {name}: no evidence")
        for item in p.get("evidence", []):
            if item.get("tier") not in score.ROLE_TIERS:
                problems.append(f"person {name}: unknown tier {item.get('tier')}")
            if item.get("supports") not in (None, *score.ROLES):
                problems.append(f"person {name}: evidence 'supports' must be one of {score.ROLES}")
            if not item.get("origin"):
                problems.append(f"person {name}: evidence without an origin")
            if not _is_url(item.get("source")):
                problems.append(f"person {name}: evidence without a URL")
            _check_trace(item, steps, f"person {name} evidence", problems)
            _check_quotes(item, steps, f"person {name} evidence", problems)
        for c in p.get("contra", []):
            if c.get("type") not in score.CONTRA_SIGNALS:
                problems.append(f"person {name}: unknown contra signal {c.get('type')}")
            if c.get("role") not in (None, *score.ROLES):
                problems.append(f"person {name}: contra 'role' must be one of {score.ROLES}")
            if c.get("step") not in steps:
                problems.append(f"person {name}: contra item without a logged step")

    for x in ev["excluded"]:
        if x.get("step") not in steps:
            problems.append(f"excluded {x.get('name')}: 'step' does not reference a logged step")
    for r in ev["open_routes"]:
        stages = r.get("stages")
        if not r.get("origin") or not isinstance(stages, list) or not stages or not all(_unit(s.get("p")) for s in stages):
            problems.append(f"route {str(r.get('route'))[:30]}: needs an origin and stages with p in [0, 1]")
    for h in ev.get("hypotheses", []):
        if not _unit(h.get("probability")) or not h.get("statement"):
            problems.append("hypothesis needs a statement and a probability in [0, 1]")
    return problems


def rejected_case(case: dict, problems: list[str], compliance: dict | None = None) -> dict:
    """Fail closed: a log that is malformed or breaks the no-contact policy yields no answer."""
    return {"case_id": case.get("id"), "label": case.get("label", case.get("id")), "status": "rejected",
            "identified": False, "people": [], "entities": [], "findability": None,
            "validation_problems": problems,
            "compliance": compliance or {"actions": 0, "violations": [], "warnings": [], "pre_rule": []}}


def evaluate_case(case: dict, ev: dict) -> dict:
    problems = validate(ev, case["id"])                  # validate BEFORE anything reads the evidence
    hard_stop = [p for p in problems if "service provider" not in p]
    if hard_stop:
        return rejected_case(case, problems)
    compliance = guardrails.audit_log(ev["steps"])
    if compliance["violations"]:
        return rejected_case(case, problems, compliance)

    pre = classify.pre_research(case)
    post = classify.post_recon(ev)
    ent, unseen = score.entity_probabilities(ev["entities"], ev["input_source_read"])
    names = {e["id"]: e["name"] for e in ev["entities"]}

    people, excluded = [], list(ev["excluded"])
    for p in ev["people"]:
        if p["role_type"] in score.EXCLUDED_ROLE_TYPES or score.is_service_provider(p["name"]):
            excluded.append({"name": p["name"], "reason": f"excluded by rule ({p['role_type']})",
                             "source": p["evidence"][0]["source"], "step": p["evidence"][0]["step"]})
            continue
        by_role = score.role_probabilities(p["evidence"], p.get("contra"))
        p_role = max(by_role.values())                   # the brief asks for a founder OR an officer
        p_ent = ent[p["entity_id"]]["p"]
        conf = p_ent * p_role                            # band decided on the unrounded value
        people.append({
            "name": p["name"],
            "aliases": p.get("aliases", []),
            "note": p.get("note", ""),
            "role_type": p["role_type"],
            "role_claimed": p["role_claimed"],
            "entity": names[p["entity_id"]],
            "p_entity": p_ent,
            "p_role": round(p_role, 3),
            "confidence_by_role": {r: round(p_ent * v, 3) for r, v in by_role.items()},
            "confidence": round(conf, 3),
            "verdict": score.decide(conf, p["evidence"], p["name_complete"]),
            "name_complete": p["name_complete"],
            "evidence_classes": sorted({score.TIER_CLASS[i["tier"]] for i in p["evidence"]}),
            "contra": [c["type"] for c in p.get("contra", [])],
            "sources": [i["source"] for i in p["evidence"]],
        })
    people.sort(key=lambda r: (-r["confidence"], r["name"]))
    identified = any(p["verdict"] == "IDENTIFIED" for p in people)
    cited = [i for e in ev["entities"] for i in e["signals"]] + [i for p in ev["people"] for i in p["evidence"]]
    routes, discount = ev["open_routes"], ev.get("correlation_discount", 0.0)
    unattended = [r for r in routes if not r.get("needs_human") and not r.get("needs_paid")]

    return {
        "case_id": case["id"],
        "label": case["label"],
        "status": "ok",
        "pre_research": pre,
        "post_recon": post,
        "entities": [{"name": e["name"], **ent[e["id"]]} for e in ev["entities"]],
        "unseen_entity_share": unseen,
        "people": people,
        "excluded": excluded,
        "lookalikes": ev.get("lookalikes", []),
        "hypotheses": ev.get("hypotheses", []),
        "identified": identified,
        # None once identified: "can it be found?" has no meaning for a solved case.
        "findability": None if identified else score.findability(routes, discount),
        "findability_unattended": None if identified else score.findability(unattended, discount)["central"],
        "open_routes": [{**r, "p_end_to_end": round(score.route_p(r), 3)} for r in routes],
        "compliance": compliance,
        "cost": cost(ev["steps"]),
        "quotes": {"items": len(cited), "verified": sum("quotes" in i for i in cited)},
        "validation_problems": problems,
        "playbook": [r[0] for r in plan.playbook_for(pre["input_type"])],
    }


def run(data_dir: Path = ROOT / "data", out_dir: Path = ROOT / "out") -> list[dict]:
    cases = json.loads((data_dir / "cases.json").read_text(encoding="utf-8"))
    results = []
    for case in cases:                                   # one bad case must not sink the batch
        try:
            ev = json.loads((data_dir / "evidence" / f"{case['id']}.json").read_text(encoding="utf-8"))
            results.append(evaluate_case(case, ev))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            results.append(rejected_case(case, [f"{type(exc).__name__}: {exc}"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def summary(results: list[dict]) -> str:
    lines = []
    for r in results:
        if r.get("status") != "ok":
            lines.append(f"REJECTED  {r['label']}")
            lines += [f"    - {p}" for p in r["validation_problems"]]
            lines += [f"    - policy violation at step {v['n']}: {v['reason']}" for v in r["compliance"]["violations"]]
            continue
        top = r["people"][0] if r["people"] else None
        f = r["findability"]
        lines.append(
            f"ok        {r['label']}: identified={'yes' if r['identified'] else 'no'}; "
            + (f"top candidate {top['name']} {top['confidence']:.0%} ({top['verdict']}); " if top else "no candidate; ")
            + (f"findability {f['central']:.0%} (range {f['low']:.0%}-{f['high']:.0%}), "
               f"unattended {r['findability_unattended']:.0%}; " if f else "")
            + f"{r['compliance']['actions']} actions, {len(r['compliance']['violations'])} violations")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Score recorded evidence and write out/results.json.")
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--out", type=Path, default=ROOT / "out")
    args = ap.parse_args()
    results = run(args.data, args.out)
    print(summary(results))
    if any(r.get("status") != "ok" for r in results):
        raise SystemExit(2)                              # CI and batch runners must see the failure


if __name__ == "__main__":
    main()
