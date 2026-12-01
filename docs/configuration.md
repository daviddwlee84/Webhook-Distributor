# Configuration

Webhook Distributor reads a single TOML file. A fully commented example is in [`webhook-distributor.toml.example`](https://github.com/daviddwlee84/Webhook-Distributor/blob/main/webhook-distributor.toml.example).

## Where the config comes from

The first source found wins:

1. `--webhooks URL ...` on the command line. This is legacy mode: one `default` route and no auth.
2. `--config FILE`
3. The `WD_CONFIG` environment variable, holding the whole TOML inline. Serverless deployments use this.
4. The `WD_CONFIG_PATH` environment variable, holding a path to a TOML file.
5. `./webhook-distributor.toml`
6. `./webhooks.txt`, the legacy format with one URL per line.

Sources 1 and 6 run in **legacy mode**, which matches v0.1 behaviour:

- No auth.
- Any path is accepted.
- No mention sanitizing.
- Rate limit only, with no duplicate detection and no auto-ban.

See [Upgrading](upgrading.md).

## Secrets: `${VAR}`

Any string value can reference an environment variable:

```toml
[destinations]
alerts = "${DISCORD_ALERTS_URL}"
```

If a referenced variable is missing, loading fails with a clear error. The only exception is an auth token that resolves to an empty string: it is skipped. Keep Discord URLs and tokens out of the file and out of git.

## `[server]`

Applies to self-hosted mode only.

| Key | Default | |
|---|---|---|
| `host` | `"127.0.0.1"` | Overridden by `--host`. Loopback by default; set `"0.0.0.0"` to accept remote clients. |
| `port` | `3128` | Overridden by `--port` |
| `log_file` | `"webhook-distributor.log"` | `""` disables file logging; rotates at 10 MB, keeps 7 days |

## `[auth]`

```toml
[auth]
tokens = { nas = "${WD_TOKEN_NAS}", ci = "${WD_TOKEN_CI}" }
```

- Each named token can call `/hook/<token>[/<route>]`, or send the token in a header: `Authorization: Bearer <token>` or `X-Auth-Token: <token>` with `POST /` or `POST /<route>`. Logs show the **name**, never the token itself.
- Tokens must be at least 16 characters and must not contain `/`. Generate them with `wd token`.
- A bare list also works (`tokens = ["..."]`). Names are then generated as `token1`, `token2`, and so on.
- If there are no tokens, auth is **off**: `POST /` and `POST /<route>` are accepted, and a warning is logged at startup.

## `[destinations]`

```toml
[destinations]
alerts = "https://discord.com/api/webhooks/..."            # short form
ops    = { url = "${DISCORD_OPS_URL}", timeout = 10 }       # table form
custom = { url = "https://example.com/hook", headers = { "X-Api-Key" = "${KEY}" }, sanitize_mentions = false }
```

| Key | Default | |
|---|---|---|
| `url` | required | `http://` or `https://` |
| `timeout` | `10` | Seconds |
| `headers` | `{}` | Added to every forwarded request |
| `sanitize_mentions` | `true` | Forces Discord `allowed_mentions = {"parse": []}`. Set `false` for non-Discord targets that need the payload untouched. |

Destination names may contain letters, digits, `_`, `.` and `-`.

## `[routes]`

```toml
[routes]
default = ["alerts", "ops"]
alerts  = ["alerts"]
```

Each route lists destination names. If you leave out `default`, it is set to **all** destinations. See [Routing](routing.md).

## `[[rules]]`

Optional payload-based routing. See [Routing](routing.md#payload-rules).

## `[abuse]`

Rate limits, duplicate detection and auto-ban. See [Security](security.md#abuse-guard) for every key. `ban_after = 0` disables auto-ban.

## Validate and inspect

```bash
uv run wd config validate                      # resolves ${VARS}; exit 1 on error
uv run wd config show                          # resolved config with secrets masked
uv run wd config migrate --output new.toml     # webhooks.txt -> TOML
```
