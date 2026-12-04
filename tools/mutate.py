"""Mutation check: does the test suite notice when the scoring or the guardrail is broken?

    python3 tools/mutate.py

Each mutation is one small, plausible bug. It is applied to a throwaway copy of the repo,
the suite is run there, and a mutation the suite still passes is a SURVIVOR: a hole in
the tests. Exit code is non-zero if any survive.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S, G, P = "founder_finder/score.py", "founder_finder/guardrails.py", "founder_finder/pipeline.py"
MUTATIONS = [  # (file, exact text, replacement)
    (S, "REPORT_THRESHOLD = 0.80", "REPORT_THRESHOLD = 0.50"),
    (S, "SNIPPET_CAP = 0.60", "SNIPPET_CAP = 1.00"),
    (S, "SAME_CLASS_DISCOUNT = 0.5 ", "SAME_CLASS_DISCOUNT = 1.0 "),
    (S, "NO_PRIMARY_CAP = 0.75", "NO_PRIMARY_CAP = 1.00"),
    (S, "MIN_INDEPENDENT_CLASSES = 2", "MIN_INDEPENDENT_CLASSES = 1"),
    (S, 'SELF_SUFFICIENT_TIERS = {"T1_gov_filing"}', 'SELF_SUFFICIENT_TIERS = {"T1_gov_filing", "T5_data_aggregator"}'),
    (S, "    if not name_complete:\n", "    if False:\n"),
    (S, 'if ev.get("seen_in") != "snippet"}', "}"),
    (S, "return 1.0 - prod(1.0 - w for w in weights) if weights else 0.0", "return min(1.0, sum(weights))"),
    (S, "p *= 1.0 - CONTRA_SIGNALS[c[\"type\"]]", "p *= 1.0"),
    (S, "base = 0.10 if n_soft == 0 else 0.40 if n_soft <= 3 else 0.60", "base = 0.60 if n_soft == 0 else 0.40 if n_soft <= 3 else 0.10"),
    (S, "p = raw[i] if hard[i] else min(raw[i], soft_pool * raw[i] / soft_total if soft_total else 0.0)", "p = raw[i]"),
    (S, '    "linked_from_input_page",\n}', '    "linked_from_input_page",\n    "name_tagline_product_city_match",\n}'),
    (S, "return prod(s[\"p\"] for s in route[\"stages\"])", "return max(s[\"p\"] for s in route[\"stages\"])"),
    (S, "against = [c for c in contra or [] if not ROLE_SCOPED or c.get(\"role\") in (None, r)]", "against = list(contra or [])"),
    (S, "ev = [i for i in evidence if not ROLE_SCOPED or i.get(\"supports\") in (None, r)]", "ev = list(evidence)"),
    (S, '"not_confirmed_at_source": 0.40,', '"not_confirmed_at_source": 0.00,'),
    (S, "return any(re.search(p, name, flags=re.I) for p in SERVICE_PROVIDER_PATTERNS)", "return False"),
    (G, 'if method.upper() not in {"GET", "HEAD"}:', 'if method.upper() not in {"GET", "HEAD", "POST"}:'),
    (G, "if parts.scheme.lower() not in ALLOWED_SCHEMES or not host:", "if not host:"),
    (G, '"cal.com": BOOKING, ', ""),
    (G, "            if tool not in HUMAN_TOOLS:", "            if False:"),
    (G, "isinstance(date, str) and date < CLOSED_SINCE", "True"),
    (G, "if key.lower() in DENY_QUERY_KEYS and value:", "if False:"),
    (G, 'and ".." not in t and', "and"),
    (G, "        if not last.allowed:\n            return Decision(False, f\"redirect", "        if False:\n            return Decision(False, f\"redirect"),
    (P, "    if compliance[\"violations\"]:\n        return rejected_case(case, problems, compliance)", "    if False:\n        return rejected_case(case, problems, compliance)"),
    (P, "if p[\"role_type\"] in score.EXCLUDED_ROLE_TYPES or score.is_service_provider(p[\"name\"]):", "if False:"),
    (P, 'elif step.get("outcome") in {"blocked", "miss"}:', "elif False:"),
]


def main() -> int:
    survivors = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pdf"))
        test = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]
        if subprocess.run(test, cwd=work, capture_output=True).returncode != 0:
            print("the unmutated suite fails; fix that first, a kill count would mean nothing")
            return 2
        for n, (rel, old, new) in enumerate(MUTATIONS, 1):
            path = work / rel
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print(f"{n:2d} STALE     {rel}: {old[:60]!r} no longer matches exactly once")
                survivors.append(n)
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            try:
                run = subprocess.run(test, cwd=work, capture_output=True, text=True)
            finally:
                path.write_text(original, encoding="utf-8")
            killed = run.returncode != 0
            survivors += [] if killed else [n]
            print(f"{n:2d} {'killed  ' if killed else 'SURVIVED'}  {rel}: {old[:50]!r} -> {new[:40]!r}")
    print(f"\n{len(MUTATIONS) - len(survivors)} of {len(MUTATIONS)} mutations killed")
    return 1 if survivors else 0


if __name__ == "__main__":
    raise SystemExit(main())
