# Self-hosted deployment

## Foreground

```bash
uv run wd serve [--config FILE] [--host H] [--port P] [--log-file F]
```

`python app.py ...` still works and is the same as `wd serve ...`.

!!! note
    `wd serve` uses Flask's threaded server. That is fine for webhook volumes, which are typically a few requests per second. If you need more throughput or TLS, put it behind nginx or Caddy (and set `[abuse].trust_forwarded_for = true`).

## Docker

```bash
cp webhook-distributor.toml.example webhook-distributor.toml   # edit
cat > .env <<'EOF'
WD_TOKEN_NAS=...
DISCORD_ALERTS_URL=...
DISCORD_OPS_URL=...
EOF
docker compose up --build -d
```

- The project directory is mounted read-only at `/config`, which is the working directory, so `webhook-distributor.toml` (or legacy `webhooks.txt`) is picked up automatically.
- Secrets come from `.env` (git-ignored).
- File logging is off inside the container. Use `docker compose logs -f`.

## systemd user service

```bash
uv sync
uv run wd systemd install                 # optional: --port 13128 --host 127.0.0.1 --config FILE
uv run wd systemd status
uv run wd systemd logs                    # follow; --no-follow for the last 200 lines
uv run wd systemd restart                 # after editing config/secrets
uv run wd systemd uninstall               # config is kept
```

| File | Purpose |
|---|---|
| `~/.config/webhook-distributor/config.toml` | Config (created on first install, mode 600) |
| `~/.config/webhook-distributor/webhook-distributor.env` | Secrets referenced as `${VAR}` (mode 600) |
| `~/.config/systemd/user/webhook-distributor.service` | Generated unit |

On first install, the installer migrates the old setup:

- `WEBHOOK_URLS`, `WEBHOOK_HOST` and `WEBHOOK_PORT` from the old env file.
- Otherwise, `webhooks.systemd.txt`.

`loginctl enable-linger` is run so the service survives logout. Preview everything with `--dry-run`.

`./setup-systemd.sh [--host H] [--port P] [--uninstall]` is kept as a thin wrapper.

!!! info "Fixed in v0.2"
    The old unit set `WatchdogSec=60`, but the app never sent `sd_notify` heartbeats, so systemd restarted it every 60 seconds. The generated unit no longer sets a watchdog.

## fail2ban

See [Security → fail2ban](../security.md#escalate-to-the-firewall-with-fail2ban).
