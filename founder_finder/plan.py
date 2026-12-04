"""Steps 2 and 3: the process and the tools for each step.

STAGES is the generic pipeline. PLAYBOOKS orders the source routes for each input
type, best first. Each route names the tool used in this run and the production
alternative, so the same plan works in a chat session or as a batch service.
"""
from __future__ import annotations

STAGES = [
    dict(n=0, stage="Intake and guardrails",
         does="Load the case. Check every planned action against the no-contact policy; replay the finished log through it.",
         tools="guardrails.check_action, guardrails.audit_log",
         why="The constraint is absolute. Today the check audits a self-reported log; in the production build it sits inside the one HTTP client."),
    dict(n=1, stage="Classify",
         does="Detect input type, score completeness, order the queue.",
         tools="classify.pre_research", why="Decides which playbook runs and how much effort a case deserves."),
    dict(n=2, stage="Resolve the entity",
         does="Pin the input to one legal entity; list every lookalike found on the way.",
         tools="WebSearch, registry lookups, score.entity_probabilities",
         why="Most wrong answers are right people at the wrong company."),
    dict(n=3, stage="Discover sources",
         does="Walk the playbook for the input type, logging hits, misses and blocks.",
         tools="WebFetch, WebSearch, registry and filing endpoints",
         why="Dead ends are recorded so nobody repeats them."),
    dict(n=4, stage="Extract candidates",
         does="Record one person per record with role type, source URL, tier, the step that produced it, "
              "and whether it was read on the page or in a search snippet.",
         tools="LLM extraction into the evidence schema", why="A name without a traceable source is not evidence."),
    dict(n=5, stage="Exclude service providers",
         does="Drop registered agents, incorporators, organisers, filers and outside counsel, by role type first and name pattern second.",
         tools="score.EXCLUDED_ROLE_TYPES, score.is_service_provider", why="The brief says they do not count."),
    dict(n=6, stage="Corroborate",
         does="Look for a second, independent origin; check the person's public profile is consistent "
              "with the company (location, field, timeline).",
         tools="WebSearch, WebFetch", why="One source is a lead; two independent sources are a finding."),
    dict(n=7, stage="Score and decide",
         does="confidence = P(entity) x P(role); then an evidence gate: IDENTIFIED needs a complete name and a "
              "government filing or two independent classes of evidence.",
         tools="score.decide", why="A score alone must never be enough to name a person."),
    dict(n=8, stage="Estimate findability",
         does="For unresolved cases, estimate the chance an identification is possible from the open routes.",
         tools="score.findability", why="The brief asks for this number when nobody is identified."),
    dict(n=9, stage="Report",
         does="Emit results.json and fill every number and table in the write-up. A rejected case stops the build.",
         tools="pipeline.run, report.build", why="One command regenerates every number in the report."),
    dict(n=10, stage="Independent review",
         does="Separate reviewer agents audit evidence, scoring and engineering.",
         tools="reviewer agents", why="The author should not be the only grader."),
]

# route = (what, tool used here, production alternative, typical yield)
# Production alternatives reflect the engineering reviewer's checks on 3 December 2026
# (reviews/review_engineering.md); vendor terms change often, so re-check before buying.
PLAYBOOKS = {
    "registry_record": [
        ("Confirm the record and find the operating state's foreign registration",
         "WebFetch on OpenCorporates", "registry-lookup provider (pilot Cobalt Intelligence); OpenCorporates only under a bulk licence", "high"),
        ("Search the exact legal name to find the company's own site",
         "WebSearch", "Brave Search API for exact-name queries; Exa for discovery", "high"),
        ("Read the operating state's officer filing (e.g. California registration and Statement of Information)",
         "blocked: fetch error, then a bot check in the browser; needs a person", "browser worker limited to allowlisted government search endpoints; registry provider elsewhere", "very high"),
        ("SEC Form D (names executive officers and directors after a raise)",
         "WebFetch on EDGAR full-text search", "EDGAR structured Form D data ('related persons'), loaded in bulk", "medium"),
        ("Company site: structured data (JSON-LD, meta tags), then team, about, careers, legal and payment pages",
         "WebFetch", "plain HTTP GET plus parser; render JavaScript only when the body is empty", "medium"),
        ("Job boards, university career fairs, accelerator and partner directories",
         "WebSearch", "Exa; People Data Labs", "medium"),
        ("USPTO trademark and patent applicant search (exclude outside counsel)",
         "not run (JavaScript application)", "USPTO Open Data Portal", "low to medium"),
    ],
    "website_domain": [
        ("Site structured data first (JSON-LD founder/employee, author tags), then team, about, legal, privacy, careers, bylines, footer entity",
         "WebFetch", "plain HTTP GET plus parser", "high"),
        ("Housekeeping files and build traces: robots.txt, sitemap.xml, security.txt, image metadata, hosting headers, public source repository",
         "partly run (rendered text only)", "raw HTML and header fetch", "low"),
        ("Exact-name and exact-domain search across web, professional profiles, X, GitHub",
         "WebSearch", "Brave Search API; Exa; People Data Labs for employer-name search", "high"),
        ("Domain records: RDAP, DNS MX and TXT, certificate transparency",
         "blocked here", "RDAP client and DNS-over-HTTPS (free); crt.sh opportunistically", "low (usually redacted)"),
        ("Archive history: earlier versions that named people",
         "blocked here", "Wayback CDX API", "low to medium"),
        ("Legal entity from terms/privacy page, then run the registry playbook",
         "WebFetch", "same", "medium"),
        ("Lookalike check: same thesis, different name. Record as a hypothesis; never merge without a link",
         "WebSearch", "fuzzy name matching first; embedding similarity later", "n/a (precision control)"),
    ],
    "linkedin_company_url": [
        ("Read the public company page: name, website, HQ, industry. Never fetch linkedin.com with a tool",
         "blocked to tools; needs a person, logged out", "People Data Labs (primary), Coresignal (fallback), behind one interface", "very high"),
        ("Follow the website on the page, then run the website playbook",
         "WebFetch", "plain HTTP GET plus parser", "high"),
        ("Search the exact page name for owner and founder mentions",
         "WebSearch", "Brave Search API; Exa", "medium"),
        ("Enumerate lookalike companies and keep them as competing entities",
         "WebSearch", "fuzzy name matching (rapidfuzz) with legal-suffix normalisation", "n/a (precision control)"),
        ("State registry for the resolved legal name",
         "registry playbook", "registry playbook", "high once resolved"),
    ],
}


def playbook_for(input_type: str) -> list[tuple]:
    return PLAYBOOKS.get(input_type, PLAYBOOKS["website_domain"])
