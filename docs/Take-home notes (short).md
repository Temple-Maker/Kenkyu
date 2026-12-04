# Research take-home: notes

- **Time:** 55 minutes of my own manual work; 70 minutes in total including setting up the AI agent.
- **Tools:** an AI research assistant (Claude) for web search, page reads and logging; my own browser for the California registry and the LinkedIn company page.
- **No contact:** searches and read-only page loads only. No emails, forms, messages, connection requests or bookings. I did not open any personal LinkedIn profiles.
- **Result:** one officer identified from a government filing (Example 3). One company resolved with three unconfirmed names (Example 1). One company anonymous (Example 2).

## Example 3: Kotetsu Robotics, Inc. (Delaware file 10735766)

**Who I found:** **Carter Stambaugh, corporate officer** (specific title not stated; probably the founder).

- Confidence he is an officer of this exact company: **about 95%**.
- Confidence he is also the founder: **about 75%**. No source says so. The company's site speaks of a single founder, names only "Carter", and he signed the company's first state filing.

**Evidence**

- **Government filing.** California "Statement and Designation, Out-of-State Stock Corporation", file B20260474350, filed 10/23/2026. The electronic signature reads Carter Stambaugh, under the statement that the signer is a corporate officer authorised to sign for the corporation.
- **Exact-entity link.** The same filing attaches a Delaware good-standing certificate for KOTETSU ROBOTICS, INC. showing file number **10735766** and incorporation on 14 August 2026, which are the identifiers I was given.
- **Independent corroboration.** The company's own gifts page (kotetsu.ai/gifts) says "Carter" sends the bank-transfer details. I had logged that as a 30% lead before seeing the filing.

**Caveats:** the signature is a typed electronic one and officer status is self-attested; no title such as CEO or President is given; California's officer list (Statement of Information) is not due until 01/21/2027. A public professional profile exists for a Los Angeles software engineer of the same name, which fits the company's location, but it does not mention Kotetsu and I did not open it.

**Steps**

- Exact-name search → company site kotetsu.ai (Los Angeles; works with humanoid robots built by others). The site gives the exact legal name and says it is a Delaware corporation.
- OpenCorporates confirmed the Delaware record and showed a California registration, B20260474350.
- California Secretary of State business search (in my own browser) → record → filing history → downloaded the one filing on record and read the signature block.
- Excluded as not counting: Legalinc Corporate Services (Delaware registered agent); Republic Registered Agent Inc (California agent) and the agent's own listed employee. The "principal address" on the filing is the agent's Sacramento suite, not an office.

**Did not work:** web searches for founder/CEO, "Carter" plus the company, job boards, a UCLA career-fair listing, SEC EDGAR (no Form D), and a search of X. No press or profile names anyone. The name was only in the state filing, which search engines have not indexed and automated tools could not open (bot check).

**Also useful:** first job listing appeared 11 days after incorporation; registered in California about ten weeks after incorporating; exhibited at a 2026 UCLA engineering career fair; takes small "gifts" via Stripe; no Form D. Looks pre-seed and founder-funded.

Links: https://bizfileonline.sos.ca.gov/search/business (search "Kotetsu Robotics" → View History → Download) · https://kotetsu.ai/gifts/ · https://opencorporates.com/companies/us_de/10735766

## Example 1: linkedin.com/company/freedom-benefit

**Who I found:** nobody confirmed. Three unconfirmed names, no titles:

- **Liam Dorpalen-Barry, Jeff Xing, Alex Huang.** An AI search (Grok) reported these as the bookable people on the company's Cal.com team page. When I read that page myself it showed the team ("Freedom", free HR software, New York) and three call types, but no names, so I could not confirm them at source.
- Liam Dorpalen-Barry's public profiles describe a New York founder of a "stealth startup" who previously co-founded and ran ProcureNow. That fits, but nothing I found names Freedom. Confidence he is a founder or officer of this company: **about 45%**. The other two: **about 25% each**; they could equally be sales or onboarding staff.
- A search of X's post archive (24 queries, via Grok) found no post or bio naming anyone at the company.

Company facts:

- The page is called **"Freedom"**: payroll, benefits and HR software; New York, NY; 2–10 employees; privately held. It is a tech start-up, not an insurance agency.
- Most likely the company behind **freedom-hr.com** (free payroll and HR for small businesses; footer and terms name **Freedom Technology, Inc.**; Delaware governing law). Job listings describe the same product and an in-office NYC team. Confidence these are the same company: **about 85%**. The match is on name, tagline, product and city; neither page links to the other.
- Confidence an identification is possible within the constraints: **about 80%**. The LinkedIn page shows two associated members (I did not open the People tab or any profile); job listings refer to a CEO without naming them; a Delaware/New York registry lookup for Freedom Technology, Inc. is still open.

**Steps**

- Automated tools cannot read LinkedIn, so the first pass was name searches. These surfaced five "Freedom Benefits" insurance agencies (Ohio, Texas, North Carolina, New Jersey ×2), each with a documented founder. I did not name any of them because nothing tied them to this slug. That was the right call: the page turned out to be a different company.
- Opened the public company page in my own browser and read the About block only.
- Searched the page's description → job listings → freedom-hr.com → terms of service for the legal entity.

**Also useful:** Crunchbase lists a seed round led by Max Ventures and Four Cities Capital; Grok reports PitchBook shows $5M with Flybridge as a third investor (not verified by me). One data site gives the "headquarters" as a Newark, Delaware suite that is actually a registered agent's address.

**Did not work / traps:** the site names no team (only customer testimonials). Crunchbase's people section is behind a sign-in. Several unrelated companies share the name and have public founders: Freedom (freedom.to, a distraction-blocking app in North Carolina), Freedom HR Solutions (a Las Vegas consultancy), and more than one "Freedom Technologies". None is this company.

Links: https://www.linkedin.com/company/freedom-benefit/about/ · https://freedom-hr.com/ · https://freedom-hr.com/terms-of-service

## Example 2: Nautomic.co

**Who I found:** nobody. Confidence an identification is possible within the constraints: **about 30%** (range 15–45%).

- Site pitches AI data-centre modules at sea powered by small modular reactors. Only contact is a shared founders inbox. No names, legal entity, address or social links, and no third-party mention of the name or domain anywhere I searched.
- Tried and failed or blocked: exact-name, domain and tagline searches; page metadata; domain registration lookup; certificate transparency; web archive; registry search; SEC EDGAR.
- **Trap avoided:** Atomarine (Y Combinator, Summer 2026) has almost the same pitch and two publicly named founders. I found nothing linking the two companies, so I am not naming Atomarine's founders. I'd put "same team, second brand" at about 15%, unsupported.
- Open routes, all low-yield: employer-name search in people data, state registries, trademark filings, domain records.

Links: https://nautomic.co · https://nautomic.co/why-ocean

## How I worked, and what I'd make repeatable

1. **Resolve the entity before looking for people.** Most wrong answers are a real founder at the wrong company. Examples 1 and 2 both had convincing lookalikes.
2. **Rank sources.** Government filing > company's own page > press > self-reported profile > data aggregator > inference. One source is a lead; two independent ones are a finding.
3. **Exclude service providers by rule** (registered agents, incorporators, their employees).
4. **Log every step with its outcome**, including dead ends, so the next person does not repeat them.
5. **Score conservatively:** confidence = chance it's the right company × chance the person holds the role. Report a lead as a lead.

Lesson from this run: the input alone is a poor guide to difficulty. The website (Example 2) looked easiest and was hardest; the LinkedIn link (Example 1) looked hardest and resolved in one page read. A quick reconnaissance pass should come before prioritising.

*A longer appendix with the full step log, scoring model, evaluation plan and two independent reviews is available on request.*
