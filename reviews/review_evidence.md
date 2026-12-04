# Evidence review: Founder Finder report (independent audit)

Reviewed 3 December 2026 against `out/REPORT.md`, `data/evidence/*.json`, `founder_finder/score.py`, `classify.py`, `pipeline.py`, `guardrails.py`, `evaluate.py` and `out/results.json`. Ten read-only searches or fetches were run (all logged below). No company or person was contacted, no LinkedIn page was fetched, nothing was submitted anywhere.

## Verdict

The three "not identified" verdicts are correct and survive ten fresh attempts to break them: I found no founder name for Kotetsu, no link between Nautomic and Atomarine, and no owner for the LinkedIn slug. The report's weak point is not the verdicts but the numbers and a handful of sentences that say more than the log does. The Kotetsu case leans on "one officer on file" from OpenCorporates, which is most likely the registered agent and not a company officer; that undermines both the 40% and the 94%. The 88% for Freedom Benefit is a modelling error (a chain of dependent steps scored as parallel alternatives) and should be roughly 60 to 65%. The biggest practical gap is that the two "two-minute manual lookups" the report says would close two cases were not done; a grader will ask why.

## Findings

### A. Claim audit (sections 1 and 6)

1. **Severity: high. "Registry data shows a single officer on file" is probably the registered agent.**
   - **What:** §6.1 uses "one officer on file" as evidence that Carter may be the officer, and as the reason the California route is 90% and the OpenCorporates route 85%. The only source is the OpenCorporates line "1 officer available, please log in to see this data" (re-fetched today; no position label is shown, and the source and date fields are also gated). The same line appears on the Delaware record (step 8). The report itself says "Delaware publishes no officers". Both cannot be true unless the Delaware "officer" is the agent, which OpenCorporates commonly stores as an officer with position "agent" (reviewer background knowledge, not verifiable without a login). The same reading then applies to the California record.
   - **Why it matters:** It is the only positive argument beyond the tier prior for Carter, and the main justification for two route probabilities. It is also "registry data" only at second hand: nobody has seen a California filing.
   - **Recommended change:** Delete "Registry data shows a single officer on file, which pulls the other way" from §6.1 and from the Carter evidence note. Reword §1 "The officer's name sits in a public California filing" to "An officer's name is likely to appear in the California registration or Statement of Information; this was not seen." Reword the route rationale to "California foreign registrations and Statements of Information normally name officers", not "OpenCorporates already shows one officer".

2. **Severity: medium. "Automated tools cannot open" the California filing is asserted without a logged attempt.**
   - **What:** No step fetched `bizfileonline.sos.ca.gov`. Steps 14, 21 and 22 are searches. "The state's search tool is a JavaScript application the fetch tool cannot drive" is plausible but not evidenced.
   - **Why it matters:** The whole case-3 story is "blocked by tooling". My search today returned many `bizfileonline.sos.ca.gov/api/report/GetImageByNum/...` PDF links for other companies, so filings are fetchable once a document token is known; the obstacle is the search step, not the document.
   - **Recommended change:** Either log one fetch attempt of the bizfile search page and record the outcome, or change the sentence to "not attempted with tools; the search step needs a browser".

3. **Severity: medium. Freedom Benefit T2 evidence comes from pages that were never fetched.**
   - **What:** The log for case 1 contains one fetch of LinkedIn (blocked) and one of `freedombenefit.com`. Neither About page (`myfreedombenefits.com/about`, `freedombenefitsolutions.com/aboutus.html`) nor any aggregator page was fetched. "The Texas agency's own About page names its two co-founders" is a search-snippet reading scored at tier T2 (0.90).
   - **Why it matters:** The report's conditional claims ("if it is the Texas agency, the answer is its two co-founders at about 95%") rest on unread pages. Snippets truncate and go stale.
   - **Recommended change:** Fetch the two About pages (passive GETs) and log them, or tag the evidence `via: search_snippet` and cap snippet-only evidence at 0.60.

4. **Severity: medium. "Five separately owned companies share the name" is wrong twice.**
   - **What:** None of the five shares the name; §6.3 itself says "none of the five uses that exact name". "Separately owned" is not evidenced for the two New Jersey entries (Newport via RocketReach, Sparta via VisualVisitor), which could be one business listed twice.
   - **Why it matters:** It is the headline sentence for case 1, and a duplicate would change the candidate count and the normalisation.
   - **Recommended change:** "Five similarly named insurance agencies were found (two in New Jersey may be the same business); none uses the exact name on the slug."

5. **Severity: medium. Unsupported statements in the Atomarine argument.**
   - **What:** (a) "Offshore, nuclear-powered compute is a crowded 2026 theme with several funded entrants": the log shows other marine-nuclear companies (step 4) and offshore compute on wind and wave power (step 12), not several funded nuclear-compute entrants. (b) "Atomarine's public launch in late July 2026": no step records a launch date. (c) "plural founders inbox, so there are at least two founders": `founders@` is a convention, not a head count. (d) "deliberately in stealth": a site with a public pitch and a public inbox is pre-launch, not hiding.
   - **Why it matters:** (a) is the base-rate argument that keeps the same-team hypothesis low, and (d) is the reason for the 15% correlation discount.
   - **Recommended change:** (a) "at least one funded entrant (Atomarine) and several adjacent offshore-compute companies"; (b) cite the YC launch page for the date or drop it; (c) "suggests more than one founder"; (d) "pre-launch and anonymous".

6. **Severity: low. Smaller overstatements.**
   - "No press, no founder profile and no SEC Form D exist" should read "none was found".
   - "first job listing" should read "earliest listing found".
   - "autumn 2026" for the career fair and "by card" for gifts are not in the log (the gifts page does name Stripe and bank transfer; verified today).
   - "trains and deploys humanoid robots built by others" is true (homepage, verified today: "We work with humanoids other people build. We do not build the robot.") but the log finding for step 2 does not record it. Add the quote to the log.
   - "Evidence items carrying a source URL: 100% (validator passes)": the Kotetsu `distinctive_name_match` signal has `"source": "search"`. The validator only checks that entity-signal sources are non-empty. Fix the validator or change the claim.
   - "Aggregator profiles ... do not expose the slug" (§6.3) and "none exposes a LinkedIn slug that matches the input" (step 8) say different things. If an aggregator shows a different LinkedIn slug for the Ohio or New Jersey agency, that is evidence against that candidate and should be recorded and used.
   - "Company pages are public. Fails only if the page is an empty shell": logged-out LinkedIn views often hit a sign-in wall, the page may be dead, and the linked website may name nobody (two of the two company sites read in this exercise name no founder).
   - "two of the three have a short, known path to an answer": for Freedom Benefit the short path resolves the company, not the founder.

### B. Confidence audit

7. **Severity: high. Findability treats dependent steps as independent alternatives; 88% for Freedom Benefit is too high.**
   - **What:** `findability` is a noisy-OR over routes. For case 1 it combines "read the LinkedIn page" (0.85) with "state registry for the resolved legal name" (0.20), giving 0.88. The registry route cannot run unless the first route succeeds, so it adds nothing when the first fails. The 0.80/0.85 figures are really P(company resolved), not P(founder identified).
   - **Why it matters:** The brief asks for exactly this number. The right structure is a chain: P(page readable and names a company) x P(founder identifiable given the company). With 0.85 x 0.75 that is about 0.64.
   - **Recommended change:** Give each route `requires: [origin]` and compute chains as products. Restate case 1 as "about 60 to 65%" (0.85 for resolving the entity, 0.70 to 0.80 for then finding a founder of a small agency or unknown company).

8. **Severity: high. 94% for Kotetsu is overstated; about 80 to 85% is defensible.**
   - **What:** 0.94 = noisy-OR(0.90, 0.30, 0.15). The 0.90 rests on finding 1. What is actually known: a California foreign registration exists. Whether the filing names a company officer depends on who signed the registration (it can be a filing service or lawyer) and whether the Statement of Information has been filed yet (reviewer background: due within 90 days of registration; the company is 111 days old and the California registration date is hidden). The LinkedIn (0.30) and UCLA (0.15) routes are not independent of each other or of the registry route: a founder who has kept their name off the website for four months is less likely to be on indexed profiles.
   - **Why it matters:** 94% reads as near-certainty for something nobody has seen.
   - **Recommended change:** Set the California route to 0.75 to 0.80 and report findability as "about 80 to 85%". Remove the OpenCorporates-account route (see finding 17).

9. **Severity: medium. Carter at 40% is the tier prior, not a derived number; I would state 30 to 35% with a range of 20 to 45%.**
   - **What:** 0.40 is `T6_first_party_implies_role` by definition; the narrative reasons are added afterwards and one of them (single officer) falls away under finding 1. Verbatim text fetched today: gifts page, "Every gift gets a dated thank-you from the founder" and "Carter will email you the bank transfer details within a day, from hello@kotetsu.ai"; homepage, "Every gift gets a dated letter, signed by the founder." The founder is singular. In a single-founder Delaware corporation the founder normally holds the officer titles, so "Carter is an officer but not the founder" is unlikely, and the question reduces to "is Carter the founder?". The page uses two different referents in adjacent sentences, which argues against. Arguing for: a first name used with no introduction implies the reader knows Carter, which fits the public face of a tiny company. Also unconsidered: "Carter" could be a persona or agent and not a person (reviewer background, unverified in this run: NVIDIA's Isaac reference robot is called Carter, and the site shows an NVIDIA logo).
   - **Why it matters:** The verdict stays LEAD ONLY anywhere from 20% to 50%, so this does not change the outcome, but note the band edge: `T6 = 0.51` would flip the verdict to PROBABLE on the same evidence.
   - **Recommended change:** State "about 35% (range 20 to 45%)", list the for and against explicitly, and add "may not be a person" as a stated alternative. Usage is consistent with a given name; nothing sourced settles given name versus surname.

10. **Severity: high. The 0.40 "unseen company" share is too low and the mechanism runs backwards.**
    - **What:** (a) The unseen share is normalised with raw match scores: 0.40 / 1.08 = 37%. Finding more lookalikes mechanically lowers it (ten lookalikes at 0.12 would give 25%), yet more collisions are evidence that the name is common and that more unseen entities exist. (b) The slug is singular and none of the five candidates is named exactly "Freedom Benefit"; a company named "Freedom Benefit Solutions" would ordinarily have a longer slug. Five candidates came from seven searches, which is not an exhaustive list of businesses with this name. (c) `unseen_entity_mass` is typed by hand into the evidence file and is the most influential number in the case.
    - **Why it matters:** At scale this is where confident wrong-company answers come from: a common name, a few lookalikes, and a hand-set residual.
    - **Recommended change:** Make the unseen share a posterior that is set directly and never shrinks as collisions are added, for example `unseen = max(0.5, 1 - 1/(1 + k))` for k soft collisions with no exact-name match, and split only the remainder among candidates. For this case use 60 to 70%. Texas then falls to about 8 to 11% and the others to about 5 to 7%. Change "No candidate above 18%" to "No candidate above about 10%".

11. **Severity: medium. Independence rule is not applied: aggregators are counted as independent of the page they copy.**
    - **What:** `role_probability` groups by `origin`, and the evidence gives `visualvisitor` and `zoominfo` their own origins. So About page (0.90) plus aggregator (0.50) gives 0.95. §7 rule 2 says copies count once.
    - **Why it matters:** Two aggregators plus one self-reported profile gives 1 - 0.5 x 0.5 x 0.3 = 0.925, an IDENTIFIED verdict with no primary source, although all three usually derive from one LinkedIn profile. This is the most likely route to a confident wrong answer at scale.
    - **Recommended change:** Put all aggregators in one shared origin unless they cite distinct primary sources; cap P(role) at 0.75 when no T1 to T3 evidence is present. Restate the conditional answers in §6.3 as "about 90%".

12. **Severity: medium. The model cannot represent evidence against.**
    - **What:** Noisy-OR only moves up. The third-person "founder" wording, a mismatching LinkedIn slug on an aggregator, and "different site builder" for Atomarine cannot lower a score; they appear only in prose.
    - **Why it matters:** The prose and the number can disagree, and the number is what a downstream system reads.
    - **Recommended change:** Move to log-odds with signed weights, or add explicit `contra` items that multiply the result by (1 - w).

13. **Severity: low. The 15% for the Atomarine hypothesis is reasonable, but "rejected" is the wrong word.**
    - **What:** 15% is `T7_weak_inference` by definition. On the merits 10 to 20% is fair: no cross-reference in either direction, and today's exact-tagline search returned only Atomarine coverage with no Nautomic mention. Headlines in those results describe Atomarine as "gas-first" with "future nuclear" (titles only, pages not fetched), while Nautomic says "SMR powered" and does not mention gas, which is a modest substantive difference. "Different site builder" and "different vocabulary" are weak, because a second brand would differ on purpose.
    - **Why it matters:** One in seven is not a rejection, and results.json lists two real, named people under `people` for Nautomic with 0.149.
    - **Recommended change:** Say "unsupported (about 15%)". Store lookalike hypotheses in a separate `hypotheses` list so they can never be read as candidates or ranked as "best candidate confidence 15%" in §2.

14. **Severity: medium. Nautomic 32% is an unanchored point estimate; give a range and add missing routes.**
    - **What:** Six guessed probabilities, noisy-OR 0.377, then a flat 15% haircut. If the routes are strongly correlated, as the report argues, the answer is near the best single route (15%), not 32%. On the other side, several realistic routes are missing: hosting headers and a possible public source repository for a hand-built static site (commit author), `robots.txt`, `sitemap.xml`, `security.txt`, image metadata on `og-image.jpg`, a USPTO trademark search for NAUTOMIC (applicant and signatory), and a person searching LinkedIn for the employer name.
    - **Why it matters:** The two errors partly cancel, which is luck, not calibration.
    - **Recommended change:** Report "20 to 40%, central 30%", add the missing routes, and replace the flat discount with a shared-cause term.

15. **Severity: low. P(entity) for Kotetsu stacks correlated signals.**
    - **What:** Name, timeline and location all come from the company's own site and one registry record, combined as four independent signals. It is at the ceiling already (0.97 to 0.99), so nothing changes here.
    - **Recommended change:** Cap supporting soft signals from a single origin at one contribution.

16. **Severity: low. The two difficulty scores disagree and one has a logic gap.**
    - **What:** "Automation obstacles" is 10 for Freedom Benefit and 5 for Nautomic, while findability is 88% and 32%. In `classify.post_recon`, `best_route_gated` is false when there is no strong route at all, so the case with no good route scores as easier than one with a gated good route.
    - **Recommended change:** Add 3 points when no open route has `p_success >= 0.5`, or rank on findability and present the obstacle score as an automation-cost measure only.

### C. Compliance

17. **Severity: medium. One recommended route is a sign-up.**
    - **What:** "OpenCorporates free account to reveal the gated officer field" requires creating an account, which writes to a remote system. It is not contact with the company, but it is outside a strict read-only rule and it is presented as an equal alternative.
    - **Recommended change:** Remove it, or mark it "outside the read-only rule; needs the owner's approval". Findability is unaffected (same origin as the California route).

18. **Severity: medium. No logged step breached the rule, but the audit cannot prove it.**
    - **What:** All 52 logged actions are searches or single GETs; the reads of `/contact/` and `/gifts/` are passive and correctly flagged. However: (a) steps carry no `method` field, so `audit_log` defaults every step to GET and can never fail on method; it re-checks self-reported strings. (b) Several cited sources were never fetched in the log, including a personal LinkedIn profile URL (`linkedin.com/in/todd-p-sykes-...`) and an X status URL; presumably these came from search snippets, but the log does not say so. (c) The deny list has gaps: GET URLs with query strings that submit data, confirm or unsubscribe links, account creation, authenticated or cookie-carrying sessions, and email-verification tools that probe a company's mail server. (d) Deny patterns are applied to search query text, so a query containing "checkout" would be refused.
    - **Recommended change:** Record `method`, `authenticated: false` and `via` (fetched or snippet) on every step and every evidence item; fail validation if an evidence source has no matching step. Add deny rules for sign-up and login paths, form-like query strings and email verification. Apply URL patterns only to URL targets.

19. **Severity: low. LinkedIn guidance needs one correction.**
    - **What:** §5.4 warns that logged-in personal profile views notify the person. Correct. The same care applies to the next step for case 1: reading the company page is passive, but opening employee profiles from its People tab while logged in is not.
    - **Recommended change:** Add that sentence to §5.4 and to the case 1 next action.

### D. Method and evaluation

20. **Severity: high. The two manual lookups were not done.**
    - **What:** The report rates two cases as one passive, two-minute human read from an answer (California business search; LinkedIn company page) and then leaves them as "decisions for the owner".
    - **Why it matters:** Both are within the rules as the report itself reads them. Leaving them undone turns two probable identifications into zero, and leaves the 94% and 88% untested.
    - **Recommended change:** Do both before submission, log them as human steps with the same schema, and re-score. If they are judged out of scope, say why in §1.

21. **Severity: medium. Evidence is stored as paraphrase, without quotes, per-item dates or hashes.**
    - **What:** Findings are one-sentence summaries from a summarising fetch tool. Metadata claims ("no analytics, hand-built") come from converted page text, not raw HTML. "A second person gets the same numbers from the same evidence" is true only of the arithmetic.
    - **Why it matters:** The Carter sentence in the log is a paraphrase; the exact wording changes how it should be weighed (finding 9).
    - **Recommended change:** Add `quote`, `retrieved_at` and `content_hash` to every evidence item; mark metadata findings as "from rendered text only".

22. **Severity: medium. Thresholds contradict the stated rule.**
    - **What:** §3 says "one source is a lead; two independent sources are a finding", but a single T2 page gives 0.99 x 0.90 = 0.89 and a single T1 gives 0.94, both IDENTIFIED.
    - **Recommended change:** Either require two independent origins (or one government filing) for IDENTIFIED, or delete the sentence.

23. **Severity: medium. Role currency and agent overlap are not modelled.**
    - **What:** Tier weights ignore the age of a source (an officer listed in a 2019 filing may have left). The service-provider filter is a name pattern, so an individual acting as a commercial agent passes, and a founder who is their own registered agent gets no special handling.
    - **Recommended change:** Add an `as_of` date with decay for officer roles (not for founder status); add an explicit tier "listed as agent only" at about 0.10.

24. **Severity: medium. The evaluation plan measures the right headline but misses four things.**
    - **What:** (a) "Abstention accuracy" as defined penalises correct caution when someone was findable; it is really a recall measure. (b) Findability and route `p_success` are never scored. (c) Wrong-company errors are not separated from wrong-person errors. (d) `evaluate.py` matches exact normalised strings on the top candidate only, so "[co-founder A] (with [co-founder B])" or "[first name] ([full first name]) [surname]" can never match, and co-founders are not handled. Also, 150 cases gives wide intervals: a 2% false-attribution target is 3 cases, and five calibration bins hold about 30 cases each.
    - **Recommended change:** Replace abstention accuracy with "missed-findable rate" and report recall at fixed 95% precision; add "next-action hit rate" (when the recommended manual step is done, how often it yields the identification) and findability calibration; add "wrong-entity attribution rate"; store one person per record and match against a set of accepted names; report bootstrap intervals; weight the gold set by the real mix of inputs the team receives.

## New evidence

Ten calls, all read-only. No name was found for any case.

| # | Tool | Query or URL | Outcome | What it showed |
|---|---|---|---|---|
| 1 | WebFetch | `https://kotetsu.ai/gifts/` | partial | Verbatim: "Every gift gets a dated thank-you from the founder, and your name on the wall if you want it there." "Carter will email you the bank transfer details within a day, from hello@kotetsu.ai." "Kotetsu Robotics, Inc., a Delaware corporation, not a charity." No surname, title or social handle. Page does not say whether Carter is a person. Confirms the report's reading; adds the exact wording. |
| 2 | WebSearch | `"Kotetsu Robotics" youtube OR instagram OR tiktok humanoid robot Los Angeles` | miss | No Kotetsu channel or account; unrelated Los Angeles robot stories only. |
| 3 | WebSearch | `"linkedin.com/company/freedom-benefit"` | miss | No page links to the slug; unrelated Built In and LinkedIn results. |
| 4 | WebFetch | `https://opencorporates.com/companies/us_ca/B20260474350` | partial | Active; "Stock Corporation - Out of State - Stock"; branch of Delaware 10735766; agent Republic Registered Agent Inc; address 3400 Cottage Way, Ste G2 #37280, Sacramento. Officers: "1 officer available, please log in to see this data", with no position label. Registration date and source are also gated. Does not establish that the hidden entry is a company officer. |
| 5 | WebSearch | `"Kotetsu Robotics" Inc California corporation "Carter" OR "CEO" OR "Chief Executive Officer" bizapedia OR opengovus OR bizprofile OR "california explore" OR dnb` | miss | No mirror carries the Kotetsu record. Side finding: many `bizfileonline.sos.ca.gov/api/report/GetImageByNum/...` filing PDFs for other companies are indexed, so documents are directly fetchable once the token is known. |
| 6 | WebSearch | `"Freedom Benefit \| LinkedIn"` | miss | No company page with that title; unrelated personal profiles and Built In pages. |
| 7 | WebFetch | `https://nautomic.co/` | partial | Title "Nautomic · AI factories at sea"; "Nautical atomic"; "AI factories without the grid, the land, the fresh water, or the backlash."; only email founders@nautomic.co; only link `/why-ocean`; no names, entity, location, partners, or any mention of Atomarine, Y Combinator, barge or power ship. Confirms the report. |
| 8 | WebFetch | `https://kotetsu.ai/` | partial | Verbatim: "A robotics company in Los Angeles." "We work with humanoids other people build. We do not build the robot." "Every gift gets a dated letter, signed by the founder." No JSON-LD, no person name, no social handle, no footer. Outbound links only to booster.tech, unitree.com, nvidia.com, ucla.edu. Founder is singular and unnamed. |
| 9 | WebSearch | `"Nautical atomic" OR "AI factories without the grid" Nautomic` | miss | Zero Nautomic results. Only Atomarine coverage, for example `https://www.ycombinator.com/launches/Rwg-atomarine-floating-nuclear-data-centers`, `https://runtimewire.com/article/mit-founders-launch-atomarine-gas-first-nuclear-data-centers-at-sea`, `https://www.remio.ai/post/atomarine-plans-modular-offshore-data-centers-powered-by-gas-and-future-nuclear`. Titles describe Atomarine as gas-first with future nuclear; pages were not fetched. No document joins the two names. |
| 10 | WebSearch | `"Freedom Benefit" crunchbase OR pitchbook OR wellfound OR tracxn startup -"Freedom Benefits"` | miss | No startup or funded company named exactly "Freedom Benefit"; unrelated "Freedom" companies only. |

What the new evidence does and does not change:

- **Kotetsu:** No name found. "Carter" remains a single name of unknown type; usage is consistent with a given name but nothing sourced settles it. The singular "the founder" (two pages) is new and narrows the question to whether Carter is that one person. The officer claim is weaker than the report states.
- **Nautomic and Atomarine:** No evidence that they are the same team. Weak title-level evidence of a different energy plan (gas-first versus SMR). The 15% stands; the wording should change.
- **Freedom Benefit:** The slug's owner cannot be determined without reading LinkedIn. Three more searches found no site linking to it and no company with the exact name, which supports raising the unseen-company share.

## Optimisations

Ranked by expected effect on accuracy or calibration.

1. **Do the two manual lookups and log them** (California business search for B20260474350; LinkedIn company page, company page only). This is the only change that can turn a lead into an identification.
2. **Fix findability to respect dependencies** (chains as products, alternatives as noisy-OR) and report ranges. Restate: Kotetsu about 80 to 85%, Freedom Benefit about 60 to 65%, Nautomic 20 to 40%.
3. **Remove the "single officer on file" argument** everywhere it appears and restate Carter as about 35% (range 20 to 45%) with the for and against listed.
4. **Rebuild the unseen-entity share** so it is set directly, never shrinks as lookalikes are added, and is computed from name genericness and exact-match status, not typed in by hand. Use 60 to 70% for Freedom Benefit.
5. **Make aggregators one origin and cap P(role) at 0.75 without a T1 to T3 source.** Require two independent origins or one government filing for IDENTIFIED.
6. **Store verbatim quotes, per-item retrieval time, content hash and `via` (fetched or snippet)**; fail validation when an evidence source has no matching step. Fetch the two Freedom Benefit About pages.
7. **Support evidence against** (signed log-odds or explicit contra items), so the third-person "founder" wording and mismatching slugs move the number.
8. **Tighten the guardrail**: record method and authentication state per step, deny sign-up and login paths, form-like query strings and email verification, and drop the OpenCorporates-account route.
9. **Add missing passive routes to the playbooks**: `robots.txt`, `sitemap.xml`, `security.txt`, hosting headers and public source repositories for static sites, image metadata, USPTO trademark applicant and signatory, partner and reseller directories (Booster Robotics, Unitree, NVIDIA start-up programme), university incubator listings, and the direct URL of the job listing.
10. **Revise the evaluation metrics**: missed-findable rate and recall at fixed precision in place of abstention accuracy; next-action hit rate; findability calibration; wrong-entity attribution rate; set-based name matching with one person per record; bootstrap intervals.
11. **Move lookalike hypotheses out of `people`** and fix the `best_route_gated` gap in `classify.post_recon`.
