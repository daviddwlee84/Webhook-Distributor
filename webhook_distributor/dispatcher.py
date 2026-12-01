"""Concurrent fan-out to destinations."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from loguru import logger

from .config import Destination
from .sanitize import harden_discord_body

# Only these request headers are passed downstream. Forwarding everything
# (cookies, auth, X-Forwarded-*, ...) leaks caller details and can break
# upstream signature checks.
FORWARD_HEADERS = ("content-type", "user-agent", "accept")

MAX_RETRY_AFTER = 5.0  # seconds; honour short Discord 429s once


@dataclass(frozen=True)
class Outgoing:
    method: str
    headers: dict[str, str]
    body: bytes
    query: str = ""


def _merge_query(url: str, query: str) -> str:
    if not query:
        return url
    parts = urlsplit(url)
    q = parse_qsl(parts.query, keep_blank_values=True) + parse_qsl(query, keep_blank_values=True)
    return urlunsplit(parts._replace(query=urlencode(q)))


def _send_one(dest: Destination, out: Outgoing, session: requests.Session | None) -> int:
    headers = {k: v for k, v in out.headers.items() if k.lower() in FORWARD_HEADERS}
    headers.update(dest.headers)
    body = out.body
    if dest.sanitize_mentions:
        ct = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
        body = harden_discord_body(body, ct)
    url = _merge_query(dest.url, out.query)
    send = (session or requests).request
    for attempt in range(2):
        try:
            res = send(out.method, url, headers=headers, data=body, timeout=dest.timeout)
        except requests.RequestException as e:
            logger.error("{} -> failed: {}", dest.name, e.__class__.__name__)
            return 502
        if res.status_code == 429 and attempt == 0:
            try:
                wait = float(res.headers.get("Retry-After", "0"))
            except ValueError:
                wait = 0.0
            if 0 < wait <= MAX_RETRY_AFTER:
                logger.warning("{} -> 429, retrying in {:.2f}s", dest.name, wait)
                time.sleep(wait)
                continue
        logger.info("{} -> {} {}", dest.name, res.status_code, res.reason)
        return res.status_code
    return 429  # pragma: no cover


def dispatch(
    dests: list[Destination],
    out: Outgoing,
    *,
    session: requests.Session | None = None,
    max_workers: int = 16,
) -> dict[str, int]:
    """Send ``out`` to every destination concurrently; return ``{name: status}``."""
    if not dests:
        return {}
    if len(dests) == 1:
        return {dests[0].name: _send_one(dests[0], out, session)}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(dests))) as pool:
        futures = {d.name: pool.submit(_send_one, d, out, session) for d in dests}
        return {name: f.result() for name, f in futures.items()}
