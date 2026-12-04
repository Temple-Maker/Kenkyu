"""Render generated tables and build the report from a template.

    python3 -m founder_finder.report

The template holds the prose. Every number and table is a {{PLACEHOLDER}} filled from
results, and the build fails if a placeholder is left unfilled or a case was rejected.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from . import pipeline
from . import plan, planner
from . import score

ROOT = pipeline.ROOT


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(x * 100)}%"


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _link(url: str) -> str:
    if url.startswith(("http://", "https://")) and " " not in url:
        return f"<{url.replace('|', '%7C')}>"
    return "`" + _cell(url).replace("`", "'") + "`"


def find_text(r: dict) -> str:
    f = r["findability"]
    if f is None:
        return "n/a (identified)"
    if f["low"] == f["high"]:
        return pct(f["central"])
    return f"{pct(f['central'])} (range {pct(f['low'])} to {pct(f['high'])})"


def top(r: dict) -> dict | None:
    return r["people"][0] if r["people"] else None


def ranking(results: list[dict]) -> str:
    rows = ["| Rank | Case | Input type | Input completeness, prior (0-10) | Projected difficulty, prior | Automation obstacles (of 13) | Logged actions | hit / partial / miss / blocked | Best candidate | Findability | Findability, automation only |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    ordered = sorted(results, key=lambda r: (not r["identified"], -((r["findability"] or {}).get("central", 0.0))))
    for i, r in enumerate(ordered, 1):
        o, t = r["post_recon"]["outcomes"], top(r)
        best = f"{_cell(t['name'])}, {pct(t['confidence'])}" if t else "none"
        rows.append(f"| {i} | {r['label']} | `{r['pre_research']['input_type']}` | {r['pre_research']['completeness_0_10']} | "
                    f"{r['pre_research']['projected_difficulty']} | {r['post_recon']['automation_obstacles']} | "
                    f"{r['post_recon']['tool_calls']} | {o['hit']} / {o['partial']} / {o['miss']} / {o['blocked']} | "
                    f"{best} | {find_text(r)} | {pct(r['findability_unattended'])} |")
    return "\n".join(rows)


def candidates(r: dict) -> str:
    if not r["people"]:
        return "*No candidate was found, so there is nothing to score.*"
    rows = ["| Candidate | Role claimed | Organisation the evidence is about | P(entity) | P(role) | Confidence (founder or officer) | as officer | as founder | Verdict |",
            "|---|---|---|---|---|---|---|---|---|"]
    for p in r["people"]:
        rows.append(f"| {_cell(p['name'])} | {_cell(p['role_claimed'])} | {_cell(p['entity'])} | {pct(p['p_entity'])} | "
                    f"{pct(p['p_role'])} | **{pct(p['confidence'])}** | {pct(p['confidence_by_role']['officer'])} | "
                    f"{pct(p['confidence_by_role']['founder'])} | {p['verdict']} |")
    return "\n".join(rows)


def entities(r: dict) -> str:
    rows = ["| Candidate organisation | Raw match score | Hard link to input? | P(entity) |", "|---|---|---|---|"]
    for e in r["entities"]:
        rows.append(f"| {_cell(e['name'])} | {pct(e['raw'])} | {'yes' if e['hard_link'] else 'no'} | {pct(e['p'])} |")
    rows.append(f"| *A company not yet seen* | n/a | n/a | {pct(r['unseen_entity_share'])} |")
    return "\n".join(rows)


def hypotheses(r: dict) -> str:
    if not r["hypotheses"]:
        return "*None recorded.*"
    rows = ["| Hypothesis | Judged probability | Status | For | Against | Test that would settle it |", "|---|---|---|---|---|---|"]
    for h in r["hypotheses"]:
        rows.append(f"| {_cell(h['statement'])} | about {pct(h['probability'])} | {h.get('status', '')} | {_cell(h.get('for', ''))} | "
                    f"{_cell(h.get('against', ''))} | {_cell(h.get('test', ''))} |")
    return "\n".join(rows)


def trace(ev: dict) -> str:
    rows = ["| # | Stage | Tool | Query or URL | Outcome | What it told us |", "|---|---|---|---|---|---|"]
    for s in ev["steps"]:
        rows.append(f"| {s['n']} | {_cell(s['stage'])} | {_cell(s['tool'])} | {_link(s['target'])} | {s['outcome']} | {_cell(s['finding'])} |")
    return "\n".join(rows)


def routes(r: dict) -> str:
    rows = ["| Open route | Stages (chance each) | End to end | Needs | Why |", "|---|---|---|---|---|"]
    for o in sorted(r["open_routes"], key=lambda o: o["p_end_to_end"], reverse=True):
        needs = "a person, minutes" if o.get("needs_human") else "paid data feed" if o.get("needs_paid") else "automation"
        stages = "; then ".join(f"{_cell(s['what'])} ({pct(s['p'])})" for s in o["stages"])
        rows.append(f"| {_cell(o['route'])} | {stages} | {pct(o['p_end_to_end'])} | {needs} | {_cell(o['why'])} |")
    return "\n".join(rows)


def stages() -> str:
    rows = ["| # | Stage | What happens | Tool or module | Why it exists |", "|---|---|---|---|---|"]
    for s in plan.STAGES:
        rows.append(f"| {s['n']} | {s['stage']} | {s['does']} | `{s['tools']}` | {s['why']} |")
    return "\n".join(rows)


def playbook(input_type: str) -> str:
    rows = ["| Order | Route | Tool used in this run | Production alternative | Typical yield |", "|---|---|---|---|---|"]
    for i, (what, used, alt, yld) in enumerate(plan.playbook_for(input_type), 1):
        rows.append(f"| {i} | {what} | {used} | {alt} | {yld} |")
    return "\n".join(rows)


def weights() -> str:
    def table(head: str, items, extra=None) -> list[str]:
        out = [head, "|---|---|" + ("---|" if extra else "")]
        for k, v in items:
            out.append(f"| `{k}` | {v:.2f} |" + (f" {extra(k)} |" if extra else ""))
        return out
    a = table("| Entity-match signal | Weight | Hard link? |", sorted(score.ENTITY_SIGNALS.items(), key=lambda kv: -kv[1]),
              lambda k: "yes" if k in score.HARD_ENTITY_SIGNALS else "no")
    b = table("| Role-evidence tier | Weight | Evidence class |", score.ROLE_TIERS.items(), lambda k: score.TIER_CLASS[k])
    c = table("| Evidence against | Multiplies P(role) by one minus |", score.CONTRA_SIGNALS.items())
    d = ["| Confidence | Verdict before the evidence gate |", "|---|---|"] + [f"| >= {pct(f)} | {label} |" for f, label in score.VERDICT_BANDS]
    return "\n\n".join("\n".join(t) for t in (a, b, c, d))


def compliance(results: list[dict]) -> str:
    rows = ["| Case | Actions logged | Policy violations | Blocked attempts that predate a rule (disclosed) | Sensitive reads (allowed, flagged) | Log validation problems |", "|---|---|---|---|---|---|"]
    for r in results:
        c = r["compliance"]
        rows.append(f"| {r['label']} | {c['actions']} | {len(c['violations'])} | {len(c.get('pre_rule', []))} | {len(c['warnings'])} | {len(r['validation_problems'])} |")
    return "\n".join(rows)


def _table(head: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows])


def _p(x, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def bench_headline(b: dict) -> str:
    h, ci = b["headline"], b["headline"]["intervals_90pct"]
    span = lambda k, d=1: f"{_p(ci[k][0], d)} to {_p(ci[k][1], d)}" if ci[k] else "n/a"
    return _table(["Metric", "Value", "90% bootstrap interval"], [
        ["Cases (simulated)", h["cases"], ""],
        # Zero events: a bootstrap of zeros says "0 to 0", which is false comfort. Use the rule of three instead.
        ["Wrong name reported (false attribution rate)", _p(h["false_attribution_rate"], 2),
         span("false_attribution_rate", 2) if h["false_attribution_rate"] else f"none seen; under {_p(3 / h['cases'], 2)} at 95% (rule of three)"],
        ["Precision of reported names", _p(h["precision"]), span("precision")],
        ["Coverage (share of cases with a reported name)", _p(h["coverage"]), span("coverage")],
        ["Recall on cases with a public founder", _p(h["recall_on_findable"]), ""],
        ["Wrong answers: wrong company / wrong person", f"{h['wrong_company']} / {h['wrong_person']}", ""],
        ["Brier score, top candidates", f"{h['brier']:.3f}", ""],
        ["Log loss, top candidates", f"{h['log_loss']:.3f}", ""],
        ["Expected calibration error", f"{h['expected_calibration_error']:.3f}", " to ".join(f"{x:.3f}" for x in h["ece_90pct_interval"])]])


def bench_curve(b: dict) -> str:
    best = b["operating_point"]["best_threshold"]
    return _table(["Reporting bar", "Coverage", "Precision", "Wrong names per 1,000 cases", f"Utility (wrong name costs {b['operating_point']['wrong_name_cost']} misses)"],
                  [[f"{r['threshold']:.2f}" + (" (shipped)" if r["threshold"] == b["operating_point"]["shipped_threshold"] else "") + (" (best utility)" if r["threshold"] == best else ""),
                    _p(r["coverage"]), _p(r["precision"]), f"{1000 * r['false_attribution_rate']:.1f}", f"{r['utility']:+.4f}"] for r in b["risk_coverage"]])


def bench_ablation(b: dict) -> str:
    return _table(["Rule switched off", "Wrong names per 1,000 cases", "Change", "Coverage", "Change (points)"],
                  [[r["rule_removed"], f"{1000 * r['false_attribution_rate']:.1f}", f"{r.get('extra_wrong_names_per_1000', 0):+.1f}" if "extra_wrong_names_per_1000" in r else "",
                    _p(r["coverage"]), f"{r['extra_coverage_points']:+.1f}" if "extra_coverage_points" in r else ""] for r in b["ablation"]])


def bench_fit(b: dict) -> str:
    f = b["fitted_vs_priors"]
    rows = [[label, f[k]["brier"], f[k]["log_loss"], f[k]["ece"]] for label, k in
            (("Hand-set priors (shipped)", "hand_set_priors"), (f"Fitted logistic + isotonic, held out ({f['folds']} folds)", "fitted_held_out"))]
    weights = ", ".join(f"`{k}` {v:+.2f}" for k, v in f["weights_log_odds"].items())
    return _table([f"Model, {f['candidates']} candidates", "Brier", "Log loss", "Calibration error"], rows) + f"\n\nFitted log-odds weights: {weights}."


def bench_perf(b: dict) -> str:
    t = b["throughput"]
    return _table(["Scoring one case (validate, audit, classify, score)", "Value"], [
        ["Median", f"{t['p50_microseconds']} microseconds"], ["99th percentile", f"{t['p99_microseconds']} microseconds"],
        ["Throughput, one core", f"{t['cases_per_second']:,} cases per second"],
        ["Peak memory holding 500 results", f"{t['peak_kib_holding_500_results']:,} KiB"]])


def cost_table(results: list[dict]) -> str:
    return _table(["Case", "Actions", "Useful (hit or partial)", "Misses", "Blocked", "Repeat reads of one URL", "Done by hand", "Evidence items with a verified quote"],
                  [[r["label"], (c := r["cost"])["actions"], c["useful"], c["misses"], c["blocked"], c["repeat_reads"], c["by_hand"],
                    f"{r['quotes']['verified']} of {r['quotes']['items']}"] for r in results])


def planner_table(p: dict, labels: dict) -> str:
    return _table(["Case", "Actions logged", "Actions the planner needs", "Useful steps it keeps", "Why it stops"],
                  [[labels[r["case_id"]], r["logged_actions"], r["planner_actions"], r["useful_steps_kept"], r["stopped_because"]] for r in p["replay"]])


def route_rates(p: dict) -> str:
    return _table(["Route", "Actions", "Hit", "Partial", "Miss", "Blocked", "Useful rate"],
                  [[f"`{r['route']}`", r["actions"], r["hit"], r["partial"], r["miss"], r["blocked"], pct(r["useful_rate"])] for r in p["observed"]])


def build(data_dir: Path = ROOT / "data", template: Path = ROOT / "report" / "REPORT.template.md",
          out: Path = ROOT / "out" / "REPORT.md", bench_file: Path = ROOT / "out" / "bench.json") -> str:
    results = pipeline.run(data_dir, out.parent)
    if not bench_file.exists():
        raise SystemExit(f"report not built: {bench_file} is missing; run python3 -m founder_finder.bench first")
    b = json.loads(bench_file.read_text(encoding="utf-8"))
    routes_plan = planner.build(data_dir)
    rejected = [r["case_id"] for r in results if r.get("status") != "ok"]
    if rejected:
        raise SystemExit(f"report not built: rejected cases {rejected}; see results.json")
    by_id = {r["case_id"]: r for r in results}
    ev = {cid: json.loads((data_dir / "evidence" / f"{cid}.json").read_text(encoding="utf-8")) for cid in by_id}

    simple = {
        "RANKING": lambda: ranking(results), "COMPLIANCE": lambda: compliance(results),
        "STAGES": stages, "WEIGHTS": weights,
        "TOTAL_CALLS": lambda: str(sum(r["post_recon"]["tool_calls"] for r in results)),
        "THRESHOLD": lambda: pct(score.REPORT_THRESHOLD),
        "BENCH_HEADLINE": lambda: bench_headline(b), "BENCH_CURVE": lambda: bench_curve(b), "BENCH_ABLATION": lambda: bench_ablation(b),
        "BENCH_FIT": lambda: bench_fit(b), "BENCH_PERF": lambda: bench_perf(b), "COST": lambda: cost_table(results),
        "PLANNER": lambda: planner_table(routes_plan, {r["case_id"]: r["label"] for r in results}),
        "ROUTE_RATES": lambda: route_rates(routes_plan),
    }
    per_case = {
        "CANDIDATES": candidates, "ENTITIES": entities, "ROUTES": routes, "HYPOTHESES": hypotheses,
        "FIND": find_text,
        "FINDC": lambda r: pct(r["findability"]["central"]) if r["findability"] else "n/a",
        "FINDDEC": lambda r: f"{r['findability']['central']:.2f}" if r["findability"] else "null",
        "FINDU": lambda r: pct(r["findability_unattended"]),
        "CONF": lambda r: pct(top(r)["confidence"]) if top(r) else "none",
        "CONFOFF": lambda r: pct(top(r)["confidence_by_role"]["officer"]) if top(r) else "none",
        "CONFFOUND": lambda r: pct(top(r)["confidence_by_role"]["founder"]) if top(r) else "none",
        "CONFDEC": lambda r: f"{top(r)['confidence']:.2f}" if top(r) else "null",
        "LEAD": lambda r: f'"{top(r)["name"]}"' if top(r) and top(r)["confidence"] >= 0.20 else "null",
        "IDENT": lambda r: "true" if r["identified"] else "false",
        "UNSEEN": lambda r: pct(r["unseen_entity_share"]),
        "CALLS": lambda r: str(r["post_recon"]["tool_calls"]),
        "MISSES": lambda r: str(r["post_recon"]["outcomes"]["miss"]),
    }

    def fill(m: re.Match) -> str:
        key, _, arg = m.group(1).partition(":")
        if key in simple and not arg:
            return simple[key]()
        if key == "PLAYBOOK":
            return playbook(arg)
        if key == "TRACE":
            return trace(ev[arg])
        if key in per_case:
            return per_case[key](by_id[arg])
        raise KeyError(f"unknown placeholder {m.group(0)}")

    text = re.sub(r"\{\{([A-Z_]+(?::[a-z0-9_]+)?)\}\}", fill, template.read_text(encoding="utf-8"))
    if "{{" in text:
        raise SystemExit("report not built: an unfilled or malformed {{placeholder}} remains")
    out.write_text(text, encoding="utf-8")
    return text


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the report from the template and recorded evidence.")
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--template", type=Path, default=ROOT / "report" / "REPORT.template.md")
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "REPORT.md")
    a = ap.parse_args()
    build(a.data, a.template, a.out)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
