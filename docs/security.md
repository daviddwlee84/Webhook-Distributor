# Security & abuse protection

## Incident response

v0.1 had two problems that together let anyone use your Discord webhooks:

1. **No authentication.** Anyone who could reach the port could post through the proxy.
2. **Leaking destination URLs.** Responses contained `{full_destination_url: status}`. A single request revealed every Discord webhook **id and token**, which attackers could then call **directly**, bypassing the proxy.

If an old instance was exposed (for example, you saw *"hacked by …"* spam with `@everyone`):

| Step | Why |
|---|---|
| 1. **Delete and recreate the Discord webhooks** (Channel settings → Integrations → Webhooks) | The old URLs may be in an attacker's hands. Nothing on the proxy side can stop direct calls to Discord. Discord cannot rotate a webhook token, only recreate the webhook. |
| 2. Upgrade and set `[auth].tokens` | Blocks anonymous requests through the proxy. |
| 3. Keep the new URLs in environment variables (`${DISCORD_..._URL}`) | They stay out of the repo, config dumps and logs. |

After that, rotating a leaked **proxy** token is cheap: run `wd token`, update the config, restart (or `wd config push-azure` / `push-aws`). You don't need to touch Discord.

## Path-token authentication

```text
POST https://<host>/hook/<token>[/<route>]
```

- The secret lives in the URL, just like Discord's own webhooks, so any URL-only client works.
- Clients that can set headers can use `Authorization: Bearer <token>` or `X-Auth-Token: <token>` with `POST /` or `POST /<route>`. This keeps the token out of URLs and out of proxy access logs.
- Use one named token per client so you can revoke one without affecting the others.
- Tokens are compared in constant time (`hmac.compare_digest`), and every configured token is checked.
- Tokens never appear in logs. The Werkzeug access log, which prints paths, is disabled.
- With no tokens configured, auth is off and a startup warning is logged.

## Don't expose it more than you need

`wd serve` binds to `127.0.0.1` by default. Listening on all interfaces is an explicit choice (`--host 0.0.0.0`). Docker and systemd installs pass the host explicitly. Depending on who needs to reach the relay:

| Option | When |
|---|---|
| Keep it on loopback, or publish Docker as `127.0.0.1:3128:3128` | Clients run on the same host |
| Reverse proxy (nginx / Caddy) with TLS in front, app on `127.0.0.1` | You want TLS, access logs and IP allowlists at the edge. Set `[abuse].trust_forwarded_for = true`. |
| Private overlay (Tailscale / WireGuard) | Only your own machines need access; the port is never public |
| Serverless ([Azure / AWS](deployment/serverless.md)) or an edge worker | Clients sit in a restricted network and need one reliable outbound endpoint with platform TLS |

In-app tokens are the minimum. Network-level isolation is the strongest option when only trusted machines need access.

## Mention sanitizing

`sanitize_mentions = true` is the default for every destination. It forces Discord's `allowed_mentions` to `{"parse": []}`. Even someone holding a valid token **cannot ping `@everyone`, `@here`, roles or users** through the proxy.

| Body type | Handling |
|---|---|
| `application/json` | `allowed_mentions` is overwritten |
| `multipart/form-data` (attachments) | The `payload_json` part is rewritten. Plain `content` / `username` fields get a zero-width space after `@everyone` / `@here`. File parts are untouched. |

Turn it off for non-Discord destinations that need byte-for-byte payloads.

## Abuse guard

Built on [`limits`](https://github.com/alisaifee/limits), the engine behind Flask-Limiter. The same code runs on Flask, Azure and Lambda.

```toml
[abuse]
enabled = true
storage_uri = "memory://"      # "redis://host:6379/0" to share across instances
per_ip = "60/minute"
per_token = "120/minute"
duplicate = "5/minute"
auth_failures = "10/hour"
ban_after = 3
ban_window = "1/hour"
ban_seconds = 3600
trust_forwarded_for = false
allowlist = ["127.0.0.1"]
```

| Key | Checks | Over limit |
|---|---|---|
| `per_ip` | All requests from an IP (before auth) | `429` + violation |
| `per_token` | Requests per token name | `429` + violation |
| `duplicate` | Identical body (SHA-256) from the same IP | `429` + violation |
| `auth_failures` | Wrong or missing tokens from an IP | violation |
| `ban_after` within `ban_window` | The N-th violation in the window | IP banned for `ban_seconds` (`403`) |

Set a limit to `""` to disable it. `ban_after = 0` disables auto-ban while keeping the limits. Rates use the `limits` syntax: `10/second`, `5/minute`, `100/hour`, `1000/day`.

### Client IP and proxies

By default the socket address is used. Behind **exactly one** reverse proxy (nginx, Caddy, a Cloudflare tunnel), set `trust_forwarded_for = true`. The **right-most** `X-Forwarded-For` entry is used, because the left-most one is controlled by the client and trivially spoofed. On Azure Functions the adapter always reads the client IP from the platform's `X-Forwarded-For`.

### Escalate to the firewall with fail2ban

Each violation logs a line like:

```text
WARNING | webhook_distributor.abuse:_violation - ABUSE ip=203.0.113.7 reason=duplicate
```

A filter and a jail are included:

```bash
sudo cp deploy/fail2ban/webhook-distributor.conf /etc/fail2ban/filter.d/
cat deploy/fail2ban/jail.local.example     # review, then append to /etc/fail2ban/jail.local
sudo systemctl reload fail2ban
sudo fail2ban-client status webhook-distributor
```

The in-app ban still costs a Python request per hit. fail2ban drops the traffic at the firewall.

### Serverless caveats

- `memory://` counters are **per instance**. Serverless platforms scale out and recycle instances, so in-memory limits are best effort. Use Redis (Azure Cache for Redis, ElastiCache, Upstash) for reliable limits and bans.
- **Cap cost before you cap rate:**
    - AWS: `wd deploy aws --reserved-concurrency 5`, or the SAM `ReservedConcurrency` parameter.
    - Azure: `maximumInstanceCount` in `main.bicep`.
- Platform firewalls:
    - AWS WAF needs CloudFront in front of the Function URL.
    - Azure: Front Door WAF or API Management.

## Other hardening

- Only `Content-Type`, `User-Agent` and `Accept` are forwarded. v0.1 forwarded everything, cookies included.
- Only `POST` is forwarded. A Discord `GET` on a webhook returns its details, so `GET` is no longer proxied. `GET /healthz` is the health check.
- When Discord returns `429` with `Retry-After` of 5 seconds or less, the request is retried once.
- Self-hosted request bodies are capped at 26 MiB (Discord's attachment limit is 25 MiB).
