import json

import pytest
import responses

from webhook_distributor import config as config_mod
from webhook_distributor.core import Distributor, Request, ip_from_xff

from .conftest import TOKEN, make_cfg

A = "https://discord.example/api/webhooks/1/aaa"
B = "https://discord.example/api/webhooks/2/bbb"
RAW = "https://other.example/hook"
JSON = {"Content-Type": "application/json"}


def post(dist, path, payload=None, ip="9.9.9.9", headers=JSON, body=None, query=""):
    body = body if body is not None else json.dumps(payload or {"content": "hi"}).encode()
    return dist.handle(Request("POST", path, headers, body, query=query, remote_addr=ip))


@pytest.fixture
def mocked():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as r:
        for u in (A, B, RAW):
            r.add(responses.POST, u, status=204)
        yield r


def sent_to(mocked):
    return sorted(c.request.url.split("?")[0] for c in mocked.calls)


def test_healthz(cfg):
    res = Distributor(cfg).handle(Request("GET", "/healthz", {}))
    assert res.status == 200 and res.body == {"status": "ok"}


def test_auth_required(cfg, mocked):
    d = Distributor(cfg)
    assert post(d, "/").status == 401
    assert post(d, "/alerts").status == 401
    assert post(d, "/hook/" + "x" * 24).status == 401
    assert post(d, "/hook").status == 404
    assert len(mocked.calls) == 0


def test_default_route_and_no_url_leak(cfg, mocked):
    res = post(Distributor(cfg), f"/hook/{TOKEN}")
    assert res.status == 200
    assert res.body == {"route": "default", "results": {"a": 204, "b": 204}}
    assert "discord" not in res.json  # destination URLs (secrets) never leak
    assert sent_to(mocked) == sorted([A, B])


def test_path_route(cfg, mocked):
    res = post(Distributor(cfg), f"/hook/{TOKEN}/alerts")
    assert res.body["route"] == "alerts"
    assert sent_to(mocked) == [A]


def test_unknown_route(cfg, mocked):
    assert post(Distributor(cfg), f"/hook/{TOKEN}/nope").status == 404
    assert post(Distributor(cfg), f"/hook/{TOKEN}/a/b").status == 404


def test_payload_rules(cfg, mocked):
    d = Distributor(cfg)
    assert post(d, f"/hook/{TOKEN}", {"username": "risk-bot", "content": "x"}).body["route"] == "alerts"
    assert post(d, f"/hook/{TOKEN}", {"embeds": [{"title": "RAW thing"}]}).body["route"] == "raw"
    assert post(d, f"/hook/{TOKEN}", {"username": "other"}).body["route"] == "default"
    # explicit path wins over rules
    assert post(d, f"/hook/{TOKEN}/raw", {"username": "risk-bot"}).body["route"] == "raw"


def test_mentions_sanitized(cfg, mocked):
    post(Distributor(cfg), f"/hook/{TOKEN}", {"content": "@everyone pwned", "allowed_mentions": {"parse": ["everyone"]}})
    for call in mocked.calls:
        assert json.loads(call.request.body)["allowed_mentions"] == {"parse": []}


def test_sanitize_disabled_per_destination(cfg, mocked):
    post(Distributor(cfg), f"/hook/{TOKEN}/raw", {"content": "@everyone"})
    assert "allowed_mentions" not in json.loads(mocked.calls[0].request.body)


def test_query_forwarded_and_headers_filtered(cfg, mocked):
    hdrs = {**JSON, "Cookie": "secret", "Authorization": "Bearer x", "User-Agent": "ua"}
    post(Distributor(cfg), f"/hook/{TOKEN}/alerts", headers=hdrs, query="wait=true")
    req = mocked.calls[0].request
    assert req.url.endswith("?wait=true")
    assert "Cookie" not in req.headers and "Authorization" not in req.headers
    assert req.headers["User-Agent"] == "ua"


def test_partial_failure(cfg, mocked):
    mocked.replace(responses.POST, B, status=500)
    res = post(Distributor(cfg), f"/hook/{TOKEN}")
    assert res.status == 207 and res.body["results"] == {"a": 204, "b": 500}


def test_total_failure(cfg, mocked):
    import requests

    mocked.replace(responses.POST, A, body=requests.ConnectionError("down"))
    res = post(Distributor(cfg), f"/hook/{TOKEN}/alerts")
    assert res.status == 502 and res.body["results"] == {"a": 502}


def test_get_on_hook_not_allowed(cfg, mocked):
    res = Distributor(cfg).handle(Request("GET", f"/hook/{TOKEN}", {}, remote_addr="1.1.1.1"))
    assert res.status == 405


def test_legacy_no_auth_accepts_any_path(mocked):
    """v0.1 ignored the request path; clients often reuse Discord's path."""
    cfg = config_mod.from_urls([A, B])
    d = Distributor(cfg)
    for path in ("/", "/default", "/nope", "/hook/whatever", "/api/webhooks/123/abc"):
        res = post(d, path)
        assert res.status == 200 and res.body["route"] == "default", path


def test_legacy_keeps_payload_and_does_not_ban(mocked):
    cfg = config_mod.from_urls([A])
    d = Distributor(cfg)
    statuses = [post(d, "/", {"content": "@everyone disk full"}).status for _ in range(10)]
    assert statuses == [200] * 10  # repeated identical alerts are fine (no duplicate/ban)
    assert "allowed_mentions" not in json.loads(mocked.calls[0].request.body)  # untouched


def test_no_auth_toml_named_route(mocked):
    cfg = config_mod.from_toml_string(
        f'[destinations]\na = "{A}"\nb = "{B}"\n[routes]\ndefault = ["a", "b"]\nonly_a = ["a"]\n'
    )
    d = Distributor(cfg)
    assert post(d, "/only_a").body["route"] == "only_a"
    assert post(d, "/x/only_a").body["route"] == "default"


def test_ban_after_zero_disables_ban(mocked):
    cfg = make_cfg('per_ip = "1000/minute"\nduplicate = "1/minute"\nban_after = 0\n')
    d = Distributor(cfg)
    assert [post(d, f"/hook/{TOKEN}/alerts", {"c": 1}).status for _ in range(5)] == [200, 429, 429, 429, 429]
    assert post(d, f"/hook/{TOKEN}/alerts", {"c": 2}).status == 200


# --- abuse ------------------------------------------------------------------


def test_duplicate_flood_then_ban(mocked):
    cfg = make_cfg('per_ip = "1000/minute"\nduplicate = "2/minute"\nban_after = 2\nban_seconds = 60\n')
    d = Distributor(cfg)
    statuses = [post(d, f"/hook/{TOKEN}/alerts", {"content": "spam"}).status for _ in range(4)]
    assert statuses == [200, 200, 429, 429]
    # second violation => banned, even for different content
    assert post(d, f"/hook/{TOKEN}/alerts", {"content": "fresh"}).status == 403
    # other IPs unaffected
    assert post(d, f"/hook/{TOKEN}/alerts", {"content": "spam"}, ip="8.8.8.8").status == 200


def test_auth_bruteforce_ban(mocked):
    cfg = make_cfg('auth_failures = "2/hour"\nban_after = 1\n')
    d = Distributor(cfg)
    assert [post(d, "/hook/" + "x" * 24).status for _ in range(3)] == [401, 401, 401]
    # third failure exceeded auth_failures -> violation -> ban (ban_after = 1)
    assert post(d, f"/hook/{TOKEN}").status == 403


def test_per_ip_limit(mocked):
    cfg = make_cfg('per_ip = "2/minute"\nduplicate = ""\n')
    d = Distributor(cfg)
    assert [post(d, f"/hook/{TOKEN}/alerts", {"n": i}).status for i in range(3)] == [200, 200, 429]


def test_allowlist_and_disabled(mocked):
    cfg = make_cfg('per_ip = "1/minute"\nallowlist = ["9.9.9.9"]\n')
    d = Distributor(cfg)
    assert all(post(d, f"/hook/{TOKEN}/alerts", {"n": i}).status == 200 for i in range(3))
    cfg = make_cfg('enabled = false\nper_ip = "1/minute"\n')
    d = Distributor(cfg)
    assert all(post(d, f"/hook/{TOKEN}/alerts", {"n": i}).status == 200 for i in range(3))


def test_trust_forwarded_for(mocked):
    cfg = make_cfg('per_ip = "1/minute"\ntrust_forwarded_for = true\n')
    d = Distributor(cfg)
    h = {**JSON, "X-Forwarded-For": "6.6.6.6, 5.5.5.5"}
    assert post(d, f"/hook/{TOKEN}/alerts", headers=h).status == 200
    # spoofing the left-most entry does not dodge the limit
    h2 = {**JSON, "X-Forwarded-For": "7.7.7.7, 5.5.5.5"}
    assert post(d, f"/hook/{TOKEN}/alerts", {"x": 1}, headers=h2).status == 429


@pytest.mark.parametrize(
    "xff, ip",
    [("1.2.3.4", "1.2.3.4"), ("a, 1.2.3.4:5678", "1.2.3.4"), ("::1", "::1"), ("[2001:db8::1]:443", "2001:db8::1"), ("", None)],
)
def test_ip_from_xff(xff, ip):
    assert ip_from_xff(xff) == ip


@pytest.mark.parametrize(
    "hdr",
    [{"Authorization": f"Bearer {TOKEN}"}, {"authorization": f"bearer {TOKEN}"}, {"X-Auth-Token": TOKEN}],
)
def test_header_token(cfg, mocked, hdr):
    d = Distributor(cfg)
    res = post(d, "/alerts", headers={**JSON, **hdr})
    assert res.status == 200 and res.body["route"] == "alerts"
    assert post(d, "/", headers={**JSON, **hdr}).body["route"] == "default"
    assert post(d, "/a/b", headers={**JSON, **hdr}).status == 404
    # the auth header is never forwarded downstream
    assert all("Authorization" not in c.request.headers and "X-Auth-Token" not in c.request.headers for c in mocked.calls)


def test_header_token_wrong(cfg, mocked):
    d = Distributor(cfg)
    assert post(d, "/alerts", headers={**JSON, "Authorization": "Bearer " + "z" * 24}).status == 401
    assert post(d, "/alerts", headers={**JSON, "Authorization": "Basic abc"}).status == 401


def test_default_bind_is_loopback():
    assert config_mod.ServerConfig().host == "127.0.0.1"
