# Engineering review: founder_finder v0.2.0

Reviewer: independent, did not write the code. Reviewed 3 December 2026.

How this was checked: every module was read and run. Each defect below was reproduced against the unmodified code. The patches in Appendix A were applied to a copy of the project in a temp directory: the 15 existing tests pass against the patched copy, and `out/results.json` scores are identical for all three cases. The only visible change to the built report is one cell (Freedom Benefit "sensitive reads" goes from 0 to 1, see bug 3). No project file was modified apart from this review. Note that the run command itself rewrites `out/` (byte-identical content).

Not verified: anything that needs live retrieval. No retrieval module exists, so nothing about throughput, provider behaviour or LLM extraction quality could be measured.

## Verdict

The design split is right (logged retrieval, deterministic everything else) and the three verdicts in the report are appropriately conservative, but the safety and scoring claims are stronger than the code. The pipeline does not fail closed: a log that records a POST to a `mailto:` address and names a registered agent as the officer comes out as "Identified: yes" with exit code 0, and one omitted field (`unseen_entity_mass`) turns a lone lookalike company into a 100% entity match. The guardrail is a substring denylist that nothing calls before an action runs; it lets through common contact channels and blocks legitimate research (any search containing "checkout", any page on `medical.com`). The evaluation harness would score the report's own correct answers as wrong, and 7 of 9 faults I injected leave the test suite green. All of this is fixable in about a day with the patches below, and none of it calls for a rewrite or a different language.

## Bugs and defects

Reproductions run from the project root. Patches are excerpts; complete verified diffs are in Appendix A.

### 1. Pipeline does not fail closed (high)

A policy violation or a validation problem is recorded in `results.json` and then ignored. The case is still scored, can be marked identified, and the process exits 0. `guardrails.audit_log` and `validate` run last, after scoring.

Reproduction: a case whose only step is `{"tool": "SendEmail", "target": "mailto:founder@x.example", "method": "POST"}` and whose only person is "C T Corporation System" with a `T1_gov_filing` item.

```
$ python3 -m founder_finder.pipeline --data /tmp/d --out /tmp/o; echo exit=$?
Identified: **yes**. Findability: **0%**. Compliance: 1 actions, 1 violations, 0 sensitive reads. Validation problems: 1.
exit=0
```

This contradicts the report (§7 rule 3: "removed by pattern before scoring, and the validator fails the run") and README ("enforces read-only GETs").

Patch (`pipeline.evaluate_case`, `pipeline.main`):

```python
def evaluate_case(case: dict, ev: dict) -> dict:
    problems = validate(ev, case["id"])              # validate BEFORE anything reads the evidence
    hard_stop = [p for p in problems if "service provider" not in p]
    if hard_stop:
        return rejected_case(case, problems)
    compliance = guardrails.audit_log(ev["steps"])
    if compliance["violations"]:
        return rejected_case(case, problems, compliance)
    ...
    for p in ev["people"]:
        if score.is_service_provider(p["name"]):     # excluded by rule, not just reported
            excluded.append({"name": p["name"], "reason": "service provider (pattern match)",
                             "source": p["evidence"][0]["source"]})
            continue

# main()
    if any(r.get("status") != "ok" for r in results):
        raise SystemExit(2)
```

After the patch the same input prints `## Bad (REJECTED)` and exits 2.

### 2. A lone weak lookalike gets P(entity) = 100% (high)

`entity_probabilities` divides each soft score by the sum of all scores plus `unseen_mass`. With one candidate and no unseen mass the denominator equals the numerator. `pipeline.py` defaults a missing `unseen_entity_mass` to 0.0. The normalisation also inflates: it can raise a score above its raw value.

```
$ python3 -c "
from founder_finder import score
print(score.entity_probabilities([{'id':'e','signals':[{'type':'name_similar_only'}]}], 0.0))
print(score.entity_probabilities([{'id':'e','signals':[{'type':'name_similar_only'}]}], 0.05))"
{'e': {'p': 1.0, 'raw': 0.12, 'hard_link': False}}
{'e': {'p': 0.706, 'raw': 0.12, 'hard_link': False}}
```

End to end, one `name_similar_only` entity plus one first-party "Founder" page gives confidence 0.90, verdict IDENTIFIED, `identified: true`, zero validation problems. This is exactly the failure the docstring says the function prevents. The test named `test_soft_candidates_compete_and_cannot_win_alone` only tests two candidates with unseen mass 0.4.

Patch (`score.entity_probabilities`): competition may shrink a score but never inflate it, and soft candidates share only what a hard-linked candidate leaves.

```python
    best_hard = max((raw[i] for i in raw if hard[i]), default=0.0)
    soft_total = sum(raw[i] for i in raw if not hard[i]) + unseen_mass
    soft_scale = (1.0 - best_hard) / max(1.0, soft_total)
    ...
        p = raw[i] if hard[i] else raw[i] * soft_scale
```

Freedom Benefit is unchanged (its total is 1.08, already above 1). The lone lookalike now gets 0.12.

### 3. The guardrail is not in the execution path, and cited sources are not in the log (high)

`guardrails.py` says "Every planned action passes through check_action() BEFORE it runs". Nothing calls `check_action` except `audit_log`, which replays a log the agent wrote about itself. The audit assumes `GET` when a step has no `method`, and no step in `data/evidence/` records one. So the audit proves the log is self-consistent; it cannot prove what was sent.

The log is also not the full record of what was read:

| Case | Citations whose URL is not a logged step target |
|---|---|
| case1_freedom_benefit | 10 of 10 (7 distinct URLs) |
| case2_nautomic | 0 of 2 |
| case3_kotetsu | 2 of 7 (one is the literal string `search`) |

In case 1 two items are tiered `T2_first_party_states_role` ("Company's About page says...") for pages the log never fetched. Either the pages were read and not logged, or the claim comes from a search snippet and the tier is overstated. One entity signal cites a personal `linkedin.com/in/` profile URL. The report's "Evidence items carrying a source URL: 100% (validator passes)" and "full log was replayed" are true only in the narrow sense that strings starting with `http` exist.

Related: step 1 of case 1 is an automated `WebFetch` of `linkedin.com/company/...`. The tool refused it. The guardrail allows it without a warning, while §11 of the report says scraping LinkedIn "should not be the plan".

Patch, in two parts.

Today: surface the gap and flag LinkedIn (Appendix A.3 `untraced_sources`, A.1 `SENSITIVE_HOSTS`). After the patch `results.json` lists 7 untraced URLs for case 1 and 2 for case 3, and the compliance table shows 1 sensitive read for Freedom Benefit. §5.4 prose needs one sentence added. Then add `"step": <n>` and `"seen_in": "page" | "snippet"` to every evidence item, make the validator require them, and re-tier snippet-only claims.

With the retrieval module: the guardrail goes inside the one HTTP client that every provider uses. Automatic redirects off; every hop passes `check_redirect_chain`. The step log is written by the client, not by the agent. Decide whether `linkedin.com` is deny (my recommendation, once a licensed provider is wired in) or warn.

### 4. Guardrail bypasses (high)

The policy is a list of substring regexes on the raw target. Everything not listed is allowed.

```
$ python3 -c "
from founder_finder.guardrails import check_action as c
for t in [' mailto:founders@nautomic.co','https://mail.google.com/mail/?view=cm&to=founders@nautomic.co',
          'https://meetings.hubspot.com/jane','https://kotetsu.ai/contact?email=me@x.com&message=hello',
          'https://wa.me/15555550100?text=hi','skype:founder?chat','https://forms.office.com/r/abc']:
    print(c('WebFetch', t).allowed, t)"
True  mailto:founders@nautomic.co
True https://mail.google.com/mail/?view=cm&to=founders@nautomic.co
True https://meetings.hubspot.com/jane
True https://kotetsu.ai/contact?email=me@x.com&message=hello
True https://wa.me/15555550100?text=hi
True skype:founder?chat
True https://forms.office.com/r/abc
```

The first passes because a leading space defeats `^mailto:`. The third passes because the pattern is `hubspot\.com/meetings`. The fourth is a form submission sent as a GET and is not even flagged as sensitive.

Also allowed with no warning: `/contact?ref=nav`, `/contact.html`, `/Contact-Us` (the sensitive pattern is anchored to `/contact/?$`), `t.me`, `x.com/compose/post`, `facebook.com/messages`, `github.com/.../issues/new`, `ftp://`, link shorteners, and `ReadFile` on any local path. `method=None` raises `AttributeError`; a step without `n` raises `KeyError` inside the audit, so a malformed violating step crashes the audit instead of being reported.

Patch: replace the denylist-on-a-string with parsed-URL rules (complete file in Appendix A.1).

- Scheme allowlist: only `http` and `https`. That covers `mailto:`, `tel:`, `sms:`, `skype:`, `file:`, `ftp:` and anything not yet thought of.
- Host rules match the parsed hostname or its subdomains, never a substring.
- Path rules match whole segments (`checkout`, `donate`, `pay`, `subscribe`, `unsubscribe`, `rsvp`).
- Any query parameter named `email`, `message`, `body`, `subject`, `phone` and similar with a value is a form submission and is denied.
- Never raises; malformed steps are violations.

All of the URLs above are denied after the patch. Known remaining gaps: shorteners and open redirects (needs the per-hop check in the fetch layer), and any booking or form host not on the list. A denylist of hosts cannot be complete. The scheme allowlist, the query-key rule and the per-hop check are what make it tolerable.

### 5. The evaluation harness scores correct answers as wrong (high)

`evaluate._norm` lowercases and strips full stops, then requires string equality. The evidence files put annotations and second people into `name`:

- `"[co-founder A] (with [co-founder B])"`
- `"Dimitris Koutentakis and Emile Germonpre (Atomarine founders; tested and rejected)"`
- `"Carter (surname or given name unknown)"`
- `"[first name] ([full first name]) [surname]"`

```
$ python3 -c "
import json; from founder_finder.evaluate import evaluate
res=json.load(open('out/results.json'))
print(evaluate(res,[{'case_id':'case1_freedom_benefit','accepted_names':['[co-founder A]','[co-founder B]']}],threshold=0.1))"
{'cases': 1, 'coverage': 1.0, 'precision': 0.0, 'false_attribution_rate': 1.0, ...}
```

A correct top candidate is counted as a false attribution. `José Álvarez` vs `Jose Alvarez`, `Smith, Jane` vs `Jane Smith`, `Jane Q. Example` vs `Jane Example` and `Jane Example Jr.` vs `Jane Example` also fail to match.

Patch: (a) data: one person per record, a clean `name`, annotations in a `note` field, and the validator rejects `(`, ` and `, `;` in `name`; (b) code: accent-fold, drop bracketed text and suffixes, compare first and last tokens (Appendix A.4 `_norm`, `_same_person`). Nicknames (Chris/Christopher) are deliberately not matched; put them in the gold file's `accepted_names`.

### 6. Guardrail over-blocks legitimate research (medium)

The same regexes run against search queries and match inside unrelated hostnames and words.

```
$ python3 -c "
from founder_finder.guardrails import check_action as c
print(c('WebSearch','\"Checkout.com\" founder CEO').reason)
print(c('WebFetch','https://www.medical.com/team').reason)
print(c('WebFetch','https://stripe.com/newsroom/information').reason)"
payments create a record the company sees
meeting booking is contact
payments create a record the company sees
```

The second is `cal\.com/` matching inside `medical.com/`.

Also denied: any search or URL containing "checkout" (including a TechCrunch article and an EDGAR company search), `/pay-equity-report`, `dropbox.com/messages` (matches `x\.com/messages`), and any search query naming Typeform, Calendly, Tally or Stripe. At thousands of companies this silently drops whole companies (anyone in payments, scheduling or forms) and every `*cal.com` domain.

Patch: same file as bug 4. Search queries are exempt from URL rules, because a query reaches the search provider and nobody else. After the patch 13 of the 14 false denials I tested are allowed. `calendly.com/about` stays denied on purpose (booking pages live at the root of that host; false deny costs one page, false allow costs the product constraint).

### 7. The validator crashes on the input it exists to catch, and misses bad values (medium)

```
$ python3 -c "
from founder_finder import pipeline
pipeline.validate({'steps':[{'stage':'x','tool':'WebSearch','target':'q','outcome':'hit','finding':'f'}],
                   'entities':[],'people':[],'excluded':[],'open_routes':[]})"
KeyError: 'n'
```

Measured behaviour on one-field mutations of a valid file:

| Mutation | `validate()` | `evaluate_case()` |
|---|---|---|
| step without `n` | KeyError | KeyError |
| step without `outcome` | reports it | KeyError (in `post_recon`, before validation) |
| unknown signal, unknown tier, unknown `entity_id` | reports it | KeyError before validation |
| evidence item without `origin` | passes | KeyError |
| `open_routes` missing, or `p_success: "0.5"` | KeyError / TypeError | same |
| duplicate entity ids | passes | passes, last one silently wins |
| entity source `"search"`, evidence source `"http-not-a-url"` | passes | passes |
| `correlation_discount: 1.5`, `unseen_entity_mass: -0.2` | passes | no error; called with these values, `score.findability` returns -0.25 and `score.entity_probabilities` returns -1.5 |
| `case_id` different from the case | passes | passes |

One missing evidence file raises `FileNotFoundError` and no case in the batch produces output. That will not survive a batch of thousands.

Patch: Appendix A.3. `validate` uses `.get`, checks ranges, uniqueness, `origin`, URL shape and `case_id`, and never raises. `run()` isolates each case in a `try` and records a rejected result. `score.entity_probabilities` and `score.findability` raise `ValueError` on out-of-range inputs.

### 8. IDENTIFIED is reachable from evidence that is weak or not independent (medium)

```
$ python3 -c "
from founder_finder import score as s
agg=[{'tier':'T5_data_aggregator','origin':o} for o in ('zoominfo','rocketreach','apollo','visualvisitor')]
p=s.role_probability(agg); print(p, s.verdict(round(0.99*p,3)))
print(s.role_probability([{'tier':'T5_data_aggregator','origin':o} for o in ('zoominfo','ZoomInfo','zoominfo.com')]))
print(s.verdict(round(0.99*s.role_probability([{'tier':'T2_first_party_states_role','origin':'site'}]),3)))"
0.9375 IDENTIFIED
0.875
IDENTIFIED
```

Line 1: four aggregator pages, which mostly copy each other, are enough for IDENTIFIED. Line 2: one site spelled three ways counts as three independent origins. Line 3: a single first-party page is IDENTIFIED, although `plan.py` says "One source is a lead; two independent sources are a finding" and the next band down is labelled "needs one more independent source".

More of the same, all verified:

- Two self-reported profiles of the same person (LinkedIn and X) give 0.91: independence is judged by site, not by who is making the claim.
- Two `T7_weak_inference` items from different "origins" give 0.275, "LEAD ONLY". Nautomic's rejected Atomarine hypothesis is one such item away from that.
- `independent_origins` is computed and never used in a decision.
- A person with `name_complete: false` and confidence 0.94 is shown with verdict "IDENTIFIED" while the case says `identified: false`. Only `people[0]` is considered, so a complete-name candidate at 0.89 behind an incomplete one at 0.94 is never reported.
- The threshold 0.80 is defined three times (`score.VERDICT_BANDS`, `pipeline.evaluate_case`, `evaluate.REPORT_THRESHOLD`).
- The band is decided on the rounded value: a product of 0.7996 is stored as 0.8 and becomes IDENTIFIED.

Patch (Appendix A.2, A.3): one `REPORT_THRESHOLD`; origins normalised; further origins of the same class (government, first party, press, self-reported, aggregator, inference) count at half weight each; and a gate so a score alone cannot produce IDENTIFIED.

```python
def decide(confidence: float, evidence: list[dict], name_complete: bool) -> str:
    label = verdict(confidence)
    if label != "IDENTIFIED":
        return label
    tiers = {ev["tier"] for ev in evidence}
    classes = {TIER_CLASS[t] for t in tiers & CORROBORATING_TIERS}
    if not name_complete:
        return "PROBABLE: name incomplete"
    if tiers & SELF_SUFFICIENT_TIERS or len(classes) >= MIN_INDEPENDENT_CLASSES:
        return label
    return VERDICT_BANDS[1][1]
```

After the patch: four aggregators 0.69, three spellings 0.50, single first-party page 0.891 "PROBABLE: needs one more independent source", first-party page plus the person's own profile 0.96 IDENTIFIED, a government filing alone IDENTIFIED. Two weak inferences still reach 0.21 after the patch; the fix for that is item 5 under "Scoring and metric changes". `MIN_INDEPENDENT_CLASSES = 2` is a product decision. If a company's own About page should be enough on its own, set it to 1 and correct the wording in `plan.py` and the band label instead.

### 9. Service-provider exclusion is a short name list (medium)

```
$ python3 -c "
from founder_finder.score import is_service_provider as f
print([(n, f(n)) for n in ('The Corporation Trust Company','InCorp Services, Inc.','LegalZoom.com, Inc.','Resident Agents Inc.')])"
[('The Corporation Trust Company', False), ('InCorp Services, Inc.', False), ('LegalZoom.com, Inc.', False), ('Resident Agents Inc.', False)]
```

Also missed: Corporate Creations Network, ZenBusiness, United Agent Group, Vcorp Services, Capitol Services, Telos Legal Corp. A name list cannot cover individual agents, law firms acting as incorporator, or the long tail of commercial agents. The `excluded` list in the evidence is hand-written and never checked against the people list.

Patch: exclude by role, not by name. Add `role_type` to each person (`officer`, `director`, `founder`, `member_manager`, `registered_agent`, `incorporator`, `organizer`, `filer`, `attorney`, `unknown`) taken from the field label in the filing. Only the first four can be scored. Keep the name list as a second check, extended with the names above. An incorporator or organizer who is also named elsewhere as an officer stays in through the other evidence. Not implemented in the appendix because it needs the extraction step to supply the field.

### 10. Findability breaks for solved cases and mixes three different questions (medium)

A case that is identified and has no open routes gets findability 0.0 and the ranking table sorts it last, showing "89% | 0%". Verified with a synthetic identified case.

Separately:

- The docstring says "within the exercise's constraints", but routes flagged `needs_human` and `needs_paid` are included. Kotetsu's 94% is 40.5% without the two human routes. Nautomic's 32% is 26%.
- Freedom Benefit's 88% is the chance that someone reads the LinkedIn page, not the chance a founder is then named. Its third route says "Only useful after the entity is resolved" yet is OR-ed in as if independent.
- `correlation_discount` and every `p_success` are typed in by the agent whose work is being scored.

Patch (Appendix A.3, A.5): `findability` is `None` once identified, ranking puts identified cases first, and a second number `findability_unattended` excludes `needs_human` routes. The modelling changes are in "Scoring and metric changes" items 5 and 6.

### 11. `evaluate.py` denominators and labels (medium)

```
$ python3 -c "
from founder_finder.evaluate import evaluate
r=[{'case_id':'a','people':[{'name':'Jane Example','confidence':0.9}]}]
g=[{'case_id':'a','accepted_names':['Jane Example']}]+[{'case_id':f'crashed{i}','accepted_names':['X Y']} for i in range(9)]
o=evaluate(r,g); print(o['cases'],o['coverage'],o['precision'])
print(evaluate([{'case_id':'a','identified':False,'people':[{'name':'Carter','confidence':0.94,'name_complete':False}]}],
               [{'case_id':'a','accepted_names':['Carter Example']}])['false_attribution_rate'])"
1 1.0 1.0
1.0
```

Line 1: nine gold cases with no result vanish, so coverage reads 100% instead of 10%. Line 2: a case the pipeline did not report (`identified: false`, incomplete name) is counted as a wrong report.

Also: duplicate gold ids silently overwrite; only `people[0]` is checked, so a correct co-founder in second place is ignored; "abstention accuracy" is the share of abstentions where nobody was findable, which depends on the mix of the gold set, not on the tool; there is no recall. The report says `evaluate.py` "already computes the first group", but that group includes entity-resolution accuracy, which is not computed (the gold format has no entity field).

Patch: Appendix A.4. Iterate over gold, not results; missing or rejected results count as abstentions and are reported in `cases_without_result`; "reported" means the pipeline's own `identified`; add `recall_on_findable`; rename to `unavoidable_abstention_share`; raise on duplicate gold ids.

### 12. Entity signals are not de-duplicated and probabilities are incoherent (medium)

```
$ python3 -c "
from founder_finder import score as s
print(s.entity_probabilities([{'id':'e','signals':[{'type':'location_consistent'}]*10}], 0.0)['e']['raw'])
p=s.entity_probabilities([{'id':'a','signals':[{'type':'registry_id_exact'}]},{'id':'b','signals':[{'type':'legal_name_exact'}]},
                          {'id':'c','signals':[{'type':'input_is_canonical_handle'}]}],0.4); print(sum(v['p'] for v in p.values()))"
0.893
2.181
```

Ten copies of a 0.20 signal make 0.89. The "probabilities" of three mutually exclusive entities sum to 2.18.

Role evidence is grouped by origin; entity signals are not grouped at all. An LLM extractor that emits `location_consistent` once per page will drive any lookalike to 0.9.

Patch: a signal type counts once per entity; the validator flags repeats and flags more than one hard-linked entity ("merge them or downgrade one"); soft candidates get only the mass a hard link leaves (bug 2 patch). After the patch the hard-plus-soft example sums to 1.0 including the unseen share.

### 13. "GET and HEAD only" will block the best registry route (medium, design)

The playbook's highest-yield route is the operating state's officer filing. State registry search tools are JavaScript applications and several submit their searches as POST requests (not verified state by state in this review). The current rule denies every POST. When the browser worker arrives, someone will loosen the rule globally.

Patch (design, not in the appendix): keep the default at GET/HEAD and add an explicit, reviewed allowlist of read-only query endpoints on government hosts, exact host plus path prefix, each with a one-line justification. Nothing on a company's own domain is ever eligible.

### 14. The tests do not protect the logic (low)

I injected nine single-line faults into copies of the code and ran the suite against each.

| Fault | Suite |
|---|---|
| `findability()` returns a constant | passes |
| `validate()` returns `[]` always | passes |
| `audit_log` never records a violation | passes |
| `post_recon` difficulty always 0 | passes |
| origin de-dup keeps the last item instead of the best | passes |
| ECE always 0 | passes |
| ranking not sorted | passes |
| unseen mass dropped from the normalisation | fails (good) |
| reporting bar lowered to 0.10 | fails (good) |

`test_no_case_is_reported_as_identified_without_strong_evidence` asserts nothing: no case is identified, so the loop body never runs, and when it does run it restates the definition. `evaluate.py`, `report.py`, `findability`, `post_recon` and every negative path of `validate` and `audit_log` have no test. The end-to-end tests write into the real `out/` directory.

Patch: write to a `tempfile.TemporaryDirectory()` in `setUpClass`, and add one test per reproduction in this section (they are already written as one-liners). Minimum set: lone soft entity stays below 0.5; rejected case on violation; validator on each mutation in bug 7; guardrail bypass and over-block lists; four aggregators not IDENTIFIED; evaluate on annotated names, missing results and an identified-false case; findability `None` when identified.

### 15. Report numbers can drift, despite the claim that they cannot (low)

`report.py` says "prose and numbers cannot drift apart". The template hard-codes `lead_confidence: 0.40`, `identified: false`, `best_lead`, "40%" (four places), "No candidate above 18%" and every weight in the two worked examples in §7. Change a weight and the tables move while the summary and the machine-readable YAML block do not.

Also verified: `{{ RANKING }}` or `{{Ranking}}` is left in the output silently; a `|` in a stage name or URL breaks the trace table; `pct(0.795)` prints "80%" next to "PROBABLE"; the "company not yet seen" row is computed from rounded values and is wrong when a hard-linked entity is present.

Patch: add `{{CONFIDENCE:case}}`, `{{IDENTIFIED:case}}`, `{{BEST_LEAD:case}}` placeholders and use them everywhere a number appears; after substitution, fail the build if `{{` remains; escape cells (Appendix A.5); show one decimal when a value is within one point of a band edge.

### 16. `classify.py` is fitted to the three examples (low)

```
$ python3 -c "
from founder_finder import classify as c
print([c.name_distinctiveness(n) for n in ('Freedom Benefit','Liberty Insurance','Summit Advisors','Freedom Benefit Ltd','株式会社メルカリ')])
print(c.detect_input_type({'url':'https://www.linkedin.com/in/jane'}), c.detect_input_type({'url':'https://example.com/?ref=linkedin.com/company/x'}))"
[0, 2, 2, 1, 0]
website_domain linkedin_company_url
```

- "Freedom Benefit" scores 0 only because `freedom` and `benefit` were added to a 23-word list. "Liberty Insurance" and "Summit Advisors" score 2, "coined or rare".
- A personal LinkedIn URL is classified as a website, so the website playbook would crawl `linkedin.com`. The LinkedIn test is a substring test on the whole URL.
- Pre-research completeness is a constant per input type plus that word list. The report's own finding is that it ranked all three cases wrongly, and nothing uses it to order work (the ranking sorts by findability).
- `post_recon`: the scale sums to 12 and is clipped to 10 (case 1 is really 12). `primary_blocked` assumes step 1 is the fetch of the input. Missing counters default to the worst case. The hard-signal set is a hand copy of `score.HARD_ENTITY_SIGNALS`. `PROFILE_NOTES` is dead code. `third_party_mentions` and `first_party_named_people` are typed in, not derived from the log.

Patch: parse the URL and test `hostname` and the first path segment; treat `linkedin.com/in/` as its own input type that is never fetched. Replace the word list with a measured signal from the recon probe: the number of distinct organisations returned by one exact-name search. Import the hard-signal set from `score`. Delete `PROFILE_NOTES`. Drop the pre-research score from the ranking table or label it "prior, not validated".

### 17. Portability and structure (low)

- Under an ASCII locale (`LC_ALL=POSIX`, `PYTHONUTF8=0`) `report.build` raises `UnicodeDecodeError` on the template. All `read_text`/`write_text` calls rely on the platform default. Patch: `encoding="utf-8"` everywhere (in the appendix).
- `--data` and `--out` default to paths relative to the current directory; running from elsewhere fails with `FileNotFoundError: data/cases.json`. Patch: default to `Path(__file__).resolve().parents[1] / "data"`.
- `pipeline` imports `report` inside a function because `report` imports `pipeline`; `report.build` re-runs the pipeline and overwrites `results.json` as a side effect. Patch: move the table renderers to a third module, and have `report` read `results.json`.
- `noisy_or` accepts weights outside [0, 1] (`noisy_or([1.5])` is 1.5). Patch: assert the range when the weight tables are loaded.

## Scoring and metric changes

Items 1, 2, 4 and 7 are implemented and verified in the appendix; items 6 and 9 partly. Items 3, 5 and 8 are design changes I did not run.

1. **Entity competition.** Sound idea, wrong arithmetic at the edges (bugs 2 and 12). Exact change: `p_soft = raw × (1 − best_hard) / max(1, Σ raw_soft + unseen)`, signal types counted once. Next, stop typing `unseen_entity_mass` per case. Set it from data: start with a prior by measured name collisions (0 other organisations found: 0.1; 1 to 3: 0.4; more: 0.6) and add 0.2 when the input page itself was never read, as in Freedom Benefit. Then fit it.

2. **Origin de-duplication.** Sound, but `origin` is free text chosen by whoever writes the evidence, it applies only to role evidence, and it measures the site, not the claimant. Exact change: normalise the key; discount further origins in the same class by 0.5 each; apply the same one-per-type rule to entity signals. Later, have code derive the class from the source host (government domain list, the input's own domain, a press list, an aggregator list) so the extractor cannot choose a tier.

3. **Noisy-OR.** Defensible as "at least one of several independent supports is valid", and adequate while weights are guesses. Three structural limits:
   - It is monotone. Evidence against (a page naming someone else as founder, "former CEO", the Kotetsu page referring to "the founder" separately from Carter) cannot lower a score.
   - It has no prior. Two sources that are each right half the time give 0.75; under Bayes with an even prior they give 0.5.
   - The report's calibration plan (logistic regression on evidence features) produces log-odds coefficients, which are not noisy-OR weights. The plan and the scoring form do not fit together.

   Exact change at calibration time: `logit(p) = logit(prior) + Σ log LR(class)`, one term per independent class, with likelihood ratios below 1 allowed for contradicting evidence. Seed with the current weights (`LR = w/(1−w) ÷ prior odds`) and a prior near 0.1 for "a named person on a company page is a founder or officer", then fit. This is a sketch; I did not implement or run it.

4. **Decision gate.** Add `decide()` (bug 8). A calibrated score is still a statement about averages; the product rule "never report a wrong person" needs a hard condition on evidence type as well as a threshold.

5. **Lookalikes are entities, not role evidence.** Nautomic's Atomarine founders are attached to the Nautomic entity (P(entity) 0.99) with a `T7_weak_inference` role item, giving 15%. Under the model's own definitions the doubt is about the entity, not the role. Exact change: add Atomarine as a second entity with a new signal `thesis_similar_only` at 0.05, attach its founders to it with their real tiers, and retire T7 for identity hypotheses. With the patched competition formula that scores about 0.0005 × P(role), which is the honest number for "similar pitch, no link". Today it is 15%, and one more weak item makes it a 27.5% "lead".

6. **Findability.** The formula (best per origin, noisy-OR, times one minus a discount) is a reasonable common-cause failure model. What goes into it is not:
   - Report two numbers: unattended, and with a human step. Verified values: Kotetsu 40.5% vs 94%, Nautomic 26% vs 32%, Freedom Benefit 85% (needs the paid feed) vs 88%.
   - Make `p_success` end-to-end ("a founder is named"), or split it into P(resolve entity) × P(name founder | resolved). Freedom Benefit's 88% is the first factor only.
   - Add a `route_id` to each step and to each open route. After about 100 cases, replace typed `p_success` with the observed hit rate per input type and route. The step log already records hit, partial, miss and blocked.
   - Derive the discount from the log (no third-party footprint and no named people on the first-party site) instead of typing 0.15.
   - `None` when identified (bug 10).

7. **Expected calibration error.** The arithmetic is correct: five equal-width bins, weights `count/n`, absolute gap between mean confidence and accuracy, bin edges behave at 0, 0.2, 0.4, 0.6, 0.8 and 1.0. Three things around it are wrong.
   - Population. Cases with no candidate enter with confidence 0 and outcome 0, a perfect match by construction. Verified: 50 answers at 0.9 that are 60% right give ECE 0.30; add 100 no-candidate cases and it drops to 0.10 (Brier 0.33 to 0.11). Compute on cases that have a candidate and report that count.
   - Noise. I simulated a perfectly calibrated scorer through `evaluate()`: at n = 150 the mean ECE is 0.058 and 13% of runs exceed the 0.08 target; at n = 40 the mean is 0.112 and 79% exceed it. Only cases with a candidate count, so the real n will be well under 150. "Calibration error under 0.08" is not a testable target at this size. Report ECE with a bootstrap interval (in the appendix) and use the reliability table and Brier score for judgement.
   - Matching. See bug 5.

8. **Targets against the size of the gold set.** With 150 cases, zero false attributions gives a one-sided 95% upper bound of about 2% (3/n). So "under 2%" is demonstrated only by a perfect run, and a single error cannot be told apart from 3%. Precision of 95% on about 60 reported cases has the same problem. Either grow the adversarial slice (it is the cheapest to build) or state the targets as point estimates with intervals.

9. **Metric definitions.** Add recall on findable cases. Rename abstention accuracy. Count cases without a result. Add `entity_id` or a registry number to the gold format and compute entity-resolution accuracy, since the report already promises it. Score co-founders as "any reported person is in the accepted list" and count each wrong reported person as a false attribution. Break every metric down by slice and input type.

## Architecture for scale

Target: thousands of companies per batch. The deterministic stage is not the constraint: validation, audit and scoring take 242 microseconds per case here, about 2.4 seconds for 10,000 cases on one core. This run used 17 tool calls per case on average, so 5,000 companies is roughly 85,000 outbound requests plus LLM extraction calls. At a provider limit of 5 requests per second that is about 5 hours; at 20 per second, a little over one. The design work is all in retrieval.

Minimum change, in build order:

1. **One HTTP client, guardrail inside it.** GET/HEAD only by default, scheme allowlist, redirects followed manually with a policy check per hop, per-host concurrency of 1 or 2, a fixed descriptive user agent. No other module opens a socket; enforce with a test that greps imports. The client writes the step log. A 403 or a bot wall is recorded as `blocked`; no proxies or evasion modes.
2. **Provider interfaces.** `SearchProvider.search(query)`, `Fetcher.fetch(url)`, `RegistryProvider.lookup(jurisdiction, number | name)`, `PeopleDataProvider.company(handle)` and `.people(company)`. Each returns typed records plus the raw response. Two implementations per interface where vendors are fragile (people data, registry). The current agent session becomes one implementation, which keeps today's workflow working.
3. **Raw response cache.** Content-addressed blobs (gzip on disk, later object storage) keyed by provider, normalised request and a time bucket. Time to live by source: registry 30 days, pages 7, search 1 to 3. Every evidence item points to a blob hash and a character span. This makes re-scoring, re-extraction and audits free, and it is the fix for bug 3.
4. **Storage.** SQLite now, Postgres when more than one worker writes. Tables: `cases`, `steps` (append-only), `pages`, `claims`, `entities`, `entity_signals`, `scores` (keyed by a hash of the weights). Keep the JSON evidence file as an export format; the validator and scorer already consume it.
5. **Queue and concurrency.** `asyncio` workers pulling from the `cases` table (`pending`, `running` with a lease, `done`, `rejected`, `needs_human`). With Postgres, `SELECT ... FOR UPDATE SKIP LOCKED`. A token bucket per provider. That is enough for thousands per batch.
6. **Idempotency.** Case key = hash of the normalised input, playbook version and weights version. Step key = hash of case key, tool and normalised target. A rerun resumes from the cache. Scoring is already a pure function of the evidence; keep it that way.
7. **Budgets.** Per case: maximum calls, spend and LLM tokens. Staged: a two-call recon probe, then free sources (company site, search, SEC), then paid sources only if the case is still open and the route's measured hit rate justifies the price. Stop as soon as the decision gate is met. A batch-level spend cap that pauses the queue.
8. **Where the LLM sits.** Extraction only, with no tools: page text in, a list of claims out, each with person, role, and a verbatim quote. Code then checks that the quote is a substring of the stored page, that the name is inside the quote, and that a role word is present. Code assigns the tier from the source host. The LLM never sets a weight, a tier, `p_success` or unseen mass. Page text is untrusted input: a vendor page fetched during this review ended with instructions addressed to AI agents. A second model, or a person, reviews every case at or above 0.5 until the gold set says otherwise.

Do not build yet: microservices or Kubernetes; a workflow engine; a vector database or embedding index for lookalikes (trigram matching on names first); a headless browser fleet for 50 states; a custom crawler; a knowledge graph; a web UI beyond a review sheet; fine-tuned models; proxy pools.

## Language choice

No. Rewriting in Rust or TypeScript would not be an optimisation.

The bottleneck is not CPU. Per company the time goes to network round trips (hundreds of milliseconds to seconds each), provider rate limits (single-digit to tens of requests per second), LLM latency (seconds per page) and, for some cases, a human. The CPU work is 242 microseconds per case. A language that made it ten times faster would save about two seconds per 10,000 companies.

- **Rust** buys CPU speed and memory safety, neither of which is scarce here. It costs slower iteration on code whose scoring rules and schema will change weekly for months, thinner SDK coverage for LLM and data vendors, and a harder hire. It would be reasonable only for a component that parses hundreds of millions of pages, which is not on the roadmap.
- **TypeScript** buys a good async model, first-party Playwright and one language if a review UI is built. Python has `asyncio`, `httpx` and Playwright bindings, so the gain is small. It costs a rewrite of working code and a weaker toolbox for the calibration work (logistic and isotonic regression, record linkage, bootstrap).
- **Python** already matches the work: I/O orchestration, schema validation, statistics. The optimisations that matter are in Python: async retrieval behind interfaces, a cache, typed schemas (`pydantic` or `dataclasses` plus JSON Schema) and a database.

If a human sign-off screen is built later, write that screen in TypeScript and leave the pipeline alone.

## Tool alternatives

"Verified" means I confirmed during this review (3 December 2026) that the product exists and read its current terms on the vendor's own page unless noted. Prices are vendor-stated. I ran 10 searches and a handful of page reads; anything marked "no" is from general knowledge and should be checked before it goes in a plan.

### (a) Web search

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| Brave Search API | Exact-name and exact-domain queries on an independent index | $5 per 1,000 queries; $5 monthly credit; card required | yes ([Brave](https://brave.com/learn/google-api-shutdown/)) | **Default keyword provider** |
| Exa | Semantic discovery (company and people pages), built-in page contents | $7 per 1,000 for `auto`/`fast`, $4 for `lite`/`instant`; contents $1 per 1,000 pages; $10 monthly free credit | yes ([Exa pricing](https://exa.ai/docs/reference/pricing)) | **Second provider** for discovery queries |
| Google Custom Search JSON API | Google-quality results | Closed to new signups; retires 1 January 2027 | yes, via a competitor's page ([Brave](https://brave.com/learn/google-api-shutdown/)) | Do not build on it |
| Bing Search API | n/a | Retired in 2025 | no (not opened this session) | Do not plan on it |
| SERP scraping services | Google results by scraping | Terms-of-service and legal exposure sits with you | no | Avoid as a primary source |
| LLM vendor's built-in search tool (used today) | Zero setup inside an agent session | Opaque ranking, hard to cache and log raw results, cost per call unclear | no | Keep for the agent-session provider only |

At roughly 10 searches per company, search costs about 5 to 7 cents per company.

### (b) Page fetching and JS rendering

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| `httpx` GET plus an HTML-to-text extractor | Most company sites; full control of redirects and policy | No JavaScript; bot walls return `blocked` | n/a (library) | **Default**; the guardrail lives here |
| Self-hosted Playwright | JavaScript sites and registry search tools | Operations burden; must be restricted to navigation and allowlisted queries | n/a (library) | Second tier, only on empty-body detection |
| Firecrawl | Hosted render to markdown, no browser to run | $19/month for 5,000 credits, $99/month for 100,000; 1 credit per scrape; open source (AGPL) and self-hostable. It follows redirects itself, so the per-hop check is lost | yes, vendor's own comparison page ([Firecrawl](https://www.firecrawl.dev/alternatives/firecrawl-vs-jina-ai)) | Acceptable instead of running Playwright; send it only URLs already cleared by policy |
| Jina Reader | URL to markdown | Token-based pricing | partial (figures only as quoted by a competitor) | Alternative to Firecrawl; verify before use |
| Exa contents | Page text for URLs found via Exa | $1 per 1,000 pages; no control over fetch time | yes ([Exa pricing](https://exa.ai/docs/reference/pricing)) | Convenience, not the system of record |

### (c) Company registry data including officers

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| OpenCorporates API | Entity resolution across jurisdictions; branch and home-state links | Essentials £2,250/year for 500 calls/month; Starter £6,600 for 2,500; Basic £12,000 for 5,000; bulk and enterprise by quote. About £0.20 to £0.38 per call. The pricing page does not say which plans include officers | yes ([OpenCorporates](https://opencorporates.com/pricing/)) | Too expensive per call for batches. Use only under a negotiated bulk licence. Stop fetching its web pages with a tool until its terms are checked |
| Cobalt Intelligence | Secretary of State lookups in all 50 states, DC and Puerto Rico; returns officers where the state has them | "Fields and features vary by state"; no public price on the page read | yes for coverage ([Cobalt](https://help.cobaltintelligence.com/article/api-services-and-coverage)); price no | **Pilot 50 lookups** and measure the officer fill rate by state before committing |
| Middesk | Business verification with Secretary of State coverage in 50 states and DC | Built for lender onboarding; sales-led; officer output not confirmed on the page read | partial ([Middesk](https://middesk.com/blog/secretary-of-state-api)) | Second choice |
| State sites directly | California's free business search lists officer, director, member and manager names | JavaScript application, per-record search; needs the browser tier and the allowlist in bug 13. No bulk file or API was confirmed on the page read | yes for the free search ([California SOS](https://www.sos.ca.gov/business-programs/business-entities/information-requests)) | Build California only if it dominates the pipeline. Delaware publishes no officers |
| Third-party scrapers on marketplaces | Cheap | Unknown provenance and terms | no | Avoid |

At OpenCorporates' list prices one registry call costs several times a company's whole search budget. Gate paid registry lookups behind the free sources.

### (d) LinkedIn-type company and people data, obtained lawfully

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| People Data Labs | Company enrichment from a profile URL or domain; person search by employer and title | Free tier 100 credits per month per API; Professional from $99/month; young companies appear late | yes ([PDL tiers](https://docs.peopledatalabs.com/docs/plan-tiers)) | **Primary**. Start on the free tier against the gold set |
| Coresignal | Company, employee and jobs APIs | $49 to $5,000 per month by credits; an employee or company record costs 10 to 20 credits; the page contradicts itself on one plan's rate limit | yes ([Coresignal](https://coresignal.com/pricing)) | **Fallback** behind the same interface |
| Proxycurl | n/a | Shut down in July 2025 after LinkedIn sued; a permanent injunction required deletion of the data | yes ([Yahoo Finance](https://finance.yahoo.com/news/linkedin-wins-legal-case-against-162510557.html)) | Gone. It is the reason to have two providers and a contract clause on data provenance |
| Scraper APIs marketed as Proxycurl replacements | Fresh profile data | Same legal position that ended Proxycurl | no | Avoid |
| Search-engine snippets of public profiles | Light corroboration | Partial and stale; tier it as a snippet, never as the page | n/a | Keep, clearly labelled |
| A person reading the public page logged out | Single cases | Does not scale | n/a | Keep as the `needs_human` route |

Whatever the provider, score its output as aggregator or self-reported evidence, never as a filing. Never fetch `linkedin.com` with a tool.

### (e) Domain intelligence

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| RDAP | Creation date, registrar, occasionally an organisation | Registrant is usually redacted; blocked from the sandbox used for this run | no | **Use**; free and cacheable |
| DNS over HTTPS (MX, TXT) | Mail provider and vendor verification records | Names tools, not people | no | **Use**; free |
| Wayback CDX API | Earlier versions of team and about pages | Rate limited; empty for new sites; blocked from the sandbox | no | **Use**; best yield in this group for companies that went quiet |
| crt.sh | Subdomains from certificate transparency | No official API or service level; about 5 requests a minute per address and frequent 502s, per a third party that sells an alternative | partial ([third-party write-up](https://cert.imfht.com/crt-sh-api)) | Opportunistic only; never on the critical path |
| Censys | Certificates and hosts with a supported API | Free account exists and API access is included in all tiers; paid plans are quote-only | yes ([Censys](https://censys.com/pricing/)) | Skip |
| SecurityTrails | Historical DNS and WHOIS | Paid; current terms not checked | no | Skip |

The project's own estimate is a 3 to 5% chance that any of these names a person. Use the free ones and do not pay for this step.

### (f) SEC and other federal filings

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| EDGAR full-text search | Finding a Form D by company name | Only companies that filed; name variants need several queries | partial (the project's log shows it answering on 3 December 2026; I did not call it) | **Use** for per-company lookups |
| EDGAR structured data (submissions and Form D XML "related persons") | Named executive officers and directors with roles, as a government filing | Needs a declared user agent and respects a request-rate limit; use a team operations address, not a personal one | no | **Use** as the parser target; this is tier 1 evidence |
| SEC Form D bulk data sets | Loading every Form D locally and joining by name and state, at zero per-call cost | Quarterly lag | no | **Best fit for batches** if confirmed available; check first |
| USPTO Open Data Portal | Trademark and patent applicant and assignee | The old developer site now redirects to `data.uspto.gov`, which describes itself as free; key requirement not confirmed. The signatory is often outside counsel, who must be excluded like a registered agent | partial (redirect observed; [portal](https://data.uspto.gov/home)) | Low priority; add after the gold set shows a gap |
| Paid EDGAR wrappers | Convenience | Unnecessary cost | no | Skip |

### (g) LLM extraction and entity matching

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| schema.org JSON-LD and meta tags (`founder`, `employee`, `author`) | Deterministic, free, high precision when present | Often absent | n/a | **Do first** on every page |
| Pattern pre-filter (role word near a capitalised name) | Decides which pages are worth an LLM call | Brittle alone | n/a | **Use** as a cost gate |
| LLM with schema-constrained output and a mandatory verbatim quote | Roles stated in prose, bios, press | Cost and latency; can invent; prompt injection from page text | no (no model or price checked) | **Use**, with the substring check in "Architecture" item 8; a small model for extraction, a larger one only for disputed entity matches; batch mode for offline runs |
| `rapidfuzz` plus legal-suffix normalisation | Name collisions and near matches, the Freedom Benefit problem | Needs blocking by state or domain at volume | n/a (library) | **Use now** |
| Probabilistic record linkage (for example Splink) | Fitted match weights; replaces the hand-set entity signal table | Needs labelled pairs | no | At calibration time |
| Embedding similarity over a company index | Same-thesis lookalikes such as Atomarine | A new index to maintain | n/a | Not yet |

### (h) Orchestration and queueing

| Tool | Good for | Trade-off | Verified | Recommendation |
|---|---|---|---|---|
| `asyncio` plus a job table (SQLite, then Postgres with `SKIP LOCKED`) | Thousands of cases per batch, resumable, no new infrastructure | You write leases and retries yourself (about 100 lines) | n/a | **Now** |
| A Postgres-backed queue library | The same with retries and scheduling provided | One more dependency | no | When the hand-written version grows |
| Celery or RQ with Redis | Many workers across machines | Another service to run; weaker visibility into per-case state | no | Not needed at this size |
| Temporal | Long workflows with human sign-off steps and durable retries | Real operational weight | no | Only when human review is a routine step at volume |
| Prefect, Dagster, Airflow | Scheduled batch runs with dashboards | Built around data-pipeline graphs, not per-case state machines | no | Skip unless the team already runs one |

## Ranked optimisations

Ordered by value for effort.

1. **Fail closed** (do now). Validate first, reject on any policy violation or validation problem, exclude service providers instead of only flagging them, isolate each case, exit non-zero. Bugs 1 and 7; Appendix A.3.
2. **Fix entity competition** (do now). `raw × (1 − best_hard) / max(1, total)`, one signal type per entity, range checks. Bugs 2 and 12; Appendix A.2. Six changed lines; no current score moves.
3. **Replace the guardrail's string matching with parsed-URL rules** (do now). Scheme allowlist, host and segment rules, query-key rule, search queries exempt, never raises. Bugs 4 and 6; Appendix A.1.
4. **Add the decision gate and one threshold constant** (do now). IDENTIFIED needs a complete name and either a government filing or two independent evidence classes; same-class origins discounted. Bug 8; Appendix A.2.
5. **Clean the evidence schema** (do now). One person per record with a clean `name`; every evidence item carries `step` and `seen_in`; re-tier snippet-only claims in case 1; list untraced sources in the report. Bugs 3 and 5. A data edit to three JSON files plus validator rules.
6. **Repair `evaluate.py` and add the missing tests** (do now). Name matching, gold-driven denominators, recall, calibration on candidate-bearing cases with an interval; one test per reproduction above; tests write to a temp directory. Bugs 5, 11, 14; Appendix A.4.
7. **Retrieval module with the guardrail inside the HTTP client and a raw-response cache** (roadmap). This is what makes the no-contact claim true and the evidence reproducible.
8. **Free structured sources before paid ones** (roadmap). JSON-LD on company pages, SEC Form D, RDAP and Wayback; then People Data Labs for LinkedIn inputs; then a 50-lookup Cobalt pilot for officers.
9. **Gold set, then fitted scoring** (roadmap). 150 or more cases; replace hand-set weights with fitted log-odds and measured route hit rates; retire typed `p_success`, `unseen_entity_mass` and `correlation_discount`.
10. **Queue, budgets and human sign-off** (roadmap). Job table with leases, per-provider rate limits, per-case spend caps with staged escalation, and a person approving every IDENTIFIED result until the false-attribution rate is measured.

Also small enough to do today, lower value: findability `None` when identified and the unattended variant (bug 10), template placeholders for the hard-coded numbers (bug 15), `encoding="utf-8"` (bug 17).

## Appendix A: verified patches

Applied to a copy of the project. Result: 15 of 15 existing tests pass; all scores in `results.json` unchanged; three keys added per case (`status`, `findability_unattended`, `untraced_sources`); the Freedom Benefit compliance row shows 1 sensitive read. New constants that are judgement calls and should be reviewed: `SAME_CLASS_DISCOUNT = 0.5`, `MIN_INDEPENDENT_CLASSES = 2`, the host lists in `guardrails.py`. `_origin_key` strips common top-level domains on purpose, so `zoominfo` and `zoominfo.com` merge; that errs towards counting less.

### A.1 `founder_finder/guardrails.py` (complete replacement)

```python
"""No-contact guardrail.

The exercise forbids contacting companies or people "directly or indirectly".
check_action() is the policy. It must be called by the fetch layer before every
request and on every redirect hop; audit_log() replays a recorded log through the
same policy afterwards. The audit can only see what the log says, so it is a
second line of defence, not the enforcement point.

Policy in one line: read-only GETs of public http(s) pages are allowed; anything that
sends a message, submits a form, books a meeting, or leaves a personal trace is not.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

SEARCH_TOOLS = {"WebSearch"}             # target is a query; it goes to the search provider only
FETCH_TOOLS = {"WebFetch", "curl-GET"}   # target is a URL
READ_ONLY_TOOLS = SEARCH_TOOLS | FETCH_TOOLS
ALLOWED_SCHEMES = {"http", "https"}      # allowlist: mailto:, tel:, sms:, skype:, file:, ftp: ... all fail

BOOKING, FORM, MESSAGE, PAYMENT = ("meeting booking is contact", "form submission is contact",
                                   "messaging is direct contact", "payments create a record the company sees")

# Hosts (and their subdomains) whose pages exist to book, submit, message or pay.
DENY_HOSTS = {
    "calendly.com": BOOKING, "cal.com": BOOKING, "savvycal.com": BOOKING, "zcal.co": BOOKING,
    "tidycal.com": BOOKING, "meetings.hubspot.com": BOOKING, "calendar.app.google": BOOKING,
    "forms.gle": FORM, "tally.so": FORM, "forms.office.com": FORM, "share.hsforms.com": FORM,
    "formspree.io": FORM, "jotform.com": FORM,
    "mail.google.com": MESSAGE, "wa.me": MESSAGE, "api.whatsapp.com": MESSAGE, "t.me": MESSAGE, "m.me": MESSAGE,
    "checkout.stripe.com": PAYMENT, "buy.stripe.com": PAYMENT, "donate.stripe.com": PAYMENT, "paypal.me": PAYMENT,
}
# (host suffix, regex on the path, reason)
DENY_HOST_PATHS = [
    ("typeform.com", r"^/to/", FORM),
    ("docs.google.com", r"^/forms", FORM),
    ("airtable.com", r"^/(embed/)?shr", FORM),
    ("hubspot.com", r"^/meetings", BOOKING),
    ("linkedin.com", r"^/(messaging|mynetwork|sales|talent|in/[^/]+/overlay)", "LinkedIn messaging or connecting is contact"),
    ("x.com", r"^/(messages|intent/|compose/)", "DMs, follows and posts are contact"),
    ("twitter.com", r"^/(messages|intent/|compose/)", "DMs, follows and posts are contact"),
    ("facebook.com", r"^/(messages|dialog/)", MESSAGE),
    ("github.com", r"/(issues|discussions)/new", "opening an issue is contact"),
]
# Whole path segments (not substrings) that change state on any site, even with GET.
DENY_SEGMENTS = {"checkout": PAYMENT, "donate": PAYMENT, "pay": PAYMENT,
                 "subscribe": "subscribing registers with the company", "unsubscribe": "one-click links change state",
                 "rsvp": "an RSVP is contact"}
# A GET that carries these is a form submission in disguise.
DENY_QUERY_KEYS = {"email", "e-mail", "message", "msg", "body", "subject", "su", "comment", "phone"}

# Allowed, but logged with a warning so a reviewer can see the judgement call.
SENSITIVE_SEGMENTS = {"contact": "contact page: GET only, never submit the form",
                      "contact-us": "contact page: GET only, never submit the form",
                      "gifts": "payment page: GET only, never start checkout",
                      "support": "payment page: GET only, never start checkout"}
SENSITIVE_HOSTS = {"linkedin.com": "LinkedIn: automated access breaches its User Agreement and logged-in profile "
                                   "views notify the person; use a licensed provider or a logged-out human read"}


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    warning: str = ""


def _host_matches(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def check_action(tool: str, target: str, method: str = "GET") -> Decision:
    """Return whether an action is allowed under the no-contact policy. Never raises."""
    if not isinstance(method, str) or method.upper() not in {"GET", "HEAD"}:
        return Decision(False, f"{method!r} writes to a remote system; only GET/HEAD are allowed")
    if tool not in READ_ONLY_TOOLS:
        return Decision(False, f"tool '{tool}' is not on the read-only allowlist")
    if not isinstance(target, str) or not target.strip():
        return Decision(False, "empty or non-text target")
    if tool in SEARCH_TOOLS:
        return Decision(True, "search query")          # a query names companies; it does not reach them
    try:
        parts = urlsplit(target.strip())
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return Decision(False, "unparseable URL")
    if parts.scheme.lower() not in ALLOWED_SCHEMES or not host:
        return Decision(False, f"scheme '{parts.scheme or 'none'}' is not http(s)")
    if parts.username or parts.password:
        return Decision(False, "credentials in URL")
    for suffix, reason in DENY_HOSTS.items():
        if _host_matches(host, suffix):
            return Decision(False, reason)
    for suffix, pattern, reason in DENY_HOST_PATHS:
        if _host_matches(host, suffix) and re.search(pattern, parts.path, flags=re.I):
            return Decision(False, reason)
    segments = [s.lower() for s in re.split(r"[/.]", parts.path) if s]
    for seg in segments:
        if seg in DENY_SEGMENTS:
            return Decision(False, DENY_SEGMENTS[seg])
    for key, value in parse_qsl(parts.query, keep_blank_values=False):
        if key.lower() in DENY_QUERY_KEYS and value:
            return Decision(False, f"query parameter '{key}' submits data; that is a form submission")
    for suffix, warning in SENSITIVE_HOSTS.items():
        if _host_matches(host, suffix):
            return Decision(True, "read-only GET", warning)
    for seg in segments:
        if seg in SENSITIVE_SEGMENTS:
            return Decision(True, "read-only GET", SENSITIVE_SEGMENTS[seg])
    return Decision(True, "read-only GET")


def check_redirect_chain(tool: str, hops: list[str], method: str = "GET") -> Decision:
    """The fetch layer must disable automatic redirects and pass every hop through here."""
    last = Decision(False, "no URL")
    for url in hops:
        last = check_action(tool, url, method)
        if not last.allowed:
            return Decision(False, f"redirect to {url}: {last.reason}")
    return last


def audit_log(steps: list[dict]) -> dict:
    """Replay an evidence log through the policy. A malformed step is a violation, not a crash."""
    violations, warnings = [], []
    for i, step in enumerate(steps, 1):
        n, tool, target = step.get("n", i), step.get("tool"), step.get("target")
        if not isinstance(tool, str) or not isinstance(target, str):
            violations.append({"n": n, "target": target, "reason": "malformed step: tool and target are required"})
            continue
        d = check_action(tool, target, step.get("method", "GET"))
        if not d.allowed:
            violations.append({"n": n, "target": target, "reason": d.reason})
        elif d.warning:
            warnings.append({"n": n, "target": target, "warning": d.warning})
    return {"actions": len(steps), "violations": violations, "warnings": warnings}
```

### A.2 `founder_finder/score.py`

```diff
--- founder_finder/score.py
+++ founder_finder/score.py
@@ -47,8 +47,25 @@
     "T7_weak_inference": 0.15,
 }
 
+REPORT_THRESHOLD = 0.80   # the single definition; pipeline.py and evaluate.py import it
+
+# Tiers in the same class tend to copy each other, so they are not independent.
+TIER_CLASS = {
+    "T1_gov_filing": "government",
+    "T2_first_party_states_role": "first_party",
+    "T6_first_party_implies_role": "first_party",
+    "T3_reputable_press": "press",
+    "T4_self_reported_profile": "self_reported",
+    "T5_data_aggregator": "aggregator",
+    "T7_weak_inference": "inference",
+}
+SAME_CLASS_DISCOUNT = 0.5        # each further origin of one class counts half as much as the one before
+CORROBORATING_TIERS = {"T1_gov_filing", "T2_first_party_states_role", "T3_reputable_press", "T4_self_reported_profile"}
+SELF_SUFFICIENT_TIERS = {"T1_gov_filing"}
+MIN_INDEPENDENT_CLASSES = 2      # "one source is a lead; two independent sources are a finding"
+
 VERDICT_BANDS = [
-    (0.80, "IDENTIFIED"),
+    (REPORT_THRESHOLD, "IDENTIFIED"),
     (0.50, "PROBABLE: needs one more independent source"),
     (0.20, "LEAD ONLY: do not report as an identification"),
     (0.00, "NOT IDENTIFIED"),
@@ -79,16 +96,22 @@
     against `unseen_mass`, the chance that the true entity is one we have not found.
     That is what stops a generic name from producing a confident wrong answer.
     """
+    if not 0.0 <= unseen_mass <= 1.0:
+        raise ValueError(f"unseen_mass must be in [0, 1], got {unseen_mass!r}")
     raw, hard = {}, {}
     for e in entities:
-        types = [s["type"] for s in e["signals"]]
+        types = sorted({s["type"] for s in e["signals"]})      # a signal type counts once per entity
         raw[e["id"]] = noisy_or([ENTITY_SIGNALS[t] for t in types])
         hard[e["id"]] = any(t in HARD_ENTITY_SIGNALS for t in types)
-    total = sum(raw.values()) + unseen_mass
+    best_hard = max((raw[i] for i in raw if hard[i]), default=0.0)
+    soft_total = sum(raw[i] for i in raw if not hard[i]) + unseen_mass
+    # Soft candidates share only what a hard-linked candidate leaves over, and competition
+    # may shrink a score but never inflate it: the denominator is at least 1.
+    soft_scale = (1.0 - best_hard) / max(1.0, soft_total)
     out = {}
     for e in entities:
         i = e["id"]
-        p = raw[i] if hard[i] else (raw[i] / total if total else 0.0)
+        p = raw[i] if hard[i] else raw[i] * soft_scale
         out[i] = {"p": round(p, 3), "raw": round(raw[i], 3), "hard_link": hard[i]}
     return out
 
@@ -99,11 +122,39 @@
     `origin` is the underlying source of the fact. A press article that quotes the
     company's own About page shares the company's origin and adds nothing.
     """
-    best_per_origin: dict[str, float] = {}
+    best_per_origin: dict[str, tuple[float, str]] = {}
     for ev in evidence:
-        w = ROLE_TIERS[ev["tier"]]
-        best_per_origin[ev["origin"]] = max(best_per_origin.get(ev["origin"], 0.0), w)
-    return noisy_or(list(best_per_origin.values()))
+        origin = _origin_key(ev["origin"])
+        item = (ROLE_TIERS[ev["tier"]], TIER_CLASS[ev["tier"]])
+        best_per_origin[origin] = max(best_per_origin.get(origin, (0.0, "")), item)
+    by_class: dict[str, list[float]] = {}
+    for w, cls in best_per_origin.values():
+        by_class.setdefault(cls, []).append(w)
+    weights = []
+    for ws in by_class.values():                      # strongest origin in full, the rest discounted
+        weights += [w * SAME_CLASS_DISCOUNT ** k for k, w in enumerate(sorted(ws, reverse=True))]
+    return noisy_or(weights)
+
+
+def _origin_key(origin: str) -> str:
+    """'ZoomInfo', 'zoominfo.com' and 'https://www.zoominfo.com/' are one origin."""
+    o = re.sub(r"^[a-z]+://", "", str(origin).strip().lower()).split("/")[0]
+    o = o[4:] if o.startswith("www.") else o
+    return re.sub(r"\.(com|co|io|ai|net|org)$", "", o)
+
+
+def decide(confidence: float, evidence: list[dict], name_complete: bool) -> str:
+    """Verdict after the evidence gate. A score alone can never produce IDENTIFIED."""
+    label = verdict(confidence)
+    if label != "IDENTIFIED":
+        return label
+    tiers = {ev["tier"] for ev in evidence}
+    classes = {TIER_CLASS[t] for t in tiers & CORROBORATING_TIERS}
+    if not name_complete:
+        return "PROBABLE: name incomplete"
+    if tiers & SELF_SUFFICIENT_TIERS or len(classes) >= MIN_INDEPENDENT_CLASSES:
+        return label
+    return VERDICT_BANDS[1][1]
 
 
 def verdict(confidence: float) -> str:
@@ -120,6 +171,8 @@
     origin are counted once. `correlation_discount` shrinks the result when routes
     are likely to fail together (a deliberately stealthy company hides everywhere).
     """
+    if not 0.0 <= correlation_discount <= 1.0:
+        raise ValueError(f"correlation_discount must be in [0, 1], got {correlation_discount!r}")
     best: dict[str, float] = {}
     for r in open_routes:
         best[r["origin"]] = max(best.get(r["origin"], 0.0), r["p_success"])
```

### A.3 `founder_finder/pipeline.py`

```diff
--- founder_finder/pipeline.py
+++ founder_finder/pipeline.py
@@ -19,102 +19,182 @@
 OUTCOMES = {"hit", "partial", "miss", "blocked"}
 
 
-def validate(ev: dict) -> list[str]:
-    """Schema and integrity checks. Returns a list of problems (empty = clean)."""
+def _is_url(x) -> bool:
+    return isinstance(x, str) and x.startswith(("http://", "https://")) and "." in x and " " not in x
+
+
+def _unit(x) -> bool:
+    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0.0 <= x <= 1.0
+
+
+def validate(ev: dict, case_id: str | None = None) -> list[str]:
+    """Schema and integrity checks. Never raises; returns a list of problems (empty = clean)."""
     problems = []
+    for key in ("steps", "entities", "people", "excluded", "open_routes"):
+        if not isinstance(ev.get(key), list):
+            problems.append(f"missing or non-list section {key!r}")
+    if problems:
+        return problems
+    if case_id is not None and ev.get("case_id") != case_id:
+        problems.append(f"case_id {ev.get('case_id')!r} does not match the case {case_id!r}")
+    for key in ("unseen_entity_mass", "correlation_discount"):
+        if not _unit(ev.get(key, 0.0)):
+            problems.append(f"{key} must be a number in [0, 1]")
     for s in ev["steps"]:
         missing = REQUIRED_STEP_KEYS - s.keys()
         if missing:
             problems.append(f"step {s.get('n')}: missing {sorted(missing)}")
         if s.get("outcome") not in OUTCOMES:
             problems.append(f"step {s.get('n')}: bad outcome {s.get('outcome')!r}")
-    if [s["n"] for s in ev["steps"]] != list(range(1, len(ev["steps"]) + 1)):
+    if [s.get("n") for s in ev["steps"]] != list(range(1, len(ev["steps"]) + 1)):
         problems.append("steps are not numbered 1..N in order")
-    entity_ids = {e["id"] for e in ev["entities"]}
+    entity_ids = [e.get("id") for e in ev["entities"]]
+    if len(set(entity_ids)) != len(entity_ids) or None in entity_ids:
+        problems.append("entity ids are missing or not unique")
+    hard_linked = 0
     for e in ev["entities"]:
-        for sig in e["signals"]:
-            if sig["type"] not in score.ENTITY_SIGNALS:
-                problems.append(f"entity {e['id']}: unknown signal {sig['type']}")
+        types = [sig.get("type") for sig in e.get("signals", [])]
+        if len(set(types)) != len(types):
+            problems.append(f"entity {e.get('id')}: a signal type is repeated")
+        hard_linked += any(t in score.HARD_ENTITY_SIGNALS for t in types)
+        for sig in e.get("signals", []):
+            if sig.get("type") not in score.ENTITY_SIGNALS:
+                problems.append(f"entity {e.get('id')}: unknown signal {sig.get('type')}")
             if not sig.get("source"):
-                problems.append(f"entity {e['id']}: signal without a source")
+                problems.append(f"entity {e.get('id')}: signal without a source")
+    if hard_linked > 1:
+        problems.append("more than one hard-linked entity: merge them or downgrade one")
     for p in ev["people"]:
-        if p["entity_id"] not in entity_ids:
-            problems.append(f"person {p['name']}: unknown entity {p['entity_id']}")
-        if score.is_service_provider(p["name"]):
-            problems.append(f"person {p['name']}: is a service provider and must be excluded")
-        for item in p["evidence"]:
-            if item["tier"] not in score.ROLE_TIERS:
-                problems.append(f"person {p['name']}: unknown tier {item['tier']}")
-            if not str(item.get("source", "")).startswith("http"):
-                problems.append(f"person {p['name']}: evidence without a URL")
+        name = p.get("name")
+        if not isinstance(name, str) or not name.strip():
+            problems.append("person without a name")
+            continue
+        if p.get("entity_id") not in entity_ids:
+            problems.append(f"person {name}: unknown entity {p.get('entity_id')}")
+        if not isinstance(p.get("name_complete"), bool):
+            problems.append(f"person {name}: name_complete must be true or false")
+        if score.is_service_provider(name):
+            problems.append(f"person {name}: is a service provider and must be excluded")
+        if not p.get("evidence"):
+            problems.append(f"person {name}: no evidence")
+        for item in p.get("evidence", []):
+            if item.get("tier") not in score.ROLE_TIERS:
+                problems.append(f"person {name}: unknown tier {item.get('tier')}")
+            if not item.get("origin"):
+                problems.append(f"person {name}: evidence without an origin")
+            if not _is_url(item.get("source")):
+                problems.append(f"person {name}: evidence without a URL")
     for r in ev["open_routes"]:
-        if not 0.0 <= r["p_success"] <= 1.0:
-            problems.append(f"route {r['route'][:30]}: p_success out of range")
+        if not _unit(r.get("p_success")) or not r.get("origin"):
+            problems.append(f"route {str(r.get('route'))[:30]}: needs an origin and p_success in [0, 1]")
     return problems
 
 
+def untraced_sources(ev: dict) -> list[str]:
+    """Cited URLs that no logged step retrieved. Each is a claim the log cannot reproduce."""
+    seen = {str(s.get("target", "")).rstrip("/") for s in ev["steps"]}
+    cited = [sig.get("source") for e in ev["entities"] for sig in e.get("signals", [])]
+    cited += [i.get("source") for p in ev["people"] for i in p.get("evidence", [])]
+    cited += [x.get("source") for x in ev["excluded"]]
+    return sorted({c for c in cited if isinstance(c, str) and c.rstrip("/") not in seen})
+
+
+def rejected_case(case: dict, problems: list[str], compliance: dict | None = None) -> dict:
+    """Fail closed: a log that is malformed or breaks the no-contact policy yields no answer."""
+    return {"case_id": case["id"], "label": case.get("label", case["id"]), "status": "rejected",
+            "identified": False, "people": [], "entities": [], "findability": None,
+            "validation_problems": problems,
+            "compliance": compliance or {"actions": 0, "violations": [], "warnings": []}}
+
+
 def evaluate_case(case: dict, ev: dict) -> dict:
+    problems = validate(ev, case["id"])              # validate BEFORE anything reads the evidence
+    hard_stop = [p for p in problems if "service provider" not in p]
+    if hard_stop:
+        return rejected_case(case, problems)
+    compliance = guardrails.audit_log(ev["steps"])
+    if compliance["violations"]:
+        return rejected_case(case, problems, compliance)
+
     pre = classify.pre_research(case)
     post = classify.post_recon(ev)
     ent = score.entity_probabilities(ev["entities"], ev.get("unseen_entity_mass", 0.0))
+    names = {e["id"]: e["name"] for e in ev["entities"]}
 
-    people = []
+    people, excluded = [], list(ev["excluded"])
     for p in ev["people"]:
+        if score.is_service_provider(p["name"]):     # excluded by rule, not just reported
+            excluded.append({"name": p["name"], "reason": "service provider (pattern match)",
+                             "source": p["evidence"][0]["source"]})
+            continue
         p_role = score.role_probability(p["evidence"])
         p_ent = ent[p["entity_id"]]["p"]
-        conf = round(p_ent * p_role, 3)
+        conf = p_ent * p_role                        # band decided on the unrounded value
         people.append({
             "name": p["name"],
             "role_claimed": p["role_claimed"],
-            "entity": next(e["name"] for e in ev["entities"] if e["id"] == p["entity_id"]),
+            "entity": names[p["entity_id"]],
             "p_entity": p_ent,
             "p_role": round(p_role, 3),
-            "confidence": conf,
-            "verdict": score.verdict(conf),
+            "confidence": round(conf, 3),
+            "verdict": score.decide(conf, p["evidence"], p["name_complete"]),
             "name_complete": p["name_complete"],
             "independent_origins": len({i["origin"] for i in p["evidence"]}),
             "sources": [i["source"] for i in p["evidence"]],
         })
-    people.sort(key=lambda r: r["confidence"], reverse=True)
-    best = people[0] if people else None
-    identified = bool(best and best["confidence"] >= 0.80 and best["name_complete"])
+    people.sort(key=lambda r: (-r["confidence"], r["name"]))
+    identified = any(p["verdict"] == "IDENTIFIED" for p in people)
+    routes, discount = ev["open_routes"], ev.get("correlation_discount", 0.0)
 
     return {
         "case_id": case["id"],
         "label": case["label"],
+        "status": "ok",
         "pre_research": pre,
         "post_recon": post,
         "entities": [{"name": e["name"], **ent[e["id"]]} for e in ev["entities"]],
         "unseen_entity_mass": ev.get("unseen_entity_mass", 0.0),
         "people": people,
-        "excluded": ev["excluded"],
+        "excluded": excluded,
         "lookalikes": ev.get("lookalikes", []),
         "identified": identified,
-        "findability": round(score.findability(ev["open_routes"], ev.get("correlation_discount", 0.0)), 3),
-        "open_routes": ev["open_routes"],
-        "compliance": guardrails.audit_log(ev["steps"]),
-        "validation_problems": validate(ev),
+        # None once identified: "can it be found?" has no meaning for a solved case.
+        "findability": None if identified else round(score.findability(routes, discount), 3),
+        "findability_unattended": None if identified else round(score.findability(
+            [r for r in routes if not r.get("needs_human")], discount), 3),
+        "open_routes": routes,
+        "compliance": compliance,
+        "validation_problems": problems,
+        "untraced_sources": untraced_sources(ev),
         "playbook": [r[0] for r in plan.playbook_for(pre["input_type"])],
     }
 
 
 def run(data_dir: Path, out_dir: Path) -> list[dict]:
-    cases = json.loads((data_dir / "cases.json").read_text())
+    cases = json.loads((data_dir / "cases.json").read_text(encoding="utf-8"))
     results = []
-    for case in cases:
-        ev = json.loads((data_dir / "evidence" / f"{case['id']}.json").read_text())
-        results.append(evaluate_case(case, ev))
+    for case in cases:                                # one bad case must not sink the batch
+        try:
+            ev = json.loads((data_dir / "evidence" / f"{case['id']}.json").read_text(encoding="utf-8"))
+            results.append(evaluate_case(case, ev))
+        except (OSError, ValueError, KeyError, TypeError) as exc:
+            results.append(rejected_case(case, [f"{type(exc).__name__}: {exc}"]))
     out_dir.mkdir(parents=True, exist_ok=True)
-    (out_dir / "results.json").write_text(json.dumps(results, indent=2))
-    (out_dir / "tables.md").write_text(render_tables(results))
+    (out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
+    (out_dir / "tables.md").write_text(render_tables(results), encoding="utf-8")
     return results
 
 
 def render_tables(results: list[dict]) -> str:
     """Compact console/markdown summary. The full report is built by report.py."""
     from . import report  # local import: report.py imports this module
-    parts = ["## Ranking (generated)", "", report.ranking(results)]
+    ok = [r for r in results if r.get("status") == "ok"]
+    parts = ["## Ranking (generated)", "", report.ranking(ok)]
     for r in results:
+        if r.get("status") != "ok":
+            parts += ["", f"## {r['label']} (REJECTED)", "", *[f"- {p}" for p in r["validation_problems"]],
+                      *[f"- policy violation at step {v['n']}: {v['reason']}" for v in r["compliance"]["violations"]]]
+            continue
         c = r["compliance"]
         parts += ["", f"## {r['label']} (generated)", "", report.candidates(r), "",
                   f"Identified: **{'yes' if r['identified'] else 'no'}**. Findability: **{report.pct(r['findability'])}**. "
@@ -130,6 +210,8 @@
     args = ap.parse_args()
     results = run(args.data, args.out)
     print(render_tables(results))
+    if any(r.get("status") != "ok" for r in results):
+        raise SystemExit(2)                           # CI and batch runners must see the failure
 
 
 if __name__ == "__main__":
```

### A.4 `founder_finder/evaluate.py`

```diff
--- founder_finder/evaluate.py
+++ founder_finder/evaluate.py
@@ -15,48 +15,103 @@
 import json
 from pathlib import Path
 
-REPORT_THRESHOLD = 0.80
+import random
+import re
+import unicodedata
+
+from .score import REPORT_THRESHOLD
+
+BINS = 5
+_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "esq"}
 
 
 def _norm(name: str) -> str:
-    return " ".join(name.lower().replace(".", "").split())
+    """Fold accents and case, drop bracketed notes, punctuation and generational suffixes."""
+    s = unicodedata.normalize("NFKD", name)
+    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
+    s = re.sub(r"\([^)]*\)", " ", s)
+    if "," in s and len(s.split(",")) == 2 and s.split(",")[1].strip() not in _SUFFIXES:
+        s = " ".join(reversed(s.split(",")))                      # "Smith, Jane" -> "Jane Smith"
+    tokens = [t for t in re.sub(r"[^a-z ]", " ", s.replace("-", " ").replace(".", "")).split() if t not in _SUFFIXES]
+    return " ".join(tokens)
+
+
+def _same_person(a: str, b: str) -> bool:
+    """Equal after normalisation, or same first and last token (middle names and initials ignored)."""
+    x, y = _norm(a).split(), _norm(b).split()
+    return bool(x and y) and (x == y or (len(x) > 1 and len(y) > 1 and (x[0], x[-1]) == (y[0], y[-1])))
+
+
+def _ece(rows: list[tuple[float, bool]]) -> float | None:
+    if not rows:
+        return None
+    bins: dict[int, list[tuple[float, bool]]] = {}
+    for conf, ok in rows:
+        bins.setdefault(min(max(int(conf * BINS), 0), BINS - 1), []).append((conf, ok))
+    return sum(len(b) / len(rows) * abs(sum(c for c, _ in b) / len(b) - sum(o for _, o in b) / len(b)) for b in bins.values())
+
+
+def _ci(rows: list[tuple[float, bool]], reps: int = 1000, seed: int = 0) -> list[float] | None:
+    """Bootstrap 90% interval. Binned ECE is biased upwards on small samples; never quote it bare."""
+    if len(rows) < 2:
+        return None
+    rng = random.Random(seed)
+    xs = sorted(_ece([rng.choice(rows) for _ in rows]) for _ in range(reps))
+    return [round(xs[int(0.05 * reps)], 3), round(xs[int(0.95 * reps) - 1], 3)]
 
 
 def evaluate(results: list[dict], gold: list[dict], threshold: float = REPORT_THRESHOLD) -> dict:
-    gold_by_id = {g["case_id"]: {_norm(n) for n in g["accepted_names"]} for g in gold}
-    answered = correct = wrong = abstained = abstain_ok = 0
-    brier_terms, bins = [], {}
-    for r in results:
-        truth = gold_by_id.get(r["case_id"])
-        if truth is None:
+    gold_ids = [g["case_id"] for g in gold]
+    if len(set(gold_ids)) != len(gold_ids):
+        raise ValueError("duplicate case_id in gold")
+    by_id = {r["case_id"]: r for r in results}
+    answered = correct = wrong = abstained = unavoidable = findable = no_result = 0
+    scored: list[tuple[float, bool]] = []            # top candidates only; cases without one are excluded
+    for g in gold:
+        truth = g["accepted_names"]
+        findable += bool(truth)
+        r = by_id.get(g["case_id"])
+        if r is None or r.get("status", "ok") != "ok":
+            no_result += 1                           # a crashed or rejected case is a miss, not a non-event
+            abstained += 1
+            unavoidable += not truth
             continue
         top = r["people"][0] if r["people"] else None
         conf = top["confidence"] if top else 0.0
-        is_right = bool(top and _norm(top["name"]) in truth)
-        # Calibration uses every top candidate, reported or not.
-        brier_terms.append((conf - (1.0 if is_right else 0.0)) ** 2)
-        b = min(int(conf * 5), 4)                      # five bins: 0-20%, ..., 80-100%
-        n, s, k = bins.get(b, (0, 0.0, 0))
-        bins[b] = (n + 1, s + conf, k + int(is_right))
-        if top and conf >= threshold:
+        is_right = bool(top) and any(_same_person(top["name"], t) for t in truth)
+        if top:
+            scored.append((conf, is_right))
+        # "Reported" means what the pipeline itself would report, not just a score over the bar.
+        reported = r["identified"] if "identified" in r and threshold == REPORT_THRESHOLD else bool(
+            top and conf >= threshold and top.get("name_complete", True))
+        if reported:
             answered += 1
-            correct += int(is_right)
-            wrong += int(not is_right)
+            correct += is_right
+            wrong += not is_right
         else:
             abstained += 1
-            abstain_ok += int(not truth)               # right to abstain when nobody is findable
-    n = answered + abstained
-    ece = sum(cnt / n * abs(s / cnt - k / cnt) for cnt, s, k in bins.values()) if n else 0.0
+            unavoidable += not truth
+    n = len(gold)
+    ece = _ece(scored)
+    table = {}
+    for b in range(BINS):
+        rows = [(c, o) for c, o in scored if min(max(int(c * BINS), 0), BINS - 1) == b]
+        if rows:
+            table[f"{b * 20}-{b * 20 + 20}%"] = {"n": len(rows), "mean_conf": round(sum(c for c, _ in rows) / len(rows), 3),
+                                                 "accuracy": round(sum(o for _, o in rows) / len(rows), 3)}
     return {
         "cases": n,
-        "coverage": answered / n if n else 0.0,                       # share of cases answered
-        "precision": correct / answered if answered else None,        # of answers, share correct
-        "false_attribution_rate": wrong / n if n else 0.0,            # THE metric to minimise
-        "abstention_accuracy": abstain_ok / abstained if abstained else None,
-        "brier": sum(brier_terms) / len(brier_terms) if brier_terms else None,
+        "cases_without_result": no_result,
+        "coverage": answered / n if n else 0.0,                            # share of all cases with a reported person
+        "precision": correct / answered if answered else None,             # of reported, share correct
+        "recall_on_findable": correct / findable if findable else None,    # of cases with a known founder, share reported correctly
+        "false_attribution_rate": wrong / n if n else 0.0,                 # THE metric to minimise
+        "unavoidable_abstention_share": unavoidable / abstained if abstained else None,  # of abstentions, share with nobody findable
+        "calibration_n": len(scored),                                      # cases that had a top candidate
+        "brier": sum((c - o) ** 2 for c, o in scored) / len(scored) if scored else None,
         "expected_calibration_error": ece,
-        "reliability_bins": {f"{b * 20}-{b * 20 + 20}%": {"n": c, "mean_conf": round(s / c, 3), "accuracy": round(k / c, 3)}
-                             for b, (c, s, k) in sorted(bins.items())},
+        "ece_90pct_interval": _ci(scored),
+        "reliability_bins": table,
     }
 
 
```

### A.5 `founder_finder/report.py`

```diff
--- founder_finder/report.py
+++ founder_finder/report.py
@@ -15,8 +15,8 @@
 from . import pipeline, plan, score
 
 
-def pct(x: float) -> str:
-    return f"{round(x * 100)}%"
+def pct(x: float | None) -> str:
+    return "n/a" if x is None else f"{round(x * 100)}%"
 
 
 def _cell(text: str) -> str:
@@ -24,13 +24,15 @@
 
 
 def _link(url: str) -> str:
-    return f"<{url}>" if url.startswith("http") else f"`{_cell(url)}`"
+    if url.startswith(("http://", "https://")) and " " not in url:
+        return f"<{url.replace('|', '%7C')}>"
+    return f"`{_cell(url).replace('`', "'")}`"
 
 
 def ranking(results: list[dict]) -> str:
     rows = ["| Rank | Case | Input type | Input completeness (0-10) | Projected difficulty (input only) | Automation obstacles (0-10, after recon) | Tool calls | hit / partial / miss / blocked | Best candidate confidence | Findability |",
             "|---|---|---|---|---|---|---|---|---|---|"]
-    ordered = sorted(results, key=lambda r: r["findability"], reverse=True)
+    ordered = sorted(results, key=lambda r: (not r["identified"], -(r["findability"] or 0.0)))
     for i, r in enumerate(ordered, 1):
         o = r["post_recon"]["outcomes"]
         best = r["people"][0]["confidence"] if r["people"] else 0.0
@@ -57,7 +59,7 @@
     for e in r["entities"]:
         rows.append(f"| {_cell(e['name'])} | {pct(e['raw'])} | {'yes' if e['hard_link'] else 'no'} | {pct(e['p'])} |")
     if r["unseen_entity_mass"]:
-        total = sum(e["raw"] for e in r["entities"]) + r["unseen_entity_mass"]
+        total = max(1.0, sum(e["raw"] for e in r["entities"] if not e["hard_link"]) + r["unseen_entity_mass"])
         rows.append(f"| *A company not yet seen* | {pct(r['unseen_entity_mass'])} | n/a | {pct(r['unseen_entity_mass'] / total)} |")
     return "\n".join(rows)
 
@@ -65,7 +67,7 @@
 def trace(ev: dict) -> str:
     rows = ["| # | Stage | Tool | Query or URL | Outcome | What it told us |", "|---|---|---|---|---|---|"]
     for s in ev["steps"]:
-        rows.append(f"| {s['n']} | {s['stage']} | {s['tool']} | {_link(s['target'])} | {s['outcome']} | {_cell(s['finding'])} |")
+        rows.append(f"| {s['n']} | {_cell(s['stage'])} | {_cell(s['tool'])} | {_link(s['target'])} | {s['outcome']} | {_cell(s['finding'])} |")
     return "\n".join(rows)
 
 
@@ -114,8 +116,11 @@
 
 def build(data_dir: Path, template: Path, out: Path) -> str:
     results = pipeline.run(data_dir, out.parent)
+    rejected = [r["case_id"] for r in results if r.get("status") != "ok"]
+    if rejected:
+        raise SystemExit(f"report not built: rejected cases {rejected}; see results.json")
     by_id = {r["case_id"]: r for r in results}
-    ev = {cid: json.loads((data_dir / "evidence" / f"{cid}.json").read_text()) for cid in by_id}
+    ev = {cid: json.loads((data_dir / "evidence" / f"{cid}.json").read_text(encoding="utf-8")) for cid in by_id}
 
     def fill(m: re.Match) -> str:
         key, _, arg = m.group(1).partition(":")
@@ -143,8 +148,8 @@
             return str(sum(r["post_recon"]["tool_calls"] for r in results))
         raise KeyError(f"unknown placeholder {m.group(0)}")
 
-    text = re.sub(r"\{\{([A-Z_]+(?::[a-z0-9_]+)?)\}\}", fill, template.read_text())
-    out.write_text(text)
+    text = re.sub(r"\{\{([A-Z_]+(?::[a-z0-9_]+)?)\}\}", fill, template.read_text(encoding="utf-8"))
+    out.write_text(text, encoding="utf-8")
     return text
 
 
```
