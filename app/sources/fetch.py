"""Polite HTTP: obeys robots.txt, waits between requests to the same site, never retries hard.

Every job source goes through `get()`. A page that robots.txt disallows is
skipped, not fetched. Uses Python's built-in HTTP client: some servers (Odoo's
among them) stall requests from third-party HTTP libraries.
"""
import http.client
import ipaddress
import json as _json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..config import HOSTED, HTTP_TIMEOUT, log

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) Elakku/0.3 (personal job search assistant)"
ROBOTS_AGENT = "Elakku"
MIN_DELAY = 1.5  # seconds between two requests to the same host
MAX_BYTES = 5_000_000

DENY = "deny"  # robots.txt could not be read (timeout / server error): stay off the site for a while
DENY_RETRY = 30 * 60  # seconds before trying an unreadable robots.txt again
_robots: dict = {}
_denied_at: dict[str, float] = {}
_last: dict[str, float] = {}
_lock = threading.Lock()
# What the current source's pages did, so a source whose every page failed is reported as failed, not as "0 listings"
# (30 Dec: Shine answered 403 to every search page and the run said "shine: 0 listings", like a quiet day).
_pages = {"ok": 0, "failed": 0, "last": ""}


def pages_reset() -> None:
    """Start counting pages afresh (before each source)."""
    with _lock:
        _pages.update(ok=0, failed=0, last="")


def pages() -> dict:
    """{"ok", "failed", "last"}: pages that came back, pages that failed, and why the last one failed."""
    with _lock:
        return dict(_pages)


def _count(why: str = "") -> None:
    """One page: worked when `why` is empty, else failed for that reason."""
    with _lock:
        if why:
            _pages["failed"] += 1
            _pages["last"] = why
        else:
            _pages["ok"] += 1


class Robots:
    """robots.txt rules per RFC 9309: '*' and '$' wildcards, the longest matching rule wins, Allow wins a tie.
    (Python's urllib.robotparser ignores wildcards, so "Disallow: /api/*" would never match.)"""

    def __init__(self, text: str, agent: str = ROBOTS_AGENT):
        groups, agents, rules, last_was_agent = [], [], [], False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if not last_was_agent and agents:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                last_was_agent = False
                if agents:
                    rules.append((key == "allow", value))
            else:
                last_was_agent = False
        if agents:
            groups.append((agents, rules))
        mine = [r for a, r in groups if any(x != "*" and x in agent.lower() for x in a)]
        chosen = mine or [r for a, r in groups if "*" in a]
        self.rules = [(allow, path, self._regex(path)) for group in chosen for allow, path in group if path]

    @staticmethod
    def _regex(path: str):
        end = path.endswith("$")
        body = re.escape(path[:-1] if end else path).replace(r"\*", ".*")
        return re.compile(body + ("$" if end else ""))

    def can_fetch(self, url: str) -> bool:
        parts = urlsplit(url)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best = None  # (length, allow)
        for allow, path, rx in self.rules:
            if rx.match(target):
                key = (len(path), allow)
                if best is None or key > best:
                    best = key
        return True if best is None else best[1]


class Blocked(Exception):
    """robots.txt disallows the URL."""


@dataclass
class Response:
    url: str
    status_code: int
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return _json.loads(self.content)


def request(url: str, *, accept: str = "text/html,application/xhtml+xml,*/*", timeout: float | None = None,
            max_bytes: int = MAX_BYTES, body: dict | None = None) -> Response:
    """One GET (or a JSON POST, with `body`) without robots or rate checks. HTTP errors come back as a Response;
    network errors raise OSError."""
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    data = None
    if body is not None:
        data, headers["Content-Type"] = _json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    open_url = urllib.request.urlopen
    if HOSTED:  # a link someone typed must not reach the server itself or the network it sits in
        _public(url)
        open_url = urllib.request.build_opener(_PublicRedirects).open
    try:
        with open_url(req, timeout=timeout or HTTP_TIMEOUT) as r:
            return Response(r.geturl(), r.status, r.read(max_bytes))
    except urllib.error.HTTPError as e:
        return Response(url, e.code, e.read(max_bytes) if e.fp else b"")


def _public(url: str) -> None:
    """Raises ValueError unless every address the link's name resolves to is on the public internet."""
    host = urlsplit(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError):
        raise ValueError(f"Couldn't find {host or 'that address'}")
    if not addresses or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise ValueError("Only public web addresses can be read")


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    """A public page that redirects somewhere private is refused too."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _robots_for(origin: str):
    """Parsed robots.txt; None when the site has none (all allowed); DENY when it couldn't be read."""
    if _robots.get(origin) is DENY and time.monotonic() - _denied_at.get(origin, 0) > DENY_RETRY:
        del _robots[origin]  # a timeout or server error is temporary: ask again later
    if origin not in _robots:
        try:
            r = request(origin + "/robots.txt", accept="text/plain,*/*", timeout=max(HTTP_TIMEOUT, 30))
            if 400 <= r.status_code < 500:
                rp = None  # no robots.txt: everything allowed
            elif r.status_code >= 500:
                rp = DENY
            else:
                rp = Robots(r.text)
        except (OSError, ValueError, http.client.HTTPException):
            rp = DENY
        if rp is DENY:
            _denied_at[origin] = time.monotonic()
        _robots[origin] = rp
    return _robots[origin]


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    rp = _robots_for(f"{parts.scheme}://{parts.netloc}")
    if rp is DENY:
        return False
    return True if rp is None else rp.can_fetch(url)


def _wait(host: str) -> None:
    with _lock:
        now = time.monotonic()
        wait = _last.get(host, 0) + MIN_DELAY - now
        _last[host] = max(now, _last.get(host, 0) + MIN_DELAY)
    if wait > 0:
        time.sleep(wait)


def get(url: str, *, accept_json: bool = False, timeout: float | None = None, count: bool = True) -> Response | None:
    """GET a page if robots.txt allows it (raises Blocked if not). Returns None on any failure (logged). count=False
    for pages outside a search (a pasted link, an address lookup): they stay out of the running source's tally."""
    if not allowed(url):
        log.info("robots.txt disallows %s; skipped", url)
        raise Blocked(url)
    _wait(urlsplit(url).netloc)
    try:
        # Company job boards with full descriptions can be large JSON documents.
        r = request(url, accept="application/json" if accept_json else "text/html,application/xhtml+xml,*/*",
                    timeout=timeout, max_bytes=MAX_BYTES * 6 if accept_json else MAX_BYTES)
    except (OSError, ValueError, http.client.HTTPException) as e:  # InvalidURL etc. are HTTPException, not OSError
        log.warning("Fetch failed %s: %s", url, type(e).__name__)
        if count:
            _count(f"{type(e).__name__} for {url}")
        return None
    if r.status_code >= 400:
        log.info("HTTP %s for %s", r.status_code, url)
        if count:
            _count(f"HTTP {r.status_code} for {url}")
        return None
    if count:
        _count()
    return r


def post_json(url: str, body: dict, *, shown: str = "", timeout: float | None = None) -> Response | None:
    """POST to a documented job API, with the same robots.txt and pacing rules as get(). `shown`: the address to log
    instead of `url`, when the url carries a key. Returns None on any failure (logged)."""
    shown = shown or url
    if not allowed(url):
        log.info("robots.txt disallows %s; skipped", shown)
        raise Blocked(shown)
    _wait(urlsplit(url).netloc)
    try:
        r = request(url, accept="application/json", timeout=timeout, max_bytes=MAX_BYTES, body=body)
    except (OSError, ValueError, http.client.HTTPException) as e:
        log.warning("Fetch failed %s: %s", shown, type(e).__name__)
        _count(f"{type(e).__name__} for {shown}")
        return None
    if r.status_code >= 400:
        log.info("HTTP %s for %s", r.status_code, shown)
        _count(f"HTTP {r.status_code} for {shown}")  # the shown address: the real one may carry a key
        return None
    _count()
    return r
