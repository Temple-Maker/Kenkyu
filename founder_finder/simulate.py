"""Seeded benchmark with known truth.

    python3 -m founder_finder.simulate --n 2000 --seed 0 --out data/bench

Emits evidence in the real schema (it must pass pipeline.validate unchanged) plus a gold
file, from the explicit noise model below. It measures how the scoring logic behaves
under THESE assumptions; it says nothing about real-world accuracy until the numbers
here are replaced by rates measured on a labelled set.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from . import score

# P(the person an item names really is the founder), given the item is about the true company.
TIER_RELIABILITY = {"T1_gov_filing": 0.97, "T2_first_party_states_role": 0.93, "T3_reputable_press": 0.85,
                    "T4_self_reported_profile": 0.70, "T5_data_aggregator": 0.50,
                    "T6_first_party_implies_role": 0.40, "T7_weak_inference": 0.15}
TIER_FREQUENCY = [0.08, 0.22, 0.12, 0.15, 0.20, 0.13, 0.10]      # how often each tier turns up
P_FINDABLE = 0.75            # the company names its founder somewhere public
P_LINK = {"hard": 0.55, "soft": 0.35, "unseen": 0.10}            # how the true company relates to the input
P_SNIPPET = 0.30
P_LOOKALIKE_HAS_FOUNDER = 0.60
P_SERVICE_PROVIDER = 0.10
P_NAME_INCOMPLETE = 0.05
P_FOUNDER_MENTIONED_APART = 0.15   # a page speaks of "the founder" separately from the person it names
ITEMS = ([0, 1, 2, 3, 4], [0.15, 0.30, 0.30, 0.15, 0.10])
LOOKALIKES = (list(range(7)), [0.35, 0.20, 0.15, 0.10, 0.10, 0.05, 0.05])
SOFT_TRUE = ["legal_name_exact", "distinctive_name_match", "name_tagline_product_city_match"]
SOFT_LOOKALIKE = (["name_similar_only", "name_contains_input_name", "location_consistent", "legal_name_exact"],
                  [0.45, 0.30, 0.15, 0.10])                      # 1 in 10 lookalikes is a convincing trap
TIERS = list(TIER_RELIABILITY)


def _case(rng: random.Random, i: int) -> tuple[dict, dict, dict]:
    cid, steps, people = f"sim{i:05d}", [], {}

    def cite(url: str, snippet: bool = False) -> dict:
        tool, target = ("WebSearch", f"query for {url}") if snippet else ("WebFetch", url)
        steps.append({"n": len(steps) + 1, "stage": "discover", "tool": tool, "method": "GET", "target": target,
                      "outcome": "hit", "finding": "simulated"})
        return {"source": url, "step": len(steps), "seen_in": "snippet" if snippet else "page"}

    def entity(eid: str, name: str, signals: list[str]) -> dict:
        return {"id": eid, "name": name,
                "signals": [{"type": t, "note": "simulated", **cite(f"https://{eid}-{k}.c{i}.example/")}
                            for k, t in enumerate(dict.fromkeys(signals))]}

    def item(name: str, eid: str, tier: str, role_type: str = "founder") -> None:
        origin = f"{score.TIER_CLASS[tier]}{rng.randrange(3)}.example"        # collisions exercise origin merging
        p = people.setdefault(name, {"name": name, "name_complete": rng.random() >= P_NAME_INCOMPLETE,
                                     "role_type": role_type, "role_claimed": role_type, "entity_id": eid,
                                     "evidence": [], "contra": []})
        scope = {"supports": "officer"} if tier == "T1_gov_filing" else {}    # filings name officers, never "founder"
        p["evidence"].append({"tier": tier, "origin": origin, "note": "simulated", **scope,
                              **cite(f"https://{origin}/{cid}/{len(steps)}", rng.random() < P_SNIPPET)})

    findable = rng.random() < P_FINDABLE
    link = rng.choices(list(P_LINK), list(P_LINK.values()))[0]
    founder, decoy, entities = f"Founder Sim{i}", f"Staff Sim{i}", []
    if link != "unseen":
        signals = ["registry_id_exact"] if link == "hard" else rng.sample(SOFT_TRUE, rng.choice([1, 1, 2]))
        entities.append(entity("true", f"True Co {i}", signals))
        for _ in range(rng.choices(*ITEMS)[0]):
            # A company that names nobody still attracts aggregator rows and guesses, all of them wrong.
            tier = rng.choices(TIERS, TIER_FREQUENCY)[0] if findable else rng.choice(TIERS[4:])
            item(founder if findable and rng.random() < TIER_RELIABILITY[tier] else decoy, "true", tier)
        if rng.random() < P_SERVICE_PROVIDER:                    # must be excluded by role type OR by name
            by_name = rng.random() < 0.5
            item(f"Sim{i} Registered Agent Inc" if by_name else f"Agent Sim{i}", "true", "T1_gov_filing",
                 "officer" if by_name else "registered_agent")
    for j in range(rng.choices(*LOOKALIKES)[0]):
        entities.append(entity(f"look{j}", f"Lookalike {j} of {i}", [rng.choices(*SOFT_LOOKALIKE)[0]]))
        if rng.random() < P_LOOKALIKE_HAS_FOUNDER:               # a real founder of the wrong company
            item(f"Lookalike{j} Sim{i}", f"look{j}", rng.choice(["T2_first_party_states_role", "T3_reputable_press", "T5_data_aggregator"]))
    if founder in people and decoy in people:                    # a primary source names someone else
        people[decoy]["contra"].append({"type": "names_someone_else_in_role", "step": people[founder]["evidence"][0]["step"]})

    if founder in people and rng.random() < P_FOUNDER_MENTIONED_APART:    # a doubt about "founder" only
        people[founder]["contra"].append({"type": "referent_mismatch", "role": "founder", "step": people[founder]["evidence"][0]["step"]})

    name = f"True Co {i}"
    case = {"id": cid, "label": cid, "raw_input": {"name": name, "url": f"https://true{i}.example"}}
    ev = {"schema_version": 2, "case_id": cid, "researched_on": "simulated", "input_source_read": link == "hard" or rng.random() < 0.5,
          "third_party_mentions": len(steps), "first_party_named_people": int(findable), "steps": steps, "entities": entities,
          "people": list(people.values()), "excluded": [], "lookalikes": [], "open_routes": [], "correlation_discount": 0.0}
    return case, ev, {"case_id": cid, "accepted_names": [founder] if findable else [], "entity": name}


def generate(n: int, seed: int = 0) -> tuple[list[dict], list[dict], list[dict]]:
    """n cases as (cases, evidence files, gold). Same seed, same output."""
    rng = random.Random(seed)
    cases, evidence, gold = zip(*(_case(rng, i) for i in range(n))) if n else ((), (), ())
    return list(cases), list(evidence), list(gold)


def main() -> None:
    ap = argparse.ArgumentParser(description="Write a simulated benchmark in the layout pipeline.run() reads.")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=Path("data/bench"))
    a = ap.parse_args()
    cases, evidence, gold = generate(a.n, a.seed)
    (a.out / "evidence").mkdir(parents=True, exist_ok=True)
    (a.out / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    (a.out / "gold.json").write_text(json.dumps(gold), encoding="utf-8")
    for c, e in zip(cases, evidence):
        (a.out / "evidence" / f"{c['id']}.json").write_text(json.dumps(e), encoding="utf-8")
    print(f"wrote {a.n} cases to {a.out}")


if __name__ == "__main__":
    main()
