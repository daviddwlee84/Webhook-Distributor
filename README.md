# Webhook Distributor

Receive one webhook and fan it out to many destinations (e.g. several Discord channels).
Runs self-hosted (Flask / Docker / systemd) or serverless (Azure Functions, AWS Lambda) from the same core.

- **Routing**: choose destinations by URL path (`/hook/<token>/<route>`) or by payload rules; falls back to `default`.
- **Auth**: per-client path tokens. Clients such as [python-discord-webhook](https://github.com/lovvskillz/python-discord-webhook) only need the URL changed.
- **Hardening**: Discord `@everyone`/`@here` mentions stripped by default, destination URLs never echoed back, rate limits, duplicate-flood detection and auto-ban (optionally shared through Redis, with a fail2ban integration).
- **Config**: TOML with `${ENV_VAR}` secrets. Legacy `webhooks.txt` still works.
- **One CLI**: `wd serve | token | config | systemd | deploy | build | url | logs | destroy`.

📖 **Documentation:** [`docs/`](docs/index.md), built with Zensical. Once GitHub Pages is enabled it is published at <https://daviddwlee84.github.io/Webhook-Distributor/>.

> **Upgrading from v0.1:** existing `webhooks.txt` setups keep their old behaviour, but run `uv sync` before restarting. See [docs/upgrading.md](docs/upgrading.md).
>
> Upgrading after a compromise? Read [docs/security.md](docs/security.md#incident-response) first. The old version leaked destination URLs in its responses, so you need to recreate the Discord webhooks.

## Quick start

```bash
uv sync
cp webhook-distributor.toml.example webhook-distributor.toml   # edit destinations / routes
export WD_TOKEN_NAS=$(uv run wd token)
export DISCORD_ALERTS_URL=https://discord.com/api/webhooks/... DISCORD_OPS_URL=...
uv run wd config validate
uv run wd serve                       # 127.0.0.1:3128 by default; --host 0.0.0.0 to expose

uv run python debug.py --url http://127.0.0.1:3128/hook/$WD_TOKEN_NAS/alerts
```

Client side:

```python
from discord_webhook import DiscordWebhook
DiscordWebhook(url="http://<host>:3128/hook/<token>/alerts", content="hello").execute()
```

## URLs

| Request | Behaviour |
|---|---|
| `POST /hook/<token>` | payload `[[rules]]` → otherwise the `default` route |
| `POST /hook/<token>/<route>` | explicit route (404 if unknown) |
| `POST /`, `POST /<route>` | only when no `[auth].tokens` are configured (legacy mode) |
| `GET /healthz` | health check |

Response: `{"route": "alerts", "results": {"alerts": 204}}` with status `200` (all ok), `207` (partial) or `502` (all failed). Rejections: `401` bad token, `429` rate limited, `403` banned.

## Configuration

See [`webhook-distributor.toml.example`](webhook-distributor.toml.example). Lookup order:

1. `--webhooks URL ...` (legacy: one `default` route, no auth)
2. `--config FILE`
3. `$WD_CONFIG` (inline TOML; used by serverless)
4. `$WD_CONFIG_PATH`
5. `./webhook-distributor.toml`
6. `./webhooks.txt` (legacy; `wd config migrate` converts it to TOML)

```bash
uv run wd config validate     # resolves ${VARS} from the environment
uv run wd config show         # secrets masked
uv run wd config migrate --output webhook-distributor.toml
```

## Deployment

### Docker

```bash
docker compose up --build     # mounts ./ (webhook-distributor.toml) read-only; secrets from .env
```

### systemd user service

```bash
uv sync
uv run wd systemd install [--port 13128] [--config FILE]
uv run wd systemd status | logs | restart | uninstall
```

Config: `~/.config/webhook-distributor/config.toml`. Secrets: `~/.config/webhook-distributor/webhook-distributor.env`.
`./setup-systemd.sh [--host H] [--port P] [--uninstall]` still works and wraps the commands above. On first install it migrates `webhooks.systemd.txt` / `WEBHOOK_URLS`.

### Serverless

```bash
uv run wd deploy azure --name my-wd --resource-group wd-rg --location japaneast --config webhook-distributor.toml
uv run wd deploy aws   --name my-wd --region ap-northeast-1 --config webhook-distributor.toml --reserved-concurrency 5
uv run wd url aws | wd logs aws --follow | wd config push-aws | wd destroy aws --yes
```

Every deploy command accepts `--dry-run`. IaC alternatives: [`deploy/azure/main.bicep`](deploy/azure/main.bicep), [`deploy/aws/template.yaml`](deploy/aws/template.yaml) (SAM).
Details: [docs/deployment/serverless.md](docs/deployment/serverless.md), [docs/deployment/cli-vs-iac.md](docs/deployment/cli-vs-iac.md).

## Development

```bash
uv sync
uv run pytest

# documentation site
uv sync --group docs
uv run --no-sync zensical serve --dev-addr 127.0.0.1:8000
uv run --no-sync zensical build --strict && uv run --no-sync python scripts/check-docs-site.py
```

## References

- [Proxying to another web service with Flask - Stack Overflow](https://stackoverflow.com/questions/6656363/proxying-to-another-web-service-with-flask)
- [docs/zh-TW/discord-webhook-proxy-research.md](docs/zh-TW/discord-webhook-proxy-research.md): alternative Discord proxy projects (zh-TW)
- [Azure Functions HTTP trigger](https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-http-webhook-trigger), [AWS Lambda function URLs](https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html)
