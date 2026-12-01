"""AWS Lambda adapter (Function URL / API Gateway HTTP API, payload format 2.0).

Handler: ``webhook_distributor.adapters.aws_lambda.handler``
Config:  ``WD_CONFIG`` (inline TOML) or ``WD_CONFIG_PATH`` env var.
"""

from __future__ import annotations

import base64
import sys
from functools import lru_cache

from loguru import logger

from .. import config as config_mod
from ..core import Distributor, Request


@lru_cache(maxsize=1)
def _distributor() -> Distributor:
    logger.remove()
    logger.add(sys.stdout, level="INFO", format="{level} {message}")
    cfg = config_mod.load()
    logger.info("Loaded config from {} ({} routes)", cfg.source, len(cfg.routes))
    return Distributor(cfg)


def event_to_request(event: dict) -> Request:
    http = (event.get("requestContext") or {}).get("http") or {}
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()
    return Request(
        method=http.get("method", event.get("httpMethod", "GET")),
        path=event.get("rawPath") or event.get("path") or "/",
        headers=event.get("headers") or {},
        body=raw,
        query=event.get("rawQueryString") or "",
        remote_addr=http.get("sourceIp", ""),
    )


def handler(event: dict, context=None) -> dict:
    res = _distributor().handle(event_to_request(event))
    return {"statusCode": res.status, "headers": dict(res.headers), "body": res.json}
