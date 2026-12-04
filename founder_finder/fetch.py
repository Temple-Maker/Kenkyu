"""The one HTTP client. The no-contact policy is enforced here, not audited afterwards.

    from founder_finder.fetch import Fetcher
    step = Fetcher().get("https://example.com/about")      # step["text"] is the cached body's path

Every request, and every redirect hop, passes guardrails.check_action BEFORE it is sent.
The client writes the step log itself (so the log is no longer self-reported), stores each
body once under its SHA-256, revalidates with ETags, honours robots.txt and spaces out
requests per host. get_many() reads different hosts in parallel and still sends one request
at a time to any single host. replay=True serves from the cache only and never touches the network.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
import urllib.robotparser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import guardrails, pipeline

MAX_REDIRECTS = 5
USER_AGENT = "founder-finder-research/0.4 (read-only; no forms, no accounts)"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):      # surface the 3xx so each hop can be policy-checked
        return None


class Fetcher:
    def __init__(self, cache_dir: Path = pipeline.ROOT / "data" / "cache", tool: str = "WebFetch",
                 min_interval: float = 1.0, replay: bool = False, timeout: float = 20.0):
        self.cache_dir, self.tool, self.min_interval, self.replay, self.timeout = Path(cache_dir), tool, min_interval, replay, timeout
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path, self.index_path = self.cache_dir / "fetch_log.jsonl", self.cache_dir / "index.json"
        self.index: dict = json.loads(self.index_path.read_text(encoding="utf-8")) if self.index_path.exists() else {}
        self._n = len(self.log_path.read_text(encoding="utf-8").splitlines()) if self.log_path.exists() else 0
        self._lock = threading.Lock()                                  # guards the log, the index and the counters
        self._host_locks: dict[str, threading.RLock] = defaultdict(threading.RLock)
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    # ------------------------------------------------------------------ policy
    def _allowed(self, hops: list[str]) -> guardrails.Decision:
        return guardrails.check_redirect_chain(self.tool, hops)

    def _robots_ok(self, url: str) -> bool:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        with self._host(parts.netloc):                 # one robots.txt read per host, even under get_many
            if root not in self._robots:
                status, body, _ = self._send(root + "/robots.txt", {})
                if status == 200:
                    rp = urllib.robotparser.RobotFileParser()
                    rp.parse(body.decode("utf-8", "replace").splitlines())
                    self._robots[root] = rp
                else:                                  # no robots file: allowed. Unreadable: stay out.
                    self._robots[root] = None if status in (404, 410) else False
            rp = self._robots[root]
        return rp is None or (rp is not False and rp.can_fetch(USER_AGENT, url))

    # ----------------------------------------------------------------- network
    def _host(self, netloc: str) -> threading.RLock:
        with self._lock:
            return self._host_locks[netloc]

    def _send(self, url: str, headers: dict) -> tuple[int, bytes, dict]:
        host = urlsplit(url).netloc
        with self._host(host):                         # politeness: never two requests in flight to one host
            wait = self._last_request.get(host, 0.0) + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers}, method="GET")
            try:
                with self._opener.open(req, timeout=self.timeout) as r:
                    return r.status, r.read(), dict(r.headers)
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, b"", dict(e.headers or {})
            except (urllib.error.URLError, OSError, ValueError):
                return 0, b"", {}
            finally:
                self._last_request[host] = time.monotonic()

    def _log(self, url: str, t0: float, **fields) -> dict:
        with self._lock:
            self._n += 1
            step = {"n": self._n, "tool": self.tool, "method": "GET", "target": url,
                    "ms": round((time.monotonic() - t0) * 1000), "finding": "", **fields}
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(step) + "\n")
        return step

    def _cached(self, url: str, t0: float, status: int) -> dict:
        entry = self.index[url]
        rel = (self.cache_dir / entry["sha256"]).relative_to(pipeline.ROOT).as_posix() if self.cache_dir.is_relative_to(pipeline.ROOT) \
            else str(self.cache_dir / entry["sha256"])
        return self._log(url, t0, outcome="hit", status=status, cache=True, bytes=entry["bytes"], sha256=entry["sha256"],
                         final_url=entry["final_url"], text=rel)

    # --------------------------------------------------------------------- API
    def get(self, url: str) -> dict:
        """Fetch one URL under the policy. Returns the logged step; never raises on a refusal."""
        t0, hops = time.monotonic(), [url]
        if self.replay:
            return self._cached(url, t0, 0) if url in self.index else self._log(url, t0, outcome="blocked", reason="replay: not in cache")
        for _ in range(MAX_REDIRECTS + 1):
            d = self._allowed(hops)
            if not d.allowed:
                return self._log(url, t0, outcome="blocked", reason=d.reason)      # refused before any byte is sent to that hop
            if not self._robots_ok(hops[-1]):
                return self._log(url, t0, outcome="blocked", reason="robots.txt disallows it or could not be read")
            known = self.index.get(url, {})
            cond = {"If-None-Match": known["etag"]} if known.get("etag") and len(hops) == 1 else {}
            status, body, headers = self._send(hops[-1], cond)
            if status == 304:
                return self._cached(url, t0, 304)
            if status in (301, 302, 303, 307, 308) and headers.get("Location"):
                hops.append(urljoin(hops[-1], headers["Location"]))
                continue
            if status != 200:
                return self._log(url, t0, outcome="blocked", status=status, reason="no readable response")
            sha = hashlib.sha256(body).hexdigest()
            (self.cache_dir / sha).write_bytes(body)
            with self._lock:
                self.index[url] = {"sha256": sha, "bytes": len(body), "etag": headers.get("ETag"), "final_url": hops[-1]}
                self.index_path.write_text(json.dumps(self.index, indent=1, sort_keys=True), encoding="utf-8")
            step = self._cached(url, t0, 200)
            step["cache"] = False
            return step
        return self._log(url, t0, outcome="blocked", reason="too many redirects")

    def get_many(self, urls: list[str], workers: int = 8) -> list[dict]:
        """Fetch several URLs at once; results come back in the order asked. Same policy, same per-host spacing."""
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(urls) or 1))) as pool:
            return list(pool.map(self.get, urls))
