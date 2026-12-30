"""Outbound HTTP: retries with jittered backoff for providers, and an SSRF-safe fetcher for
arbitrary websites."""
import ipaddress
import logging
import random
import socket
import time
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any, TypeVar
from urllib.parse import urljoin, urlsplit

import httpx

from growthos.core.errors import ProviderError, UnsafeUrl

T = TypeVar("T")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its request log would put whole provider URLs in ours

USER_AGENT = "GrowthOSBot/1.0"
MAX_BYTES = 1_500_000


def with_backoff(fn: Callable[[], T], *, attempts: int = 3, base: float = 0.5, cap: float = 8.0,
                 sleep: Callable[[float], None] = time.sleep) -> T:
    """Retry only errors marked retryable; full jitter so clients do not retry in lockstep."""
    for i in range(attempts):
        try:
            return fn()
        except ProviderError as e:
            if not e.retryable or i == attempts - 1:
                raise
            hinted = e.details.get("retry_after")
            sleep(min(cap, float(hinted)) if hinted else random.uniform(0, min(cap, base * 2**i)))
    raise AssertionError("unreachable")


def request_json(provider: str, method: str, url: str, *, attempts: int = 3, timeout: float = 20.0,
                 idempotent: bool = True, **kw: Any) -> Any:
    """Call a provider's JSON API. Non-idempotent calls are only retried when the request provably did
    not reach the provider (connect errors) or was refused with 429."""

    def call() -> Any:
        try:
            r = httpx.request(method, url, timeout=timeout, **kw)
        except httpx.ConnectError as e:
            raise ProviderError(f"Could not reach {provider}", retryable=True, provider=provider) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{provider} did not respond: {type(e).__name__}", retryable=idempotent,
                                provider=provider, outcome_unknown=not idempotent) from e
        if r.status_code >= 400:
            retry_after = r.headers.get("retry-after", "")
            raise ProviderError(
                f"{provider} returned {r.status_code}: {_error_text(r)}",
                retryable=r.status_code == 429 or (r.status_code >= 500 and idempotent),
                provider=provider, http_status=r.status_code, provider_code=_error_code(r),
                **({"retry_after": retry_after} if retry_after.isdigit() else {}),
            )
        return r.json() if r.content else {}

    return with_backoff(call, attempts=attempts)


def _error_text(r: httpx.Response) -> str:
    try:
        body = r.json()
        err = body.get("error", body) if isinstance(body, dict) else body
        return str((err.get("error_user_msg") or err.get("message", err)) if isinstance(err, dict) else err)[:300]
    except ValueError:
        return r.text[:200]


def _error_code(r: httpx.Response) -> Any:
    try:
        return r.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


def resolve_public(host: str, port: int) -> str:
    """Resolve a host and return one address, refusing if *any* answer is non-public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise UnsafeUrl(f"Could not resolve {host}") from e
    addrs = [str(i[4][0]) for i in infos]
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped:
            ip = mapped
        if not ip.is_global or ip.is_multicast:
            raise UnsafeUrl("That address is not a public website")
    return addrs[0]


def check_url(url: str) -> tuple[str, str, int]:
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise UnsafeUrl("Enter a full http(s) website address")
    port = p.port or (443 if p.scheme == "https" else 80)
    if port not in (80, 443):
        raise UnsafeUrl("Only standard web ports are allowed")
    return p.hostname, resolve_public(p.hostname, port), port


def _pinned_get(url: str) -> httpx.Response:
    """Connect to the address that was checked, so DNS cannot change between check and use."""
    host, addr, port = check_url(url)
    p = urlsplit(url)
    netloc = f"[{addr}]" if ":" in addr else addr
    target = f"{p.scheme}://{netloc}:{port}{p.path or '/'}" + (f"?{p.query}" if p.query else "")
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as c:
        req = c.build_request("GET", target, headers={"Host": host, "User-Agent": USER_AGENT,
                                                       "Accept": "text/html,text/plain"},
                              extensions={"sni_hostname": host})
        r = c.send(req, stream=True)
        try:
            chunks, size = [], 0
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    break
                chunks.append(chunk)
        finally:
            r.close()
        return httpx.Response(r.status_code, headers={k: v for k, v in r.headers.items()
                                                      if k.lower() in ("content-type", "location")},
                              content=b"".join(chunks))


def fetch_public(url: str, max_redirects: int = 4) -> tuple[str, str]:
    """GET a public page, re-checking every redirect hop. Returns (final_url, html)."""
    for _ in range(max_redirects + 1):
        try:
            r = _pinned_get(url)
        except httpx.HTTPError as e:
            raise ProviderError(f"The website did not respond ({type(e).__name__})", provider="website") from e
        if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
            url = urljoin(url, r.headers["location"])
            continue
        if r.status_code >= 400:
            raise ProviderError(f"The website returned {r.status_code}", provider="website")
        if "text" not in r.headers.get("content-type", "text/html"):
            raise ProviderError("That address is not a web page", provider="website")
        return url, r.text
    raise ProviderError("Too many redirects", provider="website")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe"}

    def __init__(self) -> None:
        super().__init__()
        self.depth, self.title, self.in_title = 0, "", False
        self.parts: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.depth += 1
        self.in_title = tag == "title"
        if tag == "a":
            self.links += [v for k, v in attrs if k == "href" and v]
        if tag == "meta":
            a = dict(attrs)
            if a.get("name") == "description" and a.get("content"):
                self.parts.append(str(a["content"]))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self.depth:
            self.depth -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        t = " ".join(data.split())
        if not t or self.depth:
            return
        if self.in_title:
            self.title += t
        else:
            self.parts.append(t)


def html_to_text(html: str, limit: int = 12_000) -> tuple[str, str, list[str]]:
    p = _Text()
    p.feed(html)
    return p.title[:300], "\n".join(p.parts)[:limit], p.links[:200]
