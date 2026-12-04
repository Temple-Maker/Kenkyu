"""Run with: python3 -m unittest discover -s tests -v

Most tests below are the reproductions from reviews/review_engineering.md, turned into
regression tests. End-to-end tests write to a temporary directory, never to out/.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import http.server
import random
import threading
import time

from founder_finder import bench, classify, evaluate, fetch, fit, guardrails, pipeline, planner, report, score, simulate

ROOT = Path(__file__).resolve().parents[1]
T1, T2, T4, T5, T6, T7 = ("T1_gov_filing", "T2_first_party_states_role", "T4_self_reported_profile",
                          "T5_data_aggregator", "T6_first_party_implies_role", "T7_weak_inference")


def load(case_id: str) -> dict:
    return json.loads((ROOT / "data" / "evidence" / f"{case_id}.json").read_text(encoding="utf-8"))


KOTETSU_CASE = {"id": "case3_kotetsu", "label": "Kotetsu", "raw_input": {"name": "Kotetsu Robotics, Inc.", "file_number": "1", "state": "DE"}}


class Guardrails(unittest.TestCase):
    def test_blocks_contact_channels_including_known_bypasses(self):
        for target in ["mailto:founders@nautomic.co", " mailto:founders@nautomic.co", "tel:+15555550100", "skype:founder?chat",
                       "https://calendly.com/someone/intro", "https://meetings.hubspot.com/jane",
                       "https://www.linkedin.com/messaging/thread/1", "https://mail.google.com/mail/?view=cm&to=a@b.co",
                       "https://kotetsu.ai/contact?email=me@x.com&message=hello", "https://wa.me/15555550100?text=hi",
                       "https://forms.office.com/r/abc", "https://kotetsu.ai/gifts/checkout", "ftp://example.com/file"]:
            self.assertFalse(guardrails.check_action("WebFetch", target).allowed, target)

    def test_blocks_writes_unknown_tools_and_bad_input_without_raising(self):
        self.assertFalse(guardrails.check_action("WebFetch", "https://kotetsu.ai/contact/", "POST").allowed)
        self.assertFalse(guardrails.check_action("SendEmail", "https://example.com").allowed)
        self.assertFalse(guardrails.check_action("WebFetch", "https://example.com", None).allowed)
        self.assertFalse(guardrails.check_action("WebFetch", "").allowed)

    def test_does_not_over_block_research(self):
        self.assertTrue(guardrails.check_action("WebSearch", '"Checkout.com" founder CEO').allowed)
        for target in ["https://www.medical.com/team", "https://stripe.com/newsroom/information",
                       "https://techcrunch.com/2026/01/01/checkout-startup-raises", "https://example.com/pay-equity-report"]:
            self.assertTrue(guardrails.check_action("WebFetch", target).allowed, target)

    def test_flags_sensitive_reads(self):
        self.assertIn("never submit", guardrails.check_action("WebFetch", "https://kotetsu.ai/contact/").warning)
        for tool in ("WebFetch", "curl-GET", "Browser"):                     # automated tools are refused outright
            self.assertFalse(guardrails.check_action(tool, "https://www.linkedin.com/company/x/").allowed, tool)
        self.assertEqual(guardrails.check_action("WebSearch", '"Kotetsu Robotics"').warning, "")

    def test_registry_post_needs_an_explicit_allowlist_entry(self):
        url = "https://registry.example.gov/api/search"
        self.assertFalse(guardrails.check_action("WebFetch", url, "POST").allowed)
        guardrails.READ_ONLY_QUERY_ENDPOINTS.append(("registry.example.gov", "/api/search", "test"))
        try:
            self.assertTrue(guardrails.check_action("WebFetch", url, "POST").allowed)
            self.assertFalse(guardrails.check_action("WebFetch", "https://kotetsu.ai/api/search", "POST").allowed)
        finally:
            guardrails.READ_ONLY_QUERY_ENDPOINTS.clear()

    def test_audit_refuses_linkedin_except_a_dated_blocked_attempt_before_the_rule(self):
        step = {"n": 1, "tool": "WebFetch", "target": "https://www.linkedin.com/company/x/", "method": "GET", "outcome": "blocked"}
        self.assertEqual(len(guardrails.audit_log([step])["violations"]), 1)                       # undated: a violation
        self.assertEqual(len(guardrails.audit_log([{**step, "date": "2026-12-04"}])["violations"]), 1)
        self.assertEqual(len(guardrails.audit_log([{**step, "date": "2026-12-03", "outcome": "hit"}])["violations"]), 1)   # it read something
        old = guardrails.audit_log([{**step, "date": "2026-12-03"}])
        self.assertEqual((len(old["violations"]), len(old["pre_rule"])), (0, 1))
        booking = {**step, "target": "https://cal.com/team/x", "date": "2026-12-03"}               # other rules get no such grace
        self.assertEqual(len(guardrails.audit_log([booking])["violations"]), 1)

    def test_redirect_chain_and_malformed_steps(self):
        self.assertFalse(guardrails.check_redirect_chain("WebFetch", ["https://a.example/x", "mailto:a@b.co"]).allowed)
        self.assertFalse(guardrails.check_redirect_chain("WebFetch", ["https://a.example/x", "https://cal.com/t", "https://a.example/y"]).allowed)
        audit = guardrails.audit_log([{"tool": "WebFetch"}, {"n": 2, "tool": "SendEmail", "target": "mailto:a@b.co", "method": "POST"}])
        self.assertEqual(len(audit["violations"]), 2)


class HandAndLocalSteps(unittest.TestCase):
    def test_owner_browser_obeys_the_same_url_policy(self):
        self.assertTrue(guardrails.check_action("OwnerBrowser", "https://bizfileonline.sos.ca.gov/search/business").allowed)
        self.assertIn("LinkedIn", guardrails.check_action("OwnerBrowser", "https://www.linkedin.com/company/x/about/").warning)
        for target in ["https://cal.com/team/x", "https://www.linkedin.com/messaging/thread/1", "mailto:a@b.co"]:
            self.assertFalse(guardrails.check_action("OwnerBrowser", target).allowed, target)
        self.assertFalse(guardrails.check_action("OwnerBrowser", "https://example.com/form", "POST").allowed)

    def test_local_document_is_confined_to_the_sources_folder(self):
        self.assertTrue(guardrails.check_action("LocalDocument", "data/sources/filing.pdf").allowed)
        for target in ["data/sources/../../.env", "/etc/passwd", ".env", "https://example.com/a.pdf", "file:data/sources/a.pdf"]:
            self.assertFalse(guardrails.check_action("LocalDocument", target).allowed, target)
        self.assertFalse(guardrails.check_action("WebFetch", "data/sources/filing.pdf").allowed)

    def test_grok_search_is_a_search_and_cannot_write(self):
        self.assertTrue(guardrails.check_action("GrokXSearch", '"Kotetsu Robotics"').allowed)
        self.assertFalse(guardrails.check_action("GrokXSearch", "q", "POST").allowed)


class EntityScoring(unittest.TestCase):
    def test_tagline_product_match_is_soft_and_cannot_win_alone(self):
        self.assertNotIn("name_tagline_product_city_match", score.HARD_ENTITY_SIGNALS)
        p, unseen = score.entity_probabilities([{"id": "e", "signals": [{"type": "name_tagline_product_city_match"}]}], True)
        self.assertFalse(p["e"]["hard_link"])
        self.assertLessEqual(p["e"]["p"], 0.60)
        self.assertGreaterEqual(unseen, 0.4)
        lead = [{"tier": T2, "origin": "site", "seen_in": "page"}, {"tier": T4, "origin": "profile", "seen_in": "page"}]
        self.assertNotEqual(score.decide(p["e"]["p"] * score.role_probability(lead), lead, True), "IDENTIFIED")

    def test_lone_lookalike_cannot_win(self):
        p, unseen = score.entity_probabilities([{"id": "e", "signals": [{"type": "name_similar_only"}]}], True)
        self.assertLessEqual(p["e"]["p"], 0.12)
        self.assertGreaterEqual(unseen, 0.4)

    def test_unseen_share_never_shrinks_with_more_lookalikes(self):
        shares = [score.unseen_share(k, False) for k in range(0, 12)]
        self.assertEqual(shares, sorted(shares))

    def test_repeated_signal_counts_once(self):
        ents = [{"id": "e", "signals": [{"type": "location_consistent"}] * 10}]
        self.assertAlmostEqual(score.entity_probabilities(ents)[0]["e"]["raw"], 0.20)

    def test_hard_link_stands_and_soft_candidates_share_the_remainder(self):
        ents = [{"id": "a", "signals": [{"type": "registry_id_exact"}]}, {"id": "b", "signals": [{"type": "legal_name_exact"}]}]
        p, unseen = score.entity_probabilities(ents)
        self.assertGreaterEqual(p["a"]["p"], 0.99)
        self.assertLessEqual(p["a"]["p"] + p["b"]["p"] + unseen, 1.0 + 1e-9)


class RoleScoring(unittest.TestCase):
    def test_noisy_or(self):
        self.assertAlmostEqual(score.noisy_or([0.5, 0.5]), 0.75)
        self.assertEqual(score.noisy_or([]), 0.0)

    def test_origin_spellings_merge_and_best_item_wins(self):
        one = score.role_probability([{"tier": T5, "origin": "zoominfo"}])
        three = score.role_probability([{"tier": T5, "origin": o} for o in ("zoominfo", "ZoomInfo", "https://www.zoominfo.com/")])
        self.assertEqual(one, three)
        mixed = score.role_probability([{"tier": T7, "origin": "site"}, {"tier": T2, "origin": "site"}, {"tier": T7, "origin": "site"}])
        self.assertAlmostEqual(mixed, 0.90)

    def test_aggregators_alone_never_identify(self):
        agg = [{"tier": T5, "origin": o} for o in ("zoominfo", "rocketreach", "apollo", "visualvisitor")]
        p = score.role_probability(agg)
        self.assertLessEqual(p, score.NO_PRIMARY_CAP)
        self.assertNotEqual(score.decide(0.99 * p, agg, True), "IDENTIFIED")

    def test_second_origin_of_one_class_counts_half(self):
        two = [{"tier": T5, "origin": "zoominfo"}, {"tier": T5, "origin": "rocketreach"}]
        self.assertAlmostEqual(score.role_probability(two), score.noisy_or([0.50, 0.25]))

    def test_gate_ignores_snippets_and_non_government_single_sources(self):
        self.assertNotEqual(score.decide(0.95, [{"tier": T5, "origin": "zoominfo", "seen_in": "page"}], True), "IDENTIFIED")
        self.assertNotEqual(score.decide(0.95, [{"tier": T1, "origin": "sos", "seen_in": "snippet"}], True), "IDENTIFIED")
        snippets = [{"tier": T2, "origin": "site", "seen_in": "snippet"}, {"tier": T4, "origin": "profile", "seen_in": "snippet"}]
        self.assertNotEqual(score.decide(0.95, snippets, True), "IDENTIFIED")

    def test_no_primary_source_never_clears_the_bar_on_score(self):
        weak = [{"tier": t, "origin": o} for t, o in ((T4, "profile"), (T5, "zoominfo"), (T6, "site"), (T7, "guess"))]
        self.assertGreater(score.noisy_or([0.70, 0.50, 0.40, 0.15]), score.REPORT_THRESHOLD)   # uncapped, it would
        self.assertLess(score.role_probability(weak), score.REPORT_THRESHOLD)

    def test_snippet_evidence_is_capped(self):
        self.assertAlmostEqual(score.role_probability([{"tier": T2, "origin": "site", "seen_in": "snippet"}]), score.SNIPPET_CAP)

    def test_officer_and_founder_are_scored_separately(self):
        filing = {"tier": T1, "origin": "sos", "supports": "officer"}
        site = {"tier": T6, "origin": "site"}
        doubt = [{"type": "referent_mismatch", "role": "founder"}]
        by_role = score.role_probabilities([filing, site], doubt)
        self.assertAlmostEqual(by_role["officer"], score.noisy_or([0.95, 0.40]))       # the founder doubt does not touch it
        self.assertAlmostEqual(by_role["founder"], 0.40 * 0.85)                        # the filing does not support it
        self.assertEqual(score.role_probabilities([{"tier": T1, "origin": "sos", "supports": "officer"}])["founder"], 0.0)
        plain = score.role_probabilities([site], [{"type": "referent_mismatch"}])      # unscoped items count for both roles
        self.assertEqual(plain["officer"], plain["founder"])
        self.assertAlmostEqual(plain["officer"], score.role_probability([site], [{"type": "referent_mismatch"}]))

    def test_unconfirmed_relayed_claim_is_scored_down(self):
        lead = [{"tier": T6, "origin": "team page", "seen_in": "snippet"}]
        self.assertAlmostEqual(score.role_probability(lead, [{"type": "not_confirmed_at_source"}]), 0.40 * 0.60)

    def test_contra_evidence_lowers_the_score(self):
        ev = [{"tier": T6, "origin": "site"}]
        self.assertLess(score.role_probability(ev, [{"type": "referent_mismatch"}]), score.role_probability(ev))

    def test_decision_gate(self):
        single = [{"tier": T2, "origin": "site", "seen_in": "page"}]
        self.assertTrue(score.decide(0.89, single, True).startswith("PROBABLE"))
        two = single + [{"tier": T4, "origin": "profile", "seen_in": "page"}]
        self.assertEqual(score.decide(0.95, two, True), "IDENTIFIED")
        self.assertEqual(score.decide(0.94, [{"tier": T1, "origin": "sos", "seen_in": "page"}], True), "IDENTIFIED")
        self.assertEqual(score.decide(0.94, [{"tier": T1, "origin": "sos", "seen_in": "page"}], False), "PROBABLE: name incomplete")
        self.assertTrue(score.decide(0.7996, two, True).startswith("PROBABLE"))

    def test_service_providers(self):
        for name in ["LEGALINC CORPORATE SERVICES INC", "Republic Registered Agent Inc", "C T Corporation System",
                     "The Corporation Trust Company", "InCorp Services, Inc.", "LegalZoom.com, Inc.", "Resident Agents Inc."]:
            self.assertTrue(score.is_service_provider(name), name)
        self.assertFalse(score.is_service_provider("Jane Example"))


class Findability(unittest.TestCase):
    def test_dependent_stages_multiply(self):
        f = score.findability([{"origin": "a", "stages": [{"p": 0.8}, {"p": 0.75}]}])
        self.assertAlmostEqual(f["central"], 0.6)

    def test_range_brackets_central_and_discount_is_checked(self):
        routes = [{"origin": "a", "stages": [{"p": 0.15}]}, {"origin": "b", "stages": [{"p": 0.10}]}]
        f = score.findability(routes, 0.3)
        self.assertLessEqual(f["low"], f["central"])
        self.assertLessEqual(f["central"], f["high"])
        with self.assertRaises(ValueError):
            score.findability(routes, 1.5)


class Classification(unittest.TestCase):
    def test_input_types(self):
        self.assertEqual(classify.detect_input_type({"file_number": "1", "state": "DE"}), "registry_record")
        self.assertEqual(classify.detect_input_type({"url": "https://www.linkedin.com/company/x/"}), "linkedin_company_url")
        self.assertEqual(classify.detect_input_type({"url": "https://www.linkedin.com/in/jane"}), "linkedin_personal_url")
        self.assertEqual(classify.detect_input_type({"url": "https://example.com/?ref=linkedin.com/company/x"}), "website_domain")
        self.assertEqual(classify.detect_input_type({"url": "Nautomic.co"}), "website_domain")

    def test_generic_names(self):
        self.assertEqual(classify.name_distinctiveness("Freedom Benefit"), 0)
        self.assertEqual(classify.name_distinctiveness("Kotetsu Robotics, Inc."), 2)

    def test_no_strong_route_scores_harder_than_a_gated_one(self):
        ev = load("case3_kotetsu")
        gated = classify.post_recon(ev)["obstacle_points"]["best_route_gated_or_missing"]
        ev["open_routes"] = [r for r in ev["open_routes"] if score.route_p(r) < 0.5]
        self.assertGreater(classify.post_recon(ev)["obstacle_points"]["best_route_gated_or_missing"], gated)


class FailClosed(unittest.TestCase):
    def test_policy_violation_rejects_the_case(self):
        ev = load("case3_kotetsu")
        ev["steps"][2].update(tool="SendEmail", target="mailto:founder@x.example", method="POST")   # a step nothing cites
        self.assertEqual(pipeline.validate(ev, "case3_kotetsu"), [])       # so only the policy audit can reject it
        r = pipeline.evaluate_case(KOTETSU_CASE, ev)
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(len(r["compliance"]["violations"]), 1)
        self.assertFalse(r["identified"])

    def test_registered_agent_is_excluded_even_with_a_filing(self):
        ev = load("case3_kotetsu")
        ev["people"] = []
        ev["people"].append({"name": "C T Corporation System", "name_complete": True, "role_type": "registered_agent",
                             "role_claimed": "Agent", "entity_id": "kotetsu_site_org",
                             "evidence": [{"tier": T1, "origin": "sos", "source": "https://kotetsu.ai/gifts/", "step": 5, "seen_in": "page"}]})
        r = pipeline.evaluate_case(KOTETSU_CASE, ev)
        self.assertEqual(r["status"], "ok")
        self.assertNotIn("C T Corporation System", [p["name"] for p in r["people"]])
        self.assertIn("C T Corporation System", [x["name"] for x in r["excluded"]])
        self.assertFalse(r["identified"])

    def test_validator_reports_each_mutation_and_never_raises(self):
        base = load("case1_freedom_benefit")
        mutations = {
            "step without n": lambda e: e["steps"][0].pop("n"),
            "bad outcome": lambda e: e["steps"][0].update(outcome="maybe"),
            "unknown signal": lambda e: e["entities"][0]["signals"][0].update(type="vibes"),
            "unknown tier": lambda e: e["people"][0]["evidence"][0].update(tier="T9"),
            "unknown entity": lambda e: e["people"][0].update(entity_id="nope"),
            "unknown role scope": lambda e: e["people"][0]["contra"][0].update(role="janitor"),
            "unknown supports": lambda e: e["people"][0]["evidence"][0].update(supports="janitor"),
            "no origin": lambda e: e["people"][0]["evidence"][0].pop("origin"),
            "untraced evidence": lambda e: e["people"][0]["evidence"][0].update(step=999),
            "page evidence from another step": lambda e: e["people"][0]["evidence"][0].update(step=1),
            "page evidence from a blocked read": lambda e: e["steps"][e["entities"][0]["signals"][0]["step"] - 1].update(outcome="blocked"),
            "two people in one name": lambda e: e["people"][0].update(name="A Person (with B Person)"),
            "duplicate entity id": lambda e: e["entities"].append(copy.deepcopy(e["entities"][0])),
            "bad discount": lambda e: e.update(correlation_discount=1.5),
            "route without stages": lambda e: e["open_routes"][0].pop("stages"),
            "missing section": lambda e: e.pop("open_routes"),
            "wrong case id": lambda e: e.update(case_id="other"),
            "input_source_read missing": lambda e: e.pop("input_source_read"),
        }
        self.assertEqual(pipeline.validate(base, "case1_freedom_benefit"), [])
        for label, mutate in mutations.items():
            ev = copy.deepcopy(base)
            mutate(ev)
            self.assertTrue(pipeline.validate(ev, "case1_freedom_benefit"), label)

    def test_quotes_must_appear_in_the_stored_source(self):
        ev = load("case3_kotetsu")
        filing = ev["people"][0]["evidence"][0]
        self.assertIn("Carter Stambaugh", filing["quotes"])
        self.assertEqual(pipeline.validate(ev, "case3_kotetsu"), [])
        filing["quotes"] = ["Carter Stambaugh, Chief Executive Officer"]            # a plausible invention
        self.assertTrue(any("not in the stored source" in p for p in pipeline.validate(ev, "case3_kotetsu")))
        self.assertEqual(pipeline.evaluate_case(KOTETSU_CASE, ev)["status"], "rejected")
        ev = load("case3_kotetsu")
        ev["people"][0]["evidence"][1]["quotes"] = ["Carter"]                     # step 5 has no stored text
        self.assertTrue(any("no stored source text" in p for p in pipeline.validate(ev, "case3_kotetsu")))

    def test_cost_counts_repeat_reads_and_hand_steps(self):
        c = pipeline.cost(load("case3_kotetsu")["steps"])
        self.assertEqual((c["actions"], c["by_hand"]), (30, 3))
        self.assertGreaterEqual(c["repeat_reads"], 2)                              # the gifts page and the home page were read twice

    def test_missing_evidence_file_rejects_one_case_not_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            (data / "evidence").mkdir(parents=True)
            cases = json.loads((ROOT / "data" / "cases.json").read_text(encoding="utf-8"))
            (data / "cases.json").write_text(json.dumps(cases + [{"id": "ghost", "label": "Ghost", "raw_input": {}}]))
            for c in cases:
                (data / "evidence" / f"{c['id']}.json").write_text((ROOT / "data" / "evidence" / f"{c['id']}.json").read_text(encoding="utf-8"))
            results = pipeline.run(data, Path(tmp) / "out")
            self.assertEqual([r["status"] for r in results], ["ok", "ok", "ok", "rejected"])


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.results = {r["case_id"]: r for r in pipeline.run(ROOT / "data", cls.out)}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_logs_are_clean_compliant_and_fully_traced(self):
        for cid, r in self.results.items():
            self.assertEqual(r["status"], "ok", cid)
            self.assertEqual(r["validation_problems"], [], cid)
            self.assertEqual(r["compliance"]["violations"], [], cid)
        self.assertEqual([x["n"] for x in self.results["case1_freedom_benefit"]["compliance"]["pre_rule"]], [1])

    def test_only_kotetsu_is_reported(self):
        self.assertEqual({cid for cid, r in self.results.items() if r["identified"]}, {"case3_kotetsu"})

    def test_kotetsu_is_identified_by_the_government_filing(self):
        r = self.results["case3_kotetsu"]
        top = r["people"][0]
        self.assertEqual((top["name"], top["verdict"]), ("Carter Stambaugh", "IDENTIFIED"))
        self.assertGreater(top["confidence_by_role"]["officer"], 0.9)
        self.assertLess(top["confidence_by_role"]["founder"], 0.5)                 # nothing states "founder"
        self.assertIn("government", top["evidence_classes"])
        self.assertTrue(r["entities"][0]["hard_link"])
        self.assertIsNone(r["findability"])
        self.assertEqual(len(r["excluded"]), 3)                 # two agents and the agent's own employee
        self.assertTrue(all("Agent" in x["name"] or "Legalinc" in x["name"] for x in r["excluded"]))

    def test_kotetsu_without_the_filing_is_still_only_a_lead(self):
        ev = load("case3_kotetsu")
        ev["people"][0]["evidence"] = [i for i in ev["people"][0]["evidence"] if i["tier"] != T1]
        r = pipeline.evaluate_case(KOTETSU_CASE, ev)
        self.assertFalse(r["identified"])

    def test_lookalike_founders_are_never_candidates(self):
        r = self.results["case2_nautomic"]
        self.assertEqual(r["people"], [])
        self.assertEqual(len(r["hypotheses"]), 1)

    def test_soft_entity_link_keeps_every_candidate_a_lead(self):
        r = self.results["case1_freedom_benefit"]
        self.assertFalse(any(e["hard_link"] for e in r["entities"]))
        self.assertGreaterEqual(r["unseen_entity_share"], 0.4)
        self.assertEqual(len(r["people"]), 3)
        self.assertTrue(all(p["confidence"] < 0.2 and p["contra"] == ["not_confirmed_at_source"] for p in r["people"]))

    def test_rejected_lookalikes_carry_no_people(self):
        ev = load("case1_freedom_benefit")
        self.assertGreaterEqual(len(ev["lookalikes"]), 9)
        self.assertEqual({p["entity_id"] for p in ev["people"]}, {"freedom_hr_org"})

    def test_findability_is_ordered_and_bracketed(self):
        f = {cid: r["findability"] for cid, r in self.results.items() if r["findability"]}
        self.assertGreater(f["case1_freedom_benefit"]["central"], f["case2_nautomic"]["central"])
        for v in f.values():
            self.assertTrue(v["low"] <= v["central"] <= v["high"])

    def test_results_are_reproducible(self):
        first = (self.out / "results.json").read_text(encoding="utf-8")
        pipeline.run(ROOT / "data", self.out)
        self.assertEqual(first, (self.out / "results.json").read_text(encoding="utf-8"))

    def test_report_builds_with_no_placeholder_left(self):
        text = report.build(ROOT / "data", ROOT / "report" / "REPORT.template.md", self.out / "REPORT.md")
        self.assertNotIn("{{", text)
        self.assertIn("Kotetsu", text)
        self.assertIn("Rule switched off", text)
        with self.assertRaises(SystemExit):
            report.build(ROOT / "data", ROOT / "report" / "REPORT.template.md", self.out / "REPORT.md", self.out / "no-bench.json")


class Evaluation(unittest.TestCase):
    def test_name_matching(self):
        self.assertTrue(evaluate._same_person("Jane Q. Example", "Jane Example"))
        self.assertTrue(evaluate._same_person("Smith, Jane", "Jane Smith"))
        self.assertTrue(evaluate._same_person("José Álvarez", "Jose Alvarez"))
        self.assertFalse(evaluate._same_person("Jane Example", "John Example"))

    def test_aliases_and_missing_results(self):
        res = [{"case_id": "a", "status": "ok", "identified": True,
                "people": [{"name": "Jane Example", "aliases": ["Janet Example"], "confidence": 0.9, "verdict": "IDENTIFIED", "name_complete": True}]}]
        gold = [{"case_id": "a", "accepted_names": ["Janet Example"]}] + [{"case_id": f"gone{i}", "accepted_names": ["X Y"]} for i in range(9)]
        out = evaluate.evaluate(res, gold)
        self.assertEqual(out["cases"], 10)
        self.assertEqual(out["cases_without_result"], 9)
        self.assertAlmostEqual(out["coverage"], 0.1)
        self.assertEqual(out["precision"], 1.0)
        self.assertEqual(out["false_attribution_rate"], 0.0)

    def test_unreported_case_is_not_a_false_attribution(self):
        res = [{"case_id": "a", "status": "ok", "identified": False, "people": [{"name": "Carter", "confidence": 0.94, "name_complete": False}]}]
        self.assertEqual(evaluate.evaluate(res, [{"case_id": "a", "accepted_names": ["Carter Example"]}])["false_attribution_rate"], 0.0)

    def test_wrong_cofounder_counts_as_false_attribution(self):
        people = [{"name": n, "confidence": 0.9, "verdict": "IDENTIFIED", "name_complete": True} for n in ("Right Person", "Wrong Person")]
        res = [{"case_id": "a", "status": "ok", "identified": True, "people": people}]
        self.assertEqual(evaluate.evaluate(res, [{"case_id": "a", "accepted_names": ["Right Person"]}])["false_attribution_rate"], 1.0)

    def test_calibration_ignores_cases_without_a_candidate(self):
        res = [{"case_id": f"c{i}", "status": "ok", "identified": True,
                "people": [{"name": "A B", "confidence": 0.9, "verdict": "IDENTIFIED", "name_complete": True}]} for i in range(10)]
        res += [{"case_id": f"e{i}", "status": "ok", "identified": False, "people": []} for i in range(20)]
        gold = [{"case_id": f"c{i}", "accepted_names": ["A B"] if i < 6 else ["Z Z"]} for i in range(10)]
        gold += [{"case_id": f"e{i}", "accepted_names": []} for i in range(20)]
        out = evaluate.evaluate(res, gold)
        self.assertEqual(out["calibration_n"], 10)
        self.assertAlmostEqual(out["expected_calibration_error"], 0.3)

    def test_duplicate_gold_ids_raise(self):
        with self.assertRaises(ValueError):
            evaluate.evaluate([], [{"case_id": "a", "accepted_names": []}] * 2)


class _Site(http.server.BaseHTTPRequestHandler):
    hits: list = []
    in_flight: dict = {}          # port -> requests being served right now
    peak: dict = {"host": 0, "all": 0}
    gauge = threading.Lock()

    def do_GET(self):
        type(self).hits.append(self.path)
        if self.path.startswith("/slow"):
            port = self.server.server_port
            with self.gauge:
                self.in_flight[port] = self.in_flight.get(port, 0) + 1
                self.peak["host"] = max(self.peak["host"], self.in_flight[port])
                self.peak["all"] = max(self.peak["all"], sum(self.in_flight.values()))
            time.sleep(0.1)
            with self.gauge:
                self.in_flight[port] -= 1
        if self.path == "/robots.txt":
            return self._send(200, b"User-agent: *\nDisallow: /private\n")
        if self.path == "/to-booking":
            return self._send(302, b"", Location="https://cal.com/team/x")
        if self.path == "/moved":
            return self._send(301, b"", Location="/page")
        if self.headers.get("If-None-Match") == '"v1"':
            return self._send(304, b"")
        self._send(200, b"<html>Jane Example, Founder</html>", ETag='"v1"')

    def _send(self, code, body, **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FetchLayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Site.hits = []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = fetch.Fetcher(Path(self.tmp.name), min_interval=0.0)

    def test_reads_caches_revalidates_and_logs_itself(self):
        first, second = self.f.get(self.base + "/page"), self.f.get(self.base + "/page")
        self.assertEqual((first["outcome"], first["cache"], second["cache"], second["status"]), ("hit", False, True, 304))
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertIn(b"Jane Example", Path(first["text"]).read_bytes())
        log = [json.loads(line) for line in (Path(self.tmp.name) / "fetch_log.jsonl").read_text().splitlines()]
        self.assertEqual([s["n"] for s in log], [1, 2])
        self.assertTrue(all("ms" in s and s["method"] == "GET" for s in log))

    def test_redirect_to_a_booking_host_is_refused_before_it_is_requested(self):
        step = self.f.get(self.base + "/to-booking")
        self.assertEqual(step["outcome"], "blocked")
        self.assertIn("booking", step["reason"])
        self.assertTrue(self.f.get(self.base + "/moved")["final_url"].endswith("/page"))    # harmless redirects still work

    def test_denied_urls_robots_and_linkedin_never_reach_the_network(self):
        for url in ["https://cal.com/team/x", "mailto:a@b.co", "https://www.linkedin.com/company/x/", self.base + "/private/team"]:
            self.assertEqual(self.f.get(url)["outcome"], "blocked", url)
        self.assertNotIn("/private/team", _Site.hits)

    def test_get_many_is_parallel_across_hosts_and_serial_within_one(self):
        other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        _Site.peak.update(host=0, all=0)
        urls = [f"{base}/slow{i}" for i in range(3) for base in (self.base, f"http://127.0.0.1:{other.server_port}")]
        steps = self.f.get_many(urls)
        self.assertEqual([s["target"] for s in steps], urls)                      # order kept
        self.assertTrue(all(s["outcome"] == "hit" for s in steps))
        self.assertEqual(sorted(s["n"] for s in steps), list(range(1, 7)))        # log numbering survives threads
        self.assertEqual((_Site.peak["host"], _Site.peak["all"]), (1, 2))

    def test_replay_serves_the_cache_and_nothing_else(self):
        self.f.get(self.base + "/page")
        _Site.hits = []
        offline = fetch.Fetcher(Path(self.tmp.name), replay=True)
        self.assertEqual(offline.get(self.base + "/page")["outcome"], "hit")
        self.assertEqual(offline.get(self.base + "/other")["outcome"], "blocked")
        self.assertEqual(_Site.hits, [])


class Planner(unittest.TestCase):
    def test_priors_come_from_the_playbook_and_updates_move_them(self):
        pri = planner.priors("registry_record")
        self.assertAlmostEqual(pri["registry"][0] / sum(pri["registry"]), 0.85)
        self.assertEqual(planner.choose(pri, list(pri))[0], "registry")
        before = pri["registry"][0] / sum(pri["registry"])
        planner.update(pri["registry"], "miss")
        self.assertLess(pri["registry"][0] / sum(pri["registry"]), before)

    def test_stops_when_nothing_is_worth_an_action(self):
        case = {"id": "x", "raw_input": {"name": "X", "url": "https://x.example"}}
        steps = [{"n": i + 1, "tool": "WebFetch", "target": f"https://crt.sh/?q={i}", "outcome": "blocked"} for i in range(10)]
        out = planner.replay(case, {"case_id": "x", "steps": steps, "entities": [], "people": []})
        self.assertLess(out["planner_actions"], 10)
        self.assertIn("expected under", out["stopped_because"])

    def test_replay_reaches_the_deciding_step_using_only_logged_steps(self):
        case = json.loads((ROOT / "data" / "cases.json").read_text(encoding="utf-8"))[2]
        out = planner.replay(case, load("case3_kotetsu"))
        self.assertTrue(out["reached_deciding_step"])
        self.assertLessEqual(out["planner_actions"], out["logged_actions"])
        self.assertEqual(len(set(out["order"])), len(out["order"]))
        self.assertEqual(out, planner.replay(case, load("case3_kotetsu")))            # deterministic


class Benchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.evidence, cls.gold = simulate.generate(400, seed=1)
        cls.results = bench.run(cls.cases, cls.evidence)

    def test_simulated_evidence_is_schema_valid_and_seeded(self):
        self.assertEqual([p for e in self.evidence for p in pipeline.validate(e, e["case_id"])], [])
        self.assertEqual(simulate.generate(50, seed=7), simulate.generate(50, seed=7))
        self.assertNotEqual(simulate.generate(50, seed=7), simulate.generate(50, seed=8))

    def test_removing_the_gate_or_the_exclusion_costs_precision(self):
        rows = {r["rule_removed"]: r for r in bench.ablate(self.cases, self.evidence, self.gold)}
        base = rows["all rules on (shipped)"]
        self.assertGreater(rows["no service-provider exclusion"]["false_attribution_rate"], base["false_attribution_rate"])
        self.assertGreater(rows["no evidence gate"]["coverage"], base["coverage"])       # the gate trades coverage...
        self.assertGreaterEqual(rows["no evidence gate"]["false_attribution_rate"], base["false_attribution_rate"])  # ...for precision
        self.assertLess(rows["no officer / founder split"]["coverage"], base["coverage"])   # founder doubts would silence officers
        self.assertEqual(score.SNIPPET_CAP, 0.60)                    # patches are undone after each run

    def test_coverage_never_rises_with_the_threshold(self):
        cov = [r["coverage"] for r in bench.sweep(self.cases, self.evidence, self.gold)]
        self.assertEqual(cov, sorted(cov, reverse=True))
        self.assertEqual(score.VERDICT_BANDS[0], (score.REPORT_THRESHOLD, "IDENTIFIED"))

    def test_metrics_split_wrong_company_from_wrong_person_with_intervals(self):
        res = [{"case_id": "a", "status": "ok", "identified": True,
                "people": [{"name": "Other Founder", "entity": "Lookalike Co", "confidence": 0.9, "verdict": "IDENTIFIED"}]},
               {"case_id": "b", "status": "ok", "identified": True,
                "people": [{"name": "Wrong Staff", "entity": "True Co", "confidence": 0.9, "verdict": "IDENTIFIED"}]}]
        gold = [{"case_id": c, "accepted_names": ["Real Founder"], "entity": "True Co"} for c in "ab"]
        out = evaluate.evaluate(res, gold)
        self.assertEqual((out["wrong_company"], out["wrong_person"]), (1, 1))
        lo, hi = out["intervals_90pct"]["false_attribution_rate"]
        self.assertLessEqual(lo, hi)
        self.assertGreater(out["log_loss"], 1.0)

    def test_fit_recovers_known_weights(self):
        rng, true_w = random.Random(0), [1.5, -2.0, 0.7, -0.5]
        X = [(rng.randrange(2), rng.randrange(2), rng.randrange(3), 1) for _ in range(20000)]
        y = [rng.random() < fit.predict(true_w, x) for x in X]
        for got, want in zip(fit.fit(X, y, l2=0.0, iters=1500, lr=1.0), true_w):
            self.assertAlmostEqual(got, want, delta=0.15)

    def test_isotonic_is_monotone_and_fitted_model_is_not_worse_calibrated(self):
        cal = fit.isotonic([0.1, 0.2, 0.3, 0.4, 0.5, 0.6], [False, True, False, True, True, True])
        ys = [cal(x / 20) for x in range(21)]
        self.assertEqual(ys, sorted(ys))
        cv = fit.crossval(fit.rows(self.evidence, self.results, self.gold))
        self.assertLessEqual(cv["fitted_held_out"]["brier"], cv["hand_set_priors"]["brier"] + 0.02)


if __name__ == "__main__":
    unittest.main()
