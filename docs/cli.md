# CLI reference

Everything goes through `wd` (`uv run wd ...` or `python -m webhook_distributor ...`). Add `--help` to any command for full options.

| Command | Description |
|---|---|
| `wd serve` | Run the HTTP server |
| `wd token` | Print a new random URL-safe token |
| `wd config validate` | Load the config with secrets resolved; exit 1 on error |
| `wd config show` | Print the resolved config with secrets masked |
| `wd config migrate` | Convert `webhooks.txt` to TOML |
| `wd config push-azure` / `push-aws` | Upload `WD_CONFIG` plus referenced `${VAR}` secrets |
| `wd systemd install` | Install and start the user service |
| `wd systemd uninstall\|status\|start\|stop\|restart\|logs` | Manage it |
| `wd deploy azure` / `aws` | Provision and publish a serverless deployment |
| `wd build azure` / `aws` | Build the deployment zip only (for Bicep/SAM flows) |
| `wd url azure\|aws` | Print the base URL |
| `wd logs azure\|aws` | Recent logs (Application Insights / CloudWatch) |
| `wd destroy azure\|aws --yes` | Delete the deployment |

## Common options

- `--config FILE`: a TOML config. Without it, the [lookup order](configuration.md#where-the-config-comes-from) applies.
- `--dry-run`: on systemd, deploy, push, url, logs and destroy. Prints the exact commands without running them, with secrets masked as `***`.

## `wd serve`

```text
--config FILE        TOML config
--host HOST          override [server].host
--port PORT          override [server].port
--webhooks URL ...   legacy: destination URLs (one default route, no auth)
--webhooks-file F    legacy file used when no TOML is found (default webhooks.txt)
--log-file F         override [server].log_file ('' disables)
```

For backwards compatibility, anything that is not a subcommand is treated as `serve` arguments, so `python app.py --port 8080` keeps working.

## `wd deploy azure`

```text
--name NAME  --resource-group RG  --location REGION  [--storage ACCOUNT]
--config FILE         also push WD_CONFIG
--python-version 3.13
--skip-infra          only upload code (infra created by Bicep)
```

## `wd deploy aws`

```text
--name NAME  --region REGION
--config FILE              also push WD_CONFIG
--python-version 3.13      --arch arm64|x86_64
--memory 256               --timeout 30
--reserved-concurrency N   cap concurrent executions
```

Deployment names are remembered in `.wd/azure.json` and `.wd/aws.json` (git-ignored), so later `url`, `logs`, `push` and `destroy` calls don't need them.
