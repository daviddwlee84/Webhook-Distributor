# Upgrading from v0.1

Merging or pulling v0.2 doesn't touch running services. They change only when you update the checkout and restart. Existing **legacy setups keep working**: no auth, `webhooks.txt` / `--webhooks`, clients posting to any path.

## What stays the same in legacy mode

Legacy mode is a config loaded from `webhooks.txt`, `webhooks.systemd.txt`, `WEBHOOK_URLS` or `--webhooks`.

| v0.1 behaviour | v0.2 legacy mode |
|---|---|
| Any request path is forwarded to all destinations | Same. `/`, `/foo` and `/api/webhooks/<id>/<token>` all go to `default` |
| Payload forwarded as-is | Same. No mention sanitizing |
| No rate limiting | Generous per-IP limit (`120/minute`). No duplicate detection, **no auto-ban** |
| `python app.py --host --port --webhooks --webhooks-file --log-file` | Same flags |
| `./setup-systemd.sh [--host --port] [--uninstall]` | Same flags |

## What changes everywhere

| Change | Why | Impact |
|---|---|---|
| Responses are `{"route": ..., "results": {"dest1": 204}}` instead of `{full_url: status}` | Full URLs leaked Discord credentials | Clients that parsed the old body need updating. `python-discord-webhook` doesn't care. |
| Status `207` (partial) / `502` (all failed) instead of always `200` | Surfaces delivery failures | `python-discord-webhook` logs an error on non-2xx responses |
| Only `POST` is forwarded. `GET` returns `405`, except `GET /healthz` → `200` | Discord's `GET` exposes webhook details | Health checks should use `/healthz` |
| Only `Content-Type`, `User-Agent` and `Accept` headers are forwarded | Don't leak cookies or auth headers downstream | None for webhook clients |
| New dependency: `limits` | Abuse guard | **Run `uv sync` before restarting** |
| Default bind is `127.0.0.1` instead of `0.0.0.0` | Don't expose the relay by accident ([issue #1](https://github.com/daviddwlee84/Webhook-Distributor/issues/1)) | Only affects runs **without** `--host`. Docker, systemd and `setup-systemd.sh` pass the host explicitly. For a bare `python app.py`, add `--host 0.0.0.0`. |

## Checklist

### systemd (`setup-systemd.sh` install)

```bash
cd ~/Webhook-Distributor        # your checkout
git pull
uv sync                          # REQUIRED: without it the service crash-loops on ImportError
systemctl --user restart webhook-distributor
journalctl --user -u webhook-distributor -n 50 --no-pager
```

Optionally regenerate the unit. This removes the old `WatchdogSec=60`, which restarted the service every minute. It also moves the config to `~/.config/webhook-distributor/config.toml` (migrated from `webhooks.systemd.txt` / `WEBHOOK_URLS`):

```bash
uv run wd systemd install --dry-run    # review
uv run wd systemd install
```

!!! note
    After `wd systemd install`, the config is TOML instead of legacy, so the hardened defaults apply (strict paths, sanitizing, auto-ban). Add `[auth]` tokens before or right after switching. See below.

### Docker

```bash
git pull
docker compose up --build -d
docker compose logs -f
```

The project directory is mounted read-only. An existing `webhooks.txt` is picked up and runs in legacy mode.

### Then: opt in to the hardened mode

When you're ready, switch each deployment to TOML with tokens:

```bash
uv run wd config migrate --webhooks-file webhooks.txt --output webhook-distributor.toml
uv run wd token                      # one per client
# edit: move URLs to ${ENV_VARS}, add [auth].tokens, adjust [abuse]
uv run wd config validate
```

Then point clients at `/hook/<token>[/<route>]`. TOML configs get the full protection:

- auth required
- strict paths
- mention sanitizing
- duplicate detection
- auto-ban

!!! danger "If the old instance was reachable from the internet"
    Recreate the Discord webhooks. v0.1 leaked their URLs in responses. See [Security → Incident response](security.md#incident-response).
