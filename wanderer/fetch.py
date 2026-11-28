"""The only door to the network: allowlisted hosts, GET only, no redirects, rate-limited.

Nothing the wanderer reads can choose where it goes next. URLs are built here from
fixed templates and validated handles; links inside fetched text are never followed.
"""

from __future__ import annotations

import http.client
import time
import urllib.error
import urllib.request
from typing import Callable
from urllib.parse import urlsplit

# postmark.town serves the doorstep, the town's pre-computed per-resident bundle (MAIL.md).
ALLOWED_HOSTS = frozenset({"api.github.com", "raw.githubusercontent.com", "postmark.town"})
USER_AGENT = "wanderer/0.1"
MAX_BYTES = 256 * 1024          # one address file
# One directory listing from the API. The town's recursive WHITE_PAGES tree was 14.4 MB on
# 2026-11-28 and grows with every resident; 64 MB leaves room without being unbounded.
MAX_LISTING_BYTES = 64 * 1024 * 1024

# transport(url, headers, max_bytes) -> (status, body). Injected in tests.
Transport = Callable[[str, dict, int], "tuple[int, bytes]"]


class NotAllowed(Exception):
    """A request to anything outside the allowlist. Raised before any I/O."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # surface the 3xx as an error; never follow


def urllib_transport(url: str, headers: dict, max_bytes: int) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(_NoRedirect)
    for attempt in (1, 2):
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with opener.open(req, timeout=20) as resp:
                return resp.status, resp.read(max_bytes + 1)
        except urllib.error.HTTPError as e:
            return e.code, b""
        except http.client.IncompleteRead:
            if attempt == 2:  # a large listing cut off mid-stream twice: report, don't raise
                return 0, b""
        except http.client.HTTPException:
            return 0, b""
    return 0, b""


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise NotAllowed(f"scheme {parts.scheme!r} is not https")
    if parts.hostname not in ALLOWED_HOSTS or parts.port not in (None, 443):
        raise NotAllowed(f"host {parts.hostname!r} is not on the allowlist")
    if parts.username or parts.password:
        raise NotAllowed("credentials in URL")


class Fetcher:
    def __init__(self, transport: Transport | None = None, delay: float = 0.3,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self.transport = transport or urllib_transport
        self.delay = delay
        self.sleep = sleep
        self.clock = clock
        self._last = None
        self.log: list[tuple[str, int]] = []  # (url, status) for every request made

    def get(self, url: str, max_bytes: int = MAX_BYTES) -> tuple[int, bytes]:
        """GET an allowlisted URL. Bodies longer than max_bytes come back with max_bytes+1
        bytes, so callers can tell a truncated read from a complete one."""
        check_url(url)
        if self._last is not None:
            wait = self.delay - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if urlsplit(url).hostname == "api.github.com":
            headers["Accept"] = "application/vnd.github+json"
        try:
            status, body = self.transport(url, headers, max_bytes)
        except (urllib.error.URLError, TimeoutError, OSError):
            status, body = 0, b""
        self._last = self.clock()
        self.log.append((url, status))
        if 300 <= status < 400:
            return status, b""  # redirects are refused, not followed
        return status, body[: max_bytes + 1]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for url, _ in self.log:
            host = urlsplit(url).hostname or "?"
            out[host] = out.get(host, 0) + 1
        return out
