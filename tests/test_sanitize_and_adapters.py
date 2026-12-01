import base64
import json

import responses

from webhook_distributor.adapters import aws_lambda
from webhook_distributor.adapters.flask_app import create_app
from webhook_distributor.router import parse_payload
from webhook_distributor.sanitize import harden_discord_body, multipart_get_payload_json

from .conftest import TOKEN

A = "https://discord.example/api/webhooks/1/aaa"


def _multipart(payload: dict, boundary="XyZ") -> tuple[bytes, str]:
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="payload_json"\r\n\r\n'
        f"{json.dumps(payload)}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="a.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "@everyone file body untouched\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    return body, f"multipart/form-data; boundary={boundary}"


def test_multipart_hardening():
    body, ct = _multipart({"content": "@everyone", "username": "risk-bot"})
    out = harden_discord_body(body, ct)
    pj = json.loads(multipart_get_payload_json(out, ct))
    assert pj["allowed_mentions"] == {"parse": []}
    assert b"@everyone file body untouched" in out  # attachments untouched
    assert parse_payload(body, ct)["username"] == "risk-bot"


def test_form_content_field_neutralized():
    boundary = "b"
    body = f'--b\r\nContent-Disposition: form-data; name="content"\r\n\r\n@everyone hi\r\n--b--\r\n'.encode()
    out = harden_discord_body(body, f"multipart/form-data; boundary={boundary}")
    assert b"@everyone" not in out and "@​everyone".encode() in out


def test_non_json_passthrough():
    assert harden_discord_body(b"not json", "application/json") == b"not json"
    assert harden_discord_body(b"[1,2]", "application/json") == b"[1,2]"


@responses.activate
def test_flask_adapter(cfg):
    responses.add(responses.POST, A, status=204)
    client = create_app(cfg).test_client()
    assert client.get("/healthz").json == {"status": "ok"}
    assert client.post("/", json={"content": "x"}).status_code == 401
    r = client.post(f"/hook/{TOKEN}/alerts?wait=true", json={"content": "x"})
    assert r.status_code == 200 and r.json["results"] == {"a": 204}
    assert responses.calls[0].request.url.endswith("wait=true")


@responses.activate
def test_lambda_adapter(monkeypatch):
    from .conftest import TOML

    responses.add(responses.POST, A, status=204)
    monkeypatch.setenv("WD_CONFIG", TOML)
    aws_lambda._distributor.cache_clear()
    event = {
        "rawPath": f"/hook/{TOKEN}/alerts",
        "rawQueryString": "",
        "headers": {"content-type": "application/json"},
        "body": base64.b64encode(b'{"content":"x"}').decode(),
        "isBase64Encoded": True,
        "requestContext": {"http": {"method": "POST", "sourceIp": "203.0.113.5"}},
    }
    out = aws_lambda.handler(event)
    assert out["statusCode"] == 200
    assert json.loads(out["body"])["results"] == {"a": 204}
    aws_lambda._distributor.cache_clear()


def test_discord_webhook_library_compat(cfg):
    """python-discord-webhook only needs the URL changed."""
    from discord_webhook import DiscordWebhook

    client = create_app(cfg).test_client()
    with responses.RequestsMock() as r:
        r.add(responses.POST, A, status=204)
        r.add_passthru("http://wd.local")
        wh = DiscordWebhook(url=f"http://wd.local/hook/{TOKEN}/alerts", content="@everyone hello")
        # Route the library's request through the Flask test client.
        import requests

        def fake_post(url, **kw):
            path = url.split("wd.local", 1)[1]
            resp = client.post(path, data=kw.get("json") and json.dumps(kw["json"]) or kw.get("data"),
                               headers={"Content-Type": "application/json"} if kw.get("json") else {})
            out = requests.Response()
            out.status_code, out._content = resp.status_code, resp.data
            return out

        import discord_webhook.webhook as mod

        orig = mod.requests.post
        mod.requests.post = fake_post
        try:
            res = wh.execute()
        finally:
            mod.requests.post = orig
        assert res.status_code == 200
        assert json.loads(r.calls[0].request.body)["allowed_mentions"] == {"parse": []}


@responses.activate
def test_azure_adapter(monkeypatch):
    import azure.functions as func

    from webhook_distributor.adapters import azure

    from .conftest import TOML

    responses.add(responses.POST, A, status=204)
    monkeypatch.setenv("WD_CONFIG", TOML)
    azure._distributor.cache_clear()
    req = func.HttpRequest(
        method="POST",
        url=f"https://app.azurewebsites.net/hook/{TOKEN}/alerts?wait=true",
        headers={"Content-Type": "application/json", "X-Forwarded-For": "203.0.113.9:51234"},
        body=b'{"content":"x"}',
    )
    assert azure.to_request(req).remote_addr == "203.0.113.9"
    res = azure.handle(req)
    assert res.status_code == 200
    assert json.loads(res.get_body())["results"] == {"a": 204}
    assert responses.calls[0].request.url.endswith("?wait=true")
    azure._distributor.cache_clear()


def test_azure_function_app_builds():
    from webhook_distributor.adapters.azure import build_app

    app = build_app()
    assert len(app.get_functions()) == 1
