# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Webhook Distributor receives a webhook and fans it out to multiple destinations (e.g. Discord webhooks), with path-token auth, routing, Discord mention sanitizing and abuse protection. The same framework-agnostic core runs on Flask (self-hosted), Azure Functions and AWS Lambda.

## Commands

```bash
uv sync                                   # install (incl. dev group: pytest, responses, discord-webhook, azure-functions)
uv run pytest                             # tests
uv run wd serve [--config F] [--host H] [--port P]
uv run wd token                           # new auth token
uv run wd config validate|show|migrate|push-azure|push-aws
uv run wd systemd install|uninstall|status|start|stop|restart|logs
uv run wd deploy azure|aws ... [--dry-run]
uv run wd build azure|aws                 # bundle zip only (for Bicep/SAM flows)
uv run wd url|logs|destroy azure|aws
python app.py ...                         # legacy entry: == wd serve ...
./setup-systemd.sh [--host H --port P | --uninstall]   # legacy wrapper of wd systemd
docker compose up --build
uv run python debug.py --url http://127.0.0.1:3128/hook/<token>[/<route>]
```

## Architecture

- `webhook_distributor/core.py`: `Distributor.handle(Request) -> Response`. Path parsing (`/hook/<token>[/<route>]`, `/healthz`), auth, abuse checks, routing, dispatch. Pure Python, with no framework imports.
- `config.py`: TOML → frozen dataclasses (`Config`, `Destination`, `Rule`, `ServerConfig`), `${ENV}` expansion, source priority (`--webhooks` > `--config` > `$WD_CONFIG` > `$WD_CONFIG_PATH` > `./webhook-distributor.toml` > legacy `webhooks.txt`).
- `auth.py`: constant-time token check; `router.py`: path route > `[[rules]]` (dotted JSON path `match` / `match_regex`) > `default`.
- `sanitize.py`: forces Discord `allowed_mentions={"parse":[]}` (JSON and multipart `payload_json`).
- `dispatcher.py`: concurrent fan-out (ThreadPoolExecutor + requests), forwards only Content-Type/User-Agent/Accept, merges query string, retries one short 429.
- `abuse.py`: `limits`-based per-IP / per-token / duplicate-body / auth-failure limits + auto-ban; logs `ABUSE ip=... reason=...` (fail2ban filter in `deploy/fail2ban/`).
- `adapters/`: `flask_app.py`, `azure.py` (v2 model, `deploy/azure/function_app.py` imports it), `aws_lambda.py` (Function URL payload v2).
- `cli.py`: tyro subcommands, entry point `wd`. `deploy/{systemd,azure,aws}.py` wrap systemctl / az / aws via `deploy.Runner` (supports dry-run, masks secrets).
- `deploy/azure/` (function_app.py, host.json with `routePrefix: ""`, main.bicep), `deploy/aws/template.yaml` (SAM).

## Key Details

- Responses never include destination URLs (they contain Discord secrets); they use destination names.
- Never log request paths (they contain tokens). The Werkzeug access log is silenced for this reason.
- `X-Forwarded-For` is only trusted with `[abuse].trust_forwarded_for`, and then the right-most entry is used. The Azure adapter always derives the client IP from the right-most XFF entry.
- Abuse state with `memory://` is per-process/instance; serverless should use `redis://` for reliable limits.
- Docs site: Zensical (`zensical.toml`, explicit `nav`; docs group pinned `zensical==0.1.2`). English pages in `docs/`; Traditional Chinese notes in `docs/zh-TW/` (not translations). After adding a page, also add it to `nav`, then run `uv run --no-sync zensical build --strict && uv run --no-sync python scripts/check-docs-site.py`. `.github/workflows/docs-check.yml` builds on PRs and deploys to GitHub Pages from `main`. The `zensical-site-bootstrap` skill is installed in `.agents/skills/` (lock: `skills-lock.json`).
