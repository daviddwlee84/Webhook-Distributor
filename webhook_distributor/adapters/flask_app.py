"""Flask adapter (self-hosted: `wd serve`, Docker, systemd)."""

from __future__ import annotations

import logging

from flask import Flask, Response as FlaskResponse, request

from ..config import Config
from ..core import Distributor, Request

MAX_BODY = 26 * 1024 * 1024  # Discord's attachment limit is 25 MiB


def create_app(cfg: Config) -> Flask:
    app = Flask("webhook_distributor")
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY
    dist = Distributor(cfg)

    # Werkzeug's access log prints the request path, which contains the auth token.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    @app.route("/", defaults={"path": ""}, methods=["GET", "POST"])
    @app.route("/<path:path>", methods=["GET", "POST"])
    def handle(path: str) -> FlaskResponse:
        res = dist.handle(
            Request(
                method=request.method,
                path=request.path,
                headers=dict(request.headers),
                body=request.get_data(),
                query=request.query_string.decode("latin-1"),
                remote_addr=request.remote_addr or "",
            )
        )
        return FlaskResponse(res.json, status=res.status, headers=res.headers)

    app.extensions["webhook_distributor"] = dist
    return app
