# Webhook Distributor

Receive **one** webhook and fan it out to **many** destinations, such as several Discord channels, a Slack hook, or your own endpoint.

```mermaid
flowchart LR
    C["Client<br/>(NAS, CI, trading bot,<br/>python-discord-webhook)"] -->|"POST /hook/&lt;token&gt;/alerts"| WD["Webhook Distributor"]
    WD -->|route: alerts| D1["Discord #alerts"]
    WD -->|route: default| D2["Discord #ops"]
    WD -->|route: default| D3["Any HTTP endpoint"]
```

*Text version:* a client posts to `/hook/<token>/<route>`. The distributor checks the token, picks a route, and forwards the request to every destination in that route at the same time.

## Features

- **Fan-out with routing.** Pick destinations with a URL path (`/hook/<token>/alerts`) or with payload rules (for example `username == "risk-bot"`). Requests that match neither go to the `default` route.
- **Drop-in for existing clients.** Clients only change the URL. Libraries such as [python-discord-webhook](https://github.com/lovvskillz/python-discord-webhook) work unchanged.
- **Secure by default:**
    - Per-client path tokens.
    - Destination URLs are never echoed back to callers.
    - Discord `@everyone` / `@here` mentions are stripped.
- **Abuse protection.** Per-IP and per-token rate limits, duplicate-flood detection, brute-force detection and auto-ban. Limits can be shared through Redis, and a fail2ban integration is included.
- **Runs anywhere.** Flask (self-hosted), Docker, systemd, Azure Functions and AWS Lambda all use the same core.
- **One CLI.** `wd` handles serve, token, config, systemd, deploy, build, url, logs and destroy.
- **TOML config** with `${ENV_VAR}` secrets. Legacy `webhooks.txt` keeps working.

## Where to go next

| I want to... | Read |
|---|---|
| Try it locally in 2 minutes | [Getting started](getting-started.md) |
| Configure destinations, routes, tokens | [Configuration](configuration.md) |
| Route by path or payload | [Routing](routing.md) |
| Lock it down / recover from abuse | [Security & abuse protection](security.md) |
| Run it on my server | [Self-hosted deployment](deployment/self-hosted.md) |
| Run it serverless | [Serverless deployment](deployment/serverless.md) |
| Choose between `wd deploy` and Bicep/SAM | [CLI vs IaC](deployment/cli-vs-iac.md) |
| Look up a command | [CLI reference](cli.md) |
| Understand the code | [Architecture](architecture.md) |

Background notes in Traditional Chinese are in the [Notes (繁中)](zh-TW/index.md) section.
