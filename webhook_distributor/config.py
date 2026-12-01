"""Configuration loading.

Sources, highest priority first:

1. Explicit webhook URLs (``--webhooks``) -> a single ``default`` route.
2. An explicit TOML path (``--config``).
3. ``WD_CONFIG`` env var holding inline TOML (handy for serverless app settings).
4. ``WD_CONFIG_PATH`` env var pointing at a TOML file.
5. ``webhook-distributor.toml`` in the working directory.
6. Legacy ``webhooks.txt`` (one URL per line) -> a single ``default`` route.

String values may reference environment variables as ``${NAME}`` so secrets
(Discord webhook URLs, auth tokens) never have to live in the file itself.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .abuse import LEGACY_ABUSE, AbuseConfig

DEFAULT_ROUTE = "default"
DEFAULT_TOML = "webhook-distributor.toml"
DEFAULT_LEGACY = "webhooks.txt"
DEFAULT_TIMEOUT = 10.0

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class ConfigError(ValueError):
    """Raised for an invalid or unresolvable configuration."""


@dataclass(frozen=True)
class Destination:
    name: str
    url: str
    timeout: float = DEFAULT_TIMEOUT
    headers: Mapping[str, str] = field(default_factory=dict)
    # Force Discord ``allowed_mentions = {"parse": []}`` so a leaked token
    # cannot be used to ping @everyone / @here / roles.
    sanitize_mentions: bool = True


@dataclass(frozen=True)
class Rule:
    route: str
    match: Mapping[str, Any] = field(default_factory=dict)
    match_regex: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ServerConfig:
    # Loopback by default: exposing the relay to the network is an explicit choice
    # (--host 0.0.0.0 / [server].host). Docker and systemd pass the host explicitly.
    host: str = "127.0.0.1"
    port: int = 3128
    log_file: str = "webhook-distributor.log"


@dataclass(frozen=True)
class Config:
    destinations: Mapping[str, Destination]
    routes: Mapping[str, tuple[str, ...]]
    rules: tuple[Rule, ...] = ()
    # token name -> token value. Empty means "no auth" (legacy behaviour).
    tokens: Mapping[str, str] = field(default_factory=dict)
    server: ServerConfig = field(default_factory=ServerConfig)
    abuse: AbuseConfig = field(default_factory=AbuseConfig)
    source: str = "<memory>"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.tokens)

    def route_destinations(self, route: str) -> list[Destination]:
        return [self.destinations[n] for n in self.routes[route]]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def expand_env(value: Any, env: Mapping[str, str] | None = None, *, strict: bool = True) -> Any:
    """Recursively replace ``${VAR}`` in strings with values from ``env``."""
    env = os.environ if env is None else env
    if isinstance(value, str):

        def repl(m: re.Match[str]) -> str:
            name = m.group(1)
            if name in env:
                return env[name]
            if strict:
                raise ConfigError(f"environment variable ${{{name}}} is not set")
            return m.group(0)

        return _ENV_RE.sub(repl, value)
    if isinstance(value, list):
        return [expand_env(v, env, strict=strict) for v in value]
    if isinstance(value, dict):
        return {k: expand_env(v, env, strict=strict) for k, v in value.items()}
    return value


def _check_name(kind: str, name: str) -> None:
    if not _NAME_RE.match(name):
        raise ConfigError(f"invalid {kind} name {name!r} (allowed: letters, digits, _ . -)")


def _check_url(name: str, url: str) -> None:
    if not url.startswith(("http://", "https://")):
        raise ConfigError(f"destination {name!r}: url must start with http:// or https://")


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def from_urls(urls: list[str] | tuple[str, ...], *, source: str = "<urls>") -> Config:
    """Legacy mode: every URL in one ``default`` route, no auth.

    Keeps v0.1 behaviour for existing deployments: payloads are forwarded
    untouched (no mention sanitizing) and abuse protection only rate-limits
    (no duplicate detection, no auto-ban). Migrate to TOML to opt in.
    """
    if not urls:
        raise ConfigError("no webhook URLs given")
    dests: dict[str, Destination] = {}
    for i, url in enumerate(urls, 1):
        name = f"dest{i}"
        _check_url(name, url)
        dests[name] = Destination(name=name, url=url, sanitize_mentions=False)
    return Config(destinations=dests, routes={DEFAULT_ROUTE: tuple(dests)}, abuse=LEGACY_ABUSE, source=source)


def from_legacy_file(path: str | Path) -> Config:
    lines = Path(path).read_text().splitlines()
    urls = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if not urls:
        raise ConfigError(f"{path} is empty — no destinations configured")
    return from_urls(urls, source=str(path))


def from_dict(data: Mapping[str, Any], *, env: Mapping[str, str] | None = None, source: str = "<dict>") -> Config:
    unknown_top = set(data) - {"server", "auth", "destinations", "routes", "rules", "abuse"}
    if unknown_top:
        raise ConfigError(f"unknown top-level sections {sorted(unknown_top)}")
    data = expand_env(dict(data), env)

    # --- server ---
    srv = data.get("server", {}) or {}
    server = ServerConfig(
        host=str(srv.get("host", ServerConfig.host)),
        port=int(srv.get("port", ServerConfig.port)),
        log_file=str(srv.get("log_file", ServerConfig.log_file)),
    )

    # --- destinations ---
    raw_dests = data.get("destinations") or {}
    if not raw_dests:
        raise ConfigError("[destinations] is empty — no destinations configured")
    dests: dict[str, Destination] = {}
    for name, val in raw_dests.items():
        _check_name("destination", name)
        if isinstance(val, str):
            val = {"url": val}
        if not isinstance(val, dict) or "url" not in val:
            raise ConfigError(f"destination {name!r} must be a URL string or a table with 'url'")
        unknown = set(val) - {"url", "timeout", "headers", "sanitize_mentions"}
        if unknown:
            raise ConfigError(f"destination {name!r}: unknown keys {sorted(unknown)}")
        _check_url(name, val["url"])
        dests[name] = Destination(
            name=name,
            url=val["url"],
            timeout=float(val.get("timeout", DEFAULT_TIMEOUT)),
            headers=dict(val.get("headers", {})),
            sanitize_mentions=bool(val.get("sanitize_mentions", True)),
        )

    # --- routes ---
    raw_routes = dict(data.get("routes") or {})
    raw_routes.setdefault(DEFAULT_ROUTE, list(dests))
    routes: dict[str, tuple[str, ...]] = {}
    for name, members in raw_routes.items():
        _check_name("route", name)
        if isinstance(members, str):
            members = [members]
        if not members:
            raise ConfigError(f"route {name!r} has no destinations")
        for m in members:
            if m not in dests:
                raise ConfigError(f"route {name!r} references unknown destination {m!r}")
        routes[name] = tuple(members)

    # --- rules ---
    rules: list[Rule] = []
    for i, r in enumerate(data.get("rules") or []):
        if "route" not in r:
            raise ConfigError(f"rules[{i}] is missing 'route'")
        if r["route"] not in routes:
            raise ConfigError(f"rules[{i}] references unknown route {r['route']!r}")
        if not r.get("match") and not r.get("match_regex"):
            raise ConfigError(f"rules[{i}] needs 'match' and/or 'match_regex'")
        for pat in (r.get("match_regex") or {}).values():
            try:
                re.compile(pat)
            except re.error as e:
                raise ConfigError(f"rules[{i}] bad regex {pat!r}: {e}") from e
        rules.append(Rule(route=r["route"], match=dict(r.get("match") or {}), match_regex=dict(r.get("match_regex") or {})))

    # --- auth ---
    auth = data.get("auth") or {}
    raw_tokens = auth.get("tokens") or {}
    if isinstance(raw_tokens, list):  # allow a bare list: names are generated
        raw_tokens = {f"token{i}": t for i, t in enumerate(raw_tokens, 1)}
    tokens: dict[str, str] = {}
    for name, tok in raw_tokens.items():
        tok = str(tok)
        if not tok:
            continue  # empty (e.g. unset optional env) -> skip
        if len(tok) < 16:
            raise ConfigError(f"auth token {name!r} is too short (min 16 chars; use `wd token`)")
        if "/" in tok:
            raise ConfigError(f"auth token {name!r} must not contain '/'")
        tokens[name] = tok

    return Config(
        destinations=dests,
        routes=routes,
        rules=tuple(rules),
        tokens=tokens,
        server=server,
        abuse=AbuseConfig.from_dict(data.get("abuse")),
        source=source,
    )


def from_toml_string(text: str, *, env: Mapping[str, str] | None = None, source: str = "<toml>") -> Config:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{source}: invalid TOML: {e}") from e
    return from_dict(data, env=env, source=source)


def from_toml_file(path: str | Path, *, env: Mapping[str, str] | None = None) -> Config:
    return from_toml_string(Path(path).read_text(), env=env, source=str(path))


def load(
    *,
    config_path: str | None = None,
    webhooks: tuple[str, ...] | list[str] = (),
    legacy_file: str | None = None,
    base_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Config:
    """Resolve configuration following the documented priority order."""
    env = os.environ if env is None else env
    base = Path(base_dir) if base_dir else Path.cwd()

    def resolve(p: str) -> Path:
        pp = Path(p).expanduser()
        return pp if pp.is_absolute() else base / pp

    if webhooks:
        return from_urls(list(webhooks), source="--webhooks")
    if config_path:
        return from_toml_file(resolve(config_path), env=env)
    if env.get("WD_CONFIG"):
        return from_toml_string(env["WD_CONFIG"], env=env, source="$WD_CONFIG")
    if env.get("WD_CONFIG_PATH"):
        return from_toml_file(resolve(env["WD_CONFIG_PATH"]), env=env)
    default_toml = base / DEFAULT_TOML
    if default_toml.exists():
        return from_toml_file(default_toml, env=env)
    legacy = resolve(legacy_file or DEFAULT_LEGACY)
    if legacy.exists():
        return from_legacy_file(legacy)
    raise ConfigError(
        f"no configuration found: pass --config, set WD_CONFIG/WD_CONFIG_PATH, "
        f"or create {default_toml} (or legacy {legacy})"
    )


def legacy_to_toml(urls: list[str]) -> str:
    """Render a legacy URL list as an equivalent TOML config (for `wd config migrate`)."""
    lines = [
        "# Migrated from webhooks.txt by `wd config migrate`.",
        "# Move secrets into environment variables and reference them as ${VAR}.",
        "",
        "[auth]",
        "# Generate with `wd token`; clients then POST to /hook/<token>[/<route>]",
        '# tokens = { default = "${WD_TOKEN}" }',
        "",
        "[destinations]",
    ]
    names = []
    for i, url in enumerate(urls, 1):
        names.append(f"dest{i}")
        lines.append(f'dest{i} = "{url}"')
    lines += ["", "[routes]", "default = [" + ", ".join(f'"{n}"' for n in names) + "]", ""]
    return "\n".join(lines)
