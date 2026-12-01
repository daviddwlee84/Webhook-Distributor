"""Framework-agnostic request handling shared by Flask, Azure Functions and AWS Lambda.

URL layout::

    GET  /healthz                    -> {"status": "ok"}
    POST /hook/<token>               -> auth, payload rules, else `default` route
    POST /hook/<token>/<route>       -> auth, explicit route
    POST /  and  POST /<route>       -> only when no auth tokens are configured (legacy)

Responses never contain destination URLs (they embed Discord secrets).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Mapping

from loguru import logger

from .abuse import AbuseGuard
from .auth import check_token
from .config import Config
from .dispatcher import Outgoing, dispatch
from .router import choose_route, parse_payload


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    headers: Mapping[str, str]
    body: bytes = b""
    query: str = ""
    remote_addr: str = ""


@dataclass(frozen=True)
class Response:
    status: int
    body: dict = field(default_factory=dict)

    @property
    def json(self) -> str:
        return json.dumps(self.body)

    headers = {"Content-Type": "application/json"}


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lname = name.lower()
    for k, v in headers.items():
        if k.lower() == lname:
            return v
    return None


def client_ip(req: Request, trust_forwarded_for: bool) -> str:
    if trust_forwarded_for:
        ip = ip_from_xff(_header(req.headers, "x-forwarded-for"))
        if ip:
            return ip
    return req.remote_addr or "unknown"


def ip_from_xff(xff: str | None) -> str | None:
    """Right-most X-Forwarded-For entry: the address seen by our (single) trusted proxy.

    The left-most entry is client-controlled and trivially spoofed, so it is never used.
    """
    if not xff:
        return None
    ip = xff.split(",")[-1].strip()
    # Azure appends the client port: "1.2.3.4:5678" (leave bare IPv6 alone)
    if ip.count(":") == 1:
        ip = ip.split(":")[0]
    elif ip.startswith("[") and "]:" in ip:
        ip = ip[1 : ip.index("]")]
    return ip or None


def _err(status: int, msg: str) -> Response:
    return Response(status, {"error": msg})


class Distributor:
    def __init__(self, cfg: Config, *, session=None):
        self.cfg = cfg
        self.guard = AbuseGuard(cfg.abuse)
        self.session = session

    def handle(self, req: Request) -> Response:
        cfg = self.cfg
        segs = [s for s in req.path.split("/") if s]

        if req.method == "GET" and segs == ["healthz"]:
            return Response(200, {"status": "ok"})

        ip = client_ip(req, cfg.abuse.trust_forwarded_for)
        verdict = self.guard.pre_auth(ip)
        if not verdict.allowed:
            return _err(verdict.status, "too many requests" if verdict.status == 429 else "forbidden")

        # --- authentication / path parsing ---------------------------------
        token_name: str | None = None
        if segs[:1] == ["hook"]:
            if not cfg.auth_enabled or len(segs) not in (2, 3):
                return _err(404, "not found")
            token_name = check_token(segs[1], cfg.tokens)
            if token_name is None:
                self.guard.auth_failed(ip)
                logger.warning("Rejected request from {}: invalid token", ip)
                return _err(401, "unauthorized")
            path_route = segs[2] if len(segs) == 3 else None
        else:
            if cfg.auth_enabled:
                self.guard.auth_failed(ip)
                logger.warning("Rejected request from {}: missing token", ip)
                return _err(401, "unauthorized")
            if len(segs) > 1:
                return _err(404, "not found")
            path_route = segs[0] if segs else None

        if req.method != "POST":
            return _err(405, "method not allowed")

        verdict = self.guard.post_auth(ip, token_name, req.body)
        if not verdict.allowed:
            return _err(verdict.status, "too many requests")

        # --- routing ---------------------------------------------------------
        content_type = _header(req.headers, "content-type")
        payload = parse_payload(req.body, content_type) if (cfg.rules and not path_route) else None
        route = choose_route(cfg, path_route, payload)
        if route is None:
            return _err(404, "unknown route")

        logger.info("POST from {} token={} route={}", ip, token_name or "-", route)
        results = dispatch(
            cfg.route_destinations(route),
            Outgoing(method="POST", headers=dict(req.headers), body=req.body, query=req.query),
            session=self.session,
        )
        ok = [s for s in results.values() if 200 <= s < 300]
        status = 200 if len(ok) == len(results) else (207 if ok else 502)
        return Response(status, {"route": route, "results": results})
