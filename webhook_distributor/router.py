"""Pick a route for a request: explicit path route > payload rules > ``default``."""

from __future__ import annotations

import json
import re
from typing import Any

from .config import DEFAULT_ROUTE, Config, Rule

_MISSING = object()


def _lookup(payload: Any, dotted: str) -> Any:
    cur = payload
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return _MISSING
    return cur


def rule_matches(rule: Rule, payload: Any) -> bool:
    for key, expected in rule.match.items():
        if _lookup(payload, key) != expected:
            return False
    for key, pattern in rule.match_regex.items():
        val = _lookup(payload, key)
        if val is _MISSING or not isinstance(val, (str, int, float)):
            return False
        if not re.search(pattern, str(val)):
            return False
    return True


def parse_payload(body: bytes, content_type: str | None) -> Any:
    """Best-effort JSON extraction (plain JSON or Discord multipart ``payload_json``)."""
    ct = (content_type or "").lower()
    try:
        if "multipart/form-data" in ct:
            from .sanitize import multipart_get_payload_json

            raw = multipart_get_payload_json(body, content_type or "")
            return json.loads(raw) if raw is not None else None
        if body:
            return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    return None


def choose_route(cfg: Config, path_route: str | None, payload: Any) -> str | None:
    """Return the route name, or ``None`` if an explicit route does not exist."""
    if path_route:
        return path_route if path_route in cfg.routes else None
    if payload is not None:
        for rule in cfg.rules:
            if rule_matches(rule, payload):
                return rule.route
    return DEFAULT_ROUTE
