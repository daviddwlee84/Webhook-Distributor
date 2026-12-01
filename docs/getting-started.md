# Getting started

## Requirements

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)

## Install

```bash
git clone https://github.com/daviddwlee84/Webhook-Distributor.git
cd Webhook-Distributor
uv sync
```

## Configure

```bash
cp webhook-distributor.toml.example webhook-distributor.toml
```

A minimal config looks like this:

```toml
[auth]
tokens = { nas = "${WD_TOKEN_NAS}" }

[destinations]
alerts = "${DISCORD_ALERTS_URL}"
ops    = "${DISCORD_OPS_URL}"

[routes]
default = ["alerts", "ops"]
alerts  = ["alerts"]
```

Secrets stay in the environment:

```bash
export WD_TOKEN_NAS=$(uv run wd token)
export DISCORD_ALERTS_URL=https://discord.com/api/webhooks/<id>/<token>
export DISCORD_OPS_URL=https://discord.com/api/webhooks/<id>/<token>

uv run wd config validate
# OK: webhook-distributor.toml: 2 destinations, 2 routes, 0 rules, 1 tokens, abuse=on
```

## Run

```bash
uv run wd serve          # listens on 0.0.0.0:3128 by default
```

## Send a message

=== "python-discord-webhook"

    ```python
    from discord_webhook import DiscordWebhook

    DiscordWebhook(
        url="http://127.0.0.1:3128/hook/<token>/alerts",
        content="hello from the distributor",
    ).execute()
    ```

=== "curl"

    ```bash
    curl -X POST "http://127.0.0.1:3128/hook/$WD_TOKEN_NAS/alerts" \
      -H 'Content-Type: application/json' \
      -d '{"content": "hello"}'
    ```

=== "debug.py"

    ```bash
    uv run python debug.py --url "http://127.0.0.1:3128/hook/$WD_TOKEN_NAS/alerts"
    ```

The response tells you what happened, using destination **names** only:

```json
{"route": "alerts", "results": {"alerts": 204}}
```

| Status | Meaning |
|---|---|
| `200` | All destinations accepted the request |
| `207` | Some destinations failed |
| `502` | All destinations failed |
| `401` | Missing or wrong token |
| `404` | Unknown route |
| `429` | Rate limited |
| `403` | IP is banned |

## Upgrading from v0.1

- `python app.py ...` and `./setup-systemd.sh ...` still work.
- `webhooks.txt` still works (one `default` route, no auth). Run `uv run wd config migrate --output webhook-distributor.toml` to convert it.
- Only `POST` is forwarded now. Use `GET /healthz` for health checks.

!!! warning "If your old instance was exposed"
    v0.1 returned full destination URLs in its responses, so anyone who reached it could post to your Discord webhooks **directly**. Recreate those webhooks in Discord. See [Security](security.md#incident-response).
