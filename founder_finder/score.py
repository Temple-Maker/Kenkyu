"""Scoring. Every confidence number decomposes into named, inspectable weights.

    confidence(person holds role at the EXACT company) = P(entity) x P(role)

P(entity): is the organisation our evidence talks about the same legal entity as the input?
P(role):   given that organisation, does this person hold a founder/officer role there?

Supporting evidence is combined with noisy-OR: 1 - product(1 - w_i). Evidence AGAINST
multiplies the result down by (1 - w). A score alone never produces IDENTIFIED: decide()
also requires a complete name and either a government filing or two independent classes
of evidence.

The weights are PRIORS chosen by judgement, not fitted values. The report (section 8)
describes how to replace them with fitted log-odds once a labelled gold set exists.
"""
from __future__ import annotations

import re
from math import prod

REPORT_THRESHOLD = 0.80   # the single definition; pipeline.py and evaluate.py import it

# ---------------------------------------------------------------- entity match
ENTITY_SIGNALS = {
    "registry_id_exact": 0.99,                    # same state file number
    "exact_legal_name_same_jurisdiction": 0.97,   # states enforce name uniqueness
    "input_is_canonical_handle": 0.99,            # the input URL/domain IS this entity's own page
    "linked_from_input_page": 0.90,               # input page links to this site/record
    "legal_name_exact": 0.60,                     # exact legal name, jurisdiction unknown
    "distinctive_name_match": 0.50,               # rare coined name, no competing entity found
    # Soft by design: page name, tagline, product and city all agree but neither side links to the
    # other. Rated like an exact legal name of unknown jurisdiction; a small city-plus-product niche
    # can still hold two companies with one common name.
    "name_tagline_product_city_match": 0.60,
    "name_contains_input_name": 0.20,             # "Freedom Benefit Solutions" vs "Freedom Benefit"
    "timeline_consistent": 0.20,
    "location_consistent": 0.20,
    "name_similar_only": 0.12,                    # near-match, e.g. plural vs singular
}
HARD_ENTITY_SIGNALS = {
    "registry_id_exact",
    "exact_legal_name_same_jurisdiction",
    "input_is_canonical_handle",
    "linked_from_input_page",
}

# ------------------------------------------------------------------ role tiers
ROLE_TIERS = {
    "T1_gov_filing": 0.95,                 # state/SEC filing names the officer
    "T2_first_party_states_role": 0.90,    # company's own site/page: "X, Founder"
    "T3_reputable_press": 0.80,            # named outlet or accelerator directory
    "T4_self_reported_profile": 0.70,      # the person's own profile claims the role
    "T5_data_aggregator": 0.50,            # ZoomInfo, RocketReach, VisualVisitor...
    "T6_first_party_implies_role": 0.40,   # company names the person acting for it; role unstated
    "T7_weak_inference": 0.15,
}
# Tiers in the same class tend to copy each other, so they are not independent.
TIER_CLASS = {
    "T1_gov_filing": "government",
    "T2_first_party_states_role": "first_party",
    "T6_first_party_implies_role": "first_party",
    "T3_reputable_press": "press",
    "T4_self_reported_profile": "self_reported",
    "T5_data_aggregator": "aggregator",
    "T7_weak_inference": "inference",
}
SAME_CLASS_DISCOUNT = 0.5        # each further origin of one class counts half as much as the one before
SNIPPET_CAP = 0.60               # evidence read from a search snippet, not the page itself
NO_PRIMARY_CAP = 0.75            # ceiling on P(role) when no T1-T3 evidence exists
PRIMARY_TIERS = {"T1_gov_filing", "T2_first_party_states_role", "T3_reputable_press"}
CORROBORATING_TIERS = PRIMARY_TIERS | {"T4_self_reported_profile"}
SELF_SUFFICIENT_TIERS = {"T1_gov_filing"}
MIN_INDEPENDENT_CLASSES = 2      # "one source is a lead; two independent sources are a finding"

# Evidence against. Each multiplies P(role) by (1 - weight).
CONTRA_SIGNALS = {
    "names_someone_else_in_role": 0.50,    # a primary source names a different person as founder/officer
    "role_may_be_stale": 0.30,             # source is old; officers change
    # A relayed claim (search tool, aggregator) whose cited source was then read directly and did not
    # show the name. Stronger than a stale source, weaker than a source naming someone else.
    "not_confirmed_at_source": 0.40,
    "referent_mismatch": 0.15,             # same source refers to the role-holder separately from this name
    "may_not_be_a_person": 0.10,           # the name could be a persona, product or system
}

# Only these role types can be scored. Everything else is excluded by rule.
SCORABLE_ROLE_TYPES = {"founder", "officer", "director", "member_manager", "unknown"}
EXCLUDED_ROLE_TYPES = {"registered_agent", "incorporator", "organizer", "filer", "attorney"}

VERDICT_BANDS = [
    (REPORT_THRESHOLD, "IDENTIFIED"),
    (0.50, "PROBABLE: needs one more independent source"),
    (0.20, "LEAD ONLY: do not report as an identification"),
    (0.00, "NOT IDENTIFIED"),
]

# Second check behind role_type: names of registered agents and incorporation services.
SERVICE_PROVIDER_PATTERNS = [
    r"registered agent", r"resident agent", r"corporate services", r"incorporat", r"\blegalinc\b",
    r"c ?t corporation", r"corporation trust", r"cogency", r"corporation service company", r"\bcsc\b",
    r"harvard business services", r"northwest registered", r"stripe atlas", r"clerky", r"legalzoom",
    r"united states corporation agents", r"capitol (corporate )?services", r"incorp services",
    r"corporate creations", r"zenbusiness", r"united agent group", r"vcorp", r"telos legal",
]

for _table in (ENTITY_SIGNALS, ROLE_TIERS, CONTRA_SIGNALS):
    assert all(0.0 <= w <= 1.0 for w in _table.values()), "weights must be in [0, 1]"


def noisy_or(weights: list[float]) -> float:
    return 1.0 - prod(1.0 - w for w in weights) if weights else 0.0


def is_service_provider(name: str) -> bool:
    return any(re.search(p, name, flags=re.I) for p in SERVICE_PROVIDER_PATTERNS)


# ---------------------------------------------------------------- P(entity)
def unseen_share(n_soft: int, input_source_read: bool) -> float:
    """Chance the true entity is one we have NOT found, when nothing hard-links to the input.

    Set from data, never typed per case, and it never shrinks as more lookalikes turn up:
    more collisions mean a more common name, so more unseen companies, not fewer.
    """
    base = 0.10 if n_soft == 0 else 0.40 if n_soft <= 3 else 0.60
    return min(0.90, base + (0.0 if input_source_read else 0.10))


def entity_probabilities(entities: list[dict], input_source_read: bool = True) -> tuple[dict[str, dict], float]:
    """P(entity) for each candidate organisation, plus the share left for an unseen one.

    A hard-linked candidate keeps its raw noisy-OR score. Soft candidates COMPETE: they
    split what the hard link and the unseen share leave over, in proportion to their raw
    scores, and competition may shrink a score but never inflate it.
    """
    raw, hard = {}, {}
    for e in entities:
        types = sorted({s["type"] for s in e["signals"]})          # a signal type counts once per entity
        raw[e["id"]] = noisy_or([ENTITY_SIGNALS[t] for t in types])
        hard[e["id"]] = any(t in HARD_ENTITY_SIGNALS for t in types)
    best_hard = max((raw[i] for i in raw if hard[i]), default=0.0)
    soft_ids = [i for i in raw if not hard[i]]
    soft_total = sum(raw[i] for i in soft_ids)
    unseen = unseen_share(len(soft_ids), input_source_read)
    soft_pool = (1.0 - best_hard) * (1.0 - unseen)
    out = {}
    for e in entities:
        i = e["id"]
        p = raw[i] if hard[i] else min(raw[i], soft_pool * raw[i] / soft_total if soft_total else 0.0)
        out[i] = {"p": round(p, 3), "raw": round(raw[i], 3), "hard_link": hard[i]}
    unseen_effective = max(0.0, 1.0 - best_hard - sum(out[i]["p"] for i in soft_ids))
    return out, round(unseen_effective, 3)


# ------------------------------------------------------------------ P(role)
def _origin_key(origin: str) -> str:
    """'ZoomInfo', 'zoominfo.com' and 'https://www.zoominfo.com/' are one origin."""
    o = re.sub(r"^[a-z]+://", "", str(origin).strip().lower()).split("/")[0]
    o = o[4:] if o.startswith("www.") else o
    return re.sub(r"\.(com|co|io|ai|net|org)$", "", o)


def role_probability(evidence: list[dict], contra: list[dict] | None = None) -> float:
    """Noisy-OR across independent origins, discounted within a class, reduced by contra items.

    `origin` is the underlying source of the fact. Within one origin only the best item
    counts. Further origins of the same class (two aggregators, say) count at half weight
    each. Snippet-only evidence is capped. Without any primary source the total is capped.
    """
    best_per_origin: dict[str, tuple[float, str]] = {}
    for ev in evidence:
        w = ROLE_TIERS[ev["tier"]]
        if ev.get("seen_in") == "snippet":
            w = min(w, SNIPPET_CAP)
        key = _origin_key(ev["origin"])
        best_per_origin[key] = max(best_per_origin.get(key, (0.0, "")), (w, TIER_CLASS[ev["tier"]]))
    by_class: dict[str, list[float]] = {}
    for w, cls in best_per_origin.values():
        by_class.setdefault(cls, []).append(w)
    weights = []
    for ws in by_class.values():                      # strongest origin in full, the rest discounted
        weights += [w * SAME_CLASS_DISCOUNT ** k for k, w in enumerate(sorted(ws, reverse=True))]
    p = noisy_or(weights)
    if not {ev["tier"] for ev in evidence} & PRIMARY_TIERS:
        p = min(p, NO_PRIMARY_CAP)
    for c in contra or []:
        p *= 1.0 - CONTRA_SIGNALS[c["type"]]
    return p


ROLES = ("officer", "founder")
ROLE_SCOPED = True               # bench.py switches this off to measure what scoping buys


def role_probabilities(evidence: list[dict], contra: list[dict] | None = None) -> dict[str, float]:
    """P(officer) and P(founder), scored separately.

    A filing that says "officer" is not evidence of "founder", and a doubt about "founder"
    is not a doubt about "officer". Evidence may say which role it `supports` and a contra
    item which `role` it disputes; an item that says neither counts for both, so unscoped
    evidence scores exactly as it did before roles were split.
    """
    out = {}
    for r in ROLES:
        ev = [i for i in evidence if not ROLE_SCOPED or i.get("supports") in (None, r)]
        against = [c for c in contra or [] if not ROLE_SCOPED or c.get("role") in (None, r)]
        out[r] = role_probability(ev, against) if ev else 0.0
    return out


# ------------------------------------------------------------------ verdicts
def verdict(confidence: float) -> str:
    for floor, label in VERDICT_BANDS:
        if confidence >= floor:
            return label
    return VERDICT_BANDS[-1][1]


def decide(confidence: float, evidence: list[dict], name_complete: bool) -> str:
    """Verdict after the evidence gate. A score alone can never produce IDENTIFIED."""
    label = verdict(confidence)
    if label != "IDENTIFIED":
        return label
    if not name_complete:
        return "PROBABLE: name incomplete"
    tiers = {ev["tier"] for ev in evidence if ev.get("seen_in") != "snippet"}
    classes = {TIER_CLASS[t] for t in tiers & CORROBORATING_TIERS}
    if tiers & SELF_SUFFICIENT_TIERS or len(classes) >= MIN_INDEPENDENT_CLASSES:
        return label
    return VERDICT_BANDS[1][1]


# --------------------------------------------------------------- findability
def route_p(route: dict) -> float:
    """End-to-end chance that this route NAMES a founder or officer.

    A route is a chain of dependent stages (resolve the company, then find the person).
    Dependent stages multiply; they are never OR-ed as if they were alternatives.
    """
    return prod(s["p"] for s in route["stages"])


def findability(open_routes: list[dict], correlation_discount: float = 0.0) -> dict | None:
    """Chance that an identification IS possible, as a central value with a range.

    low     = best single route (as if every route failed together)
    high    = noisy-OR across origins (as if routes were independent)
    central = high x (1 - correlation_discount), never below low
    """
    if not 0.0 <= correlation_discount <= 1.0:
        raise ValueError(f"correlation_discount must be in [0, 1], got {correlation_discount!r}")
    if not open_routes:
        return {"central": 0.0, "low": 0.0, "high": 0.0}
    best: dict[str, float] = {}
    for r in open_routes:
        best[r["origin"]] = max(best.get(r["origin"], 0.0), route_p(r))
    low, high = max(best.values()), noisy_or(list(best.values()))
    central = max(low, high * (1.0 - correlation_discount))
    return {"central": round(central, 3), "low": round(low, 3), "high": round(high, 3)}
