# Routing

A route is a named list of destinations. Each request goes to exactly one route.

```mermaid
flowchart TD
    A["POST /hook/&lt;token&gt;/..."] --> B{"Route in URL path?"}
    B -->|"yes: /hook/&lt;token&gt;/alerts"| C{"Route exists?"}
    C -->|yes| R1["Use that route"]
    C -->|no| E["404 unknown route"]
    B -->|"no: /hook/&lt;token&gt;"| D{"A [[rules]] entry matches the payload?"}
    D -->|"first match"| R2["Use the rule's route"]
    D -->|none| R3["Use the default route"]
```

*Text version:* a route named in the URL path always wins, and an unknown name returns 404. Without a path route, the first matching payload rule decides. If nothing matches, the request goes to `default`.

## Path routes (recommended)

```text
POST /hook/<token>            -> rules, then default
POST /hook/<token>/<route>    -> that route
```

This is the most compatible option. Clients that can only change the target URL, such as `python-discord-webhook`, an IoT device or a SaaS webhook setting, can still pick a route.

```python
DiscordWebhook(url=f"{BASE}/hook/{TOKEN}/alerts", content="disk 95%").execute()
```

## Payload rules

Rules are checked in order, and the first match wins. They only apply when the URL path does **not** name a route.

```toml
[[rules]]
route = "alerts"
match = { username = "risk-bot" }                       # exact equality

[[rules]]
route = "ops"
match_regex = { "embeds.0.title" = "^\\[OPS\\]" }        # regex search

[[rules]]
route = "alerts"
match = { username = "nas" }
match_regex = { content = "(?i)fail|error" }            # all conditions must hold
```

- Keys are **dotted JSON paths**. `embeds.0.title` means `payload["embeds"][0]["title"]`.
- `match` compares values for equality. `match_regex` runs `re.search` against the string form of the value.
- Both JSON bodies and Discord multipart bodies (the `payload_json` part used when uploading files) are supported.
- The payload is forwarded unchanged. Routing never strips fields, so you can route on real Discord fields such as `username`, `content` or `embeds` without adding custom keys.

!!! tip "Why not a custom `_route` field?"
    Discord rejects or ignores unknown fields, and generic clients cannot add them easily. Path routes and rules on standard fields avoid both problems.

## Legacy (no auth)

If `[auth].tokens` is empty, the path works like v0.1, where it was ignored:

```text
POST /<route>              -> that route (if a route with that name exists)
POST /<anything else>      -> payload rules, then default
```

This includes Discord-style paths such as `/api/webhooks/<id>/<token>`, so clients that only swapped the hostname keep working. See [Upgrading](upgrading.md).
