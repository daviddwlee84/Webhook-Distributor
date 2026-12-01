# Architecture

```mermaid
flowchart TB
    subgraph Adapters
        F["adapters/flask_app.py<br/>wd serve · Docker · systemd"]
        AZ["adapters/azure.py<br/>Functions v2 model"]
        L["adapters/aws_lambda.py<br/>Function URL payload v2"]
    end
    F --> CORE
    AZ --> CORE
    L --> CORE
    subgraph CORE["core.Distributor.handle(Request) → Response"]
        direction LR
        A1["abuse.pre_auth<br/>(ban, per_ip)"] --> A2["auth.check_token"] --> A3["abuse.post_auth<br/>(per_token, duplicate)"] --> R["router.choose_route"] --> D["dispatcher.dispatch"]
    end
    D --> S["sanitize.harden_discord_body"]
    S --> X["Destinations (parallel)"]
```

*Text version:*

1. Each platform adapter converts its native request into a plain `core.Request`.
2. `Distributor.handle` runs these steps in order:
    1. Ban and per-IP checks.
    2. Token authentication.
    3. Per-token and duplicate checks.
    4. Route selection.
3. The dispatcher sanitizes the body for each destination and sends to all of them in parallel.

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | TOML → frozen dataclasses; `${ENV}` expansion; source priority; legacy `webhooks.txt` |
| `auth.py` | Constant-time token check; token generation |
| `router.py` | Path route → `[[rules]]` (dotted-path `match` / `match_regex`) → `default`; payload parsing (JSON and multipart) |
| `sanitize.py` | Forces Discord `allowed_mentions = {"parse": []}` |
| `dispatcher.py` | `ThreadPoolExecutor` fan-out with `requests`; header allowlist; query merge; one short 429 retry |
| `abuse.py` | `limits`-based limits and auto-ban; `ABUSE ip=… reason=…` log lines |
| `core.py` | URL layout (`/healthz`, `/hook/<token>[/<route>]`, legacy `/[route]`), status aggregation |
| `adapters/*` | Platform glue: Flask, Azure Functions, AWS Lambda |
| `cli.py` | `wd` (tyro subcommands) |
| `deploy/*` | `systemctl` / `az` / `aws` wrappers via `Runner` (dry-run, secret masking) |

`core` and everything below it import no web framework. That is what lets the same code run in a Lambda zip, which bundles only `requests`, `loguru` and `limits`.

## Design decisions

- **Path tokens over headers or HMAC.** Many webhook clients can only set a URL. HMAC is stronger, but clients would have to compute signatures.
- **Names, not URLs, in responses.** Destination URLs are credentials.
- **Sanitize by default.** It limits the damage if a token ever leaks.
- **Right-most `X-Forwarded-For`.** The left-most entry is attacker-controlled.
- **`limits` instead of a hand-rolled limiter.** It is mature, framework-agnostic, and supports Redis, Memcached and MongoDB storage for multi-instance deployments.

## Tests

```bash
uv run pytest
```

The tests cover config parsing and priority, auth, routing, sanitizing (JSON and multipart), abuse limits and bans, XFF parsing, all three adapters, and compatibility with `python-discord-webhook`.
