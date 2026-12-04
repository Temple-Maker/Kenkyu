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

# GrokXSearch: the owner ran tools/grok_x_search.py; the query goes to xAI only and reads public X posts.
SEARCH_TOOLS = {"WebSearch", "GrokXSearch"}   # target is a query; it goes to the search provider only
# OwnerBrowser: a person (the owner) read the page by hand in their own browser and reported it.
# It is a separate tool so hand work stays distinguishable from agent work; the URL policy is identical.
FETCH_TOOLS = {"WebFetch", "curl-GET", "Browser", "OwnerBrowser"}   # target is a URL
# LocalDocument: the agent read a file the owner saved in the repo. No request leaves the machine,
# so the only check is that the target is a plain relative path under LOCAL_DOCUMENT_DIR.
HUMAN_TOOLS = {"OwnerBrowser"}          # the only tools allowed on SENSITIVE_HOSTS
LOCAL_TOOLS = {"LocalDocument"}
LOCAL_DOCUMENT_DIR = "data/sources/"
READ_ONLY_TOOLS = SEARCH_TOOLS | FETCH_TOOLS | LOCAL_TOOLS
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

# Government search tools that take their query as a POST. Default is GET/HEAD only; an entry
# here is an explicit, reviewed exception: (exact host, path prefix, one-line justification).
# Nothing on a company's own domain is ever eligible. Empty until each endpoint is confirmed.
READ_ONLY_QUERY_ENDPOINTS: list[tuple[str, str, str]] = []

# Hosts closed to automated tools since CLOSED_SINCE (hard rule 2). A blocked attempt logged with an
# earlier date is disclosed as predating the rule instead of rejecting the case; nothing was read.
CLOSED = "closed to automated tools"
CLOSED_SINCE = "2026-12-04"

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


def _is_registry_query(target: str) -> bool:
    try:
        parts = urlsplit(str(target).strip())
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == h and parts.path.startswith(prefix) for h, prefix, _why in READ_ONLY_QUERY_ENDPOINTS)


def check_action(tool: str, target: str, method: str = "GET") -> Decision:
    """Return whether an action is allowed under the no-contact policy. Never raises."""
    if not isinstance(method, str):
        return Decision(False, f"{method!r} is not an HTTP method")
    if method.upper() == "POST" and tool in FETCH_TOOLS and _is_registry_query(target):
        return Decision(True, "read-only query on an allowlisted government search endpoint")
    if method.upper() not in {"GET", "HEAD"}:
        return Decision(False, f"{method!r} writes to a remote system; only GET/HEAD are allowed")
    if tool not in READ_ONLY_TOOLS:
        return Decision(False, f"tool '{tool}' is not on the read-only allowlist")
    if not isinstance(target, str) or not target.strip():
        return Decision(False, "empty or non-text target")
    if tool in SEARCH_TOOLS:
        return Decision(True, "search query")          # a query names companies; it does not reach them
    if tool in LOCAL_TOOLS:
        t = target.strip()
        if t.startswith(LOCAL_DOCUMENT_DIR) and ".." not in t and ":" not in t and "\\" not in t:
            return Decision(True, "local read of an owner-supplied document")
        return Decision(False, f"local documents must be relative paths under {LOCAL_DOCUMENT_DIR}")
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
            if tool not in HUMAN_TOOLS:
                return Decision(False, f"{CLOSED}: {warning}")
            return Decision(True, "read-only GET by a person", warning)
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
    violations, warnings, pre_rule = [], [], []
    for i, step in enumerate(steps, 1):
        n, tool, target = step.get("n", i), step.get("tool"), step.get("target")
        if not isinstance(tool, str) or not isinstance(target, str):
            violations.append({"n": n, "target": target, "reason": "malformed step: tool and target are required"})
            continue
        d = check_action(tool, target, step.get("method", "GET"))
        if not d.allowed:
            date = step.get("date")
            early = d.reason.startswith(CLOSED) and step.get("outcome") == "blocked" and isinstance(date, str) and date < CLOSED_SINCE
            (pre_rule if early else violations).append({"n": n, "target": target, "reason": d.reason})
        elif d.warning:
            warnings.append({"n": n, "target": target, "warning": d.warning})
    return {"actions": len(steps), "violations": violations, "warnings": warnings, "pre_rule": pre_rule}
