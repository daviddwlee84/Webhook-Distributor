"""Azure Functions adapter (Python v2 programming model).

Used by ``deploy/azure/function_app.py``. Requires ``azure-functions``
(``pip install webhook-distributor[azure]``).
Config: ``WD_CONFIG`` (inline TOML) or ``WD_CONFIG_PATH`` app setting.
"""

from __future__ import annotations

import sys
from functools import lru_cache

import azure.functions as func
from loguru import logger

from .. import config as config_mod
from ..core import Distributor, Request, ip_from_xff


@lru_cache(maxsize=1)
def _distributor() -> Distributor:
    logger.remove()
    logger.add(sys.stderr, level="INFO", format="{level} {message}")
    cfg = config_mod.load()
    logger.info("Loaded config from {} ({} routes)", cfg.source, len(cfg.routes))
    return Distributor(cfg)


def to_request(req: func.HttpRequest) -> Request:
    from urllib.parse import urlsplit

    parts = urlsplit(req.url)
    headers = dict(req.headers)
    # The Functions front end appends the real client address ("ip:port") to
    # X-Forwarded-For; the right-most entry is the one it added.
    xff = next((v for k, v in headers.items() if k.lower() == "x-forwarded-for"), None)
    return Request(
        method=req.method,
        path=parts.path,
        headers=headers,
        body=req.get_body() or b"",
        query=parts.query,
        remote_addr=ip_from_xff(xff) or "",
    )


def handle(req: func.HttpRequest) -> func.HttpResponse:
    res = _distributor().handle(to_request(req))
    return func.HttpResponse(res.json, status_code=res.status, mimetype="application/json")


def build_app() -> func.FunctionApp:
    app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

    @app.route(route="{*path}", methods=["GET", "POST"])
    def distributor(req: func.HttpRequest) -> func.HttpResponse:
        return handle(req)

    return app
