"""Step 1: label and rank cases.

Two passes, kept separate on purpose:

  pre-research  -> scored from the input alone, before any tool call. A PRIOR, not a
                   validated predictor: in this run it ranked all three cases wrongly.
  post-recon    -> re-scored after reconnaissance, from what the log actually shows
                   (public footprint, name collisions, unread input, gated sources).

The report ranks on findability. These two scores explain why a case is hard.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import score

# Words too common to make a company name searchable on their own. A stop-gap: the
# measured signal is the number of distinct organisations an exact-name search returns.
GENERIC_TOKENS = {
    "freedom", "benefit", "benefits", "solutions", "group", "global", "capital", "partners",
    "services", "systems", "labs", "tech", "technologies", "digital", "health", "data",
    "first", "national", "american", "united", "premier", "advanced", "consulting",
    "liberty", "summit", "insurance", "advisors", "financial", "management", "holdings",
}


def detect_input_type(raw: dict) -> str:
    if raw.get("file_number") and raw.get("state"):
        return "registry_record"
    url = (raw.get("url") or "").strip()
    if url:
        parts = urlsplit(url if "://" in url else "https://" + url)
        host = (parts.hostname or "").lower()
        first = parts.path.strip("/").split("/")[0].lower() if parts.path.strip("/") else ""
        if host == "linkedin.com" or host.endswith(".linkedin.com"):
            if first == "company":
                return "linkedin_company_url"
            return "linkedin_personal_url"          # never fetched; needs its own handling
        return "website_domain"
    if raw.get("domain"):
        return "website_domain"
    return "name_only"


def name_distinctiveness(name: str) -> int:
    """0 = every word is generic, 1 = mixed, 2 = contains a coined or rare word."""
    tokens = [t for t in re.split(r"[^a-z]+", name.lower()) if t and t not in {"inc", "llc", "co", "corp", "ltd"}]
    if not tokens:
        return 0
    generic = sum(t in GENERIC_TOKENS for t in tokens)
    if generic == len(tokens):
        return 0
    return 2 if generic == 0 else 1


# What each input type gives you before any research (0 = none, 2 = strong):
#   entity_id       does the input pin down one legal entity?
#   people_surface  does this kind of source normally show people?
#   registry_path   is there a direct route to an officer filing?
#   tool_access     can automated tools read the source?
INPUT_PROFILE = {
    "registry_record":       dict(entity_id=2, people_surface=0, registry_path=1, tool_access=1),
    "website_domain":        dict(entity_id=2, people_surface=1, registry_path=0, tool_access=2),
    "linkedin_company_url":  dict(entity_id=1, people_surface=2, registry_path=0, tool_access=0),
    "linkedin_personal_url": dict(entity_id=0, people_surface=2, registry_path=0, tool_access=0),
    "name_only":             dict(entity_id=0, people_surface=0, registry_path=0, tool_access=2),
}


def pre_research(case: dict) -> dict:
    """Score a case from its input alone. Higher completeness = expected to be easier (max 10)."""
    itype = detect_input_type(case["raw_input"])
    dims = dict(INPUT_PROFILE[itype])
    dims["name_distinctiveness"] = name_distinctiveness(case["raw_input"].get("name", ""))
    completeness = sum(dims.values())
    return {
        "input_type": itype,
        "dimensions": dims,
        "completeness_0_10": completeness,
        "projected_difficulty": "low" if completeness >= 7 else "medium" if completeness >= 5 else "high",
    }


OBSTACLE_MAX = 13


def post_recon(evidence: dict) -> dict:
    """Re-score using what reconnaissance found. Higher = more obstacles to automation (0-13)."""
    steps = evidence["steps"]
    outcomes = [s["outcome"] for s in steps]
    footprint = evidence.get("third_party_mentions", 0)
    soft_collisions = sum(
        1 for e in evidence["entities"]
        if not any(s["type"] in score.HARD_ENTITY_SIGNALS for s in e["signals"]))
    input_unread = not evidence["input_source_read"]
    named_people_on_first_party = evidence.get("first_party_named_people", 0)
    strong = [r for r in evidence["open_routes"] if score.route_p(r) >= 0.5]
    best_route_gated = bool(strong) and all(r.get("needs_human") or r.get("needs_paid") for r in strong)

    points = {
        "no_third_party_footprint": 3 if footprint == 0 else 1 if footprint < 3 else 0,
        "competing_lookalike_entities": min(soft_collisions, 3),
        "input_source_unread": 2 if input_unread else 0,
        "company_names_nobody": 2 if named_people_on_first_party == 0 else 0,
        "best_route_gated_or_missing": 3 if not strong else 2 if best_route_gated else 0,
    }
    return {
        "tool_calls": len(steps),
        "outcomes": {k: outcomes.count(k) for k in ("hit", "partial", "miss", "blocked")},
        "third_party_mentions": footprint,
        "competing_entities": soft_collisions,
        "input_source_read": not input_unread,
        "obstacle_points": points,
        "automation_obstacles": sum(points.values()),
        "automation_obstacles_max": OBSTACLE_MAX,
    }
