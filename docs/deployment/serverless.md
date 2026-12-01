# Serverless deployment

The core is framework-agnostic, so Azure Functions and AWS Lambda run exactly the same logic as `wd serve`. Configuration is passed through environment variables:

- `WD_CONFIG` holds the whole TOML file.
- Every `${VAR}` it references is set as its own app setting or environment variable. `wd config push-*` uploads them for you, reading their values from your local shell.

## Which platform?

| | Azure Functions (Flex Consumption) | AWS Lambda + Function URL | Self-hosted |
|---|---|---|---|
| Cost | Free grant, then pay per use | Free tier (1M requests/month), then pay per use | Your machine |
| Cold start | Yes | Yes (a few hundred ms) | No |
| Abuse counters | Per instance (use Redis) | Per instance (use Redis) | Single process |
| Firewall ban | Front Door / APIM | CloudFront + WAF | fail2ban |
| Cost cap | `maximumInstanceCount` | Reserved concurrency | n/a |

## Azure Functions

Prerequisite: `az login`.

```bash
cp webhook-distributor.toml.example webhook-distributor.toml   # edit
export WD_TOKEN_NAS=$(uv run wd token) DISCORD_ALERTS_URL=... DISCORD_OPS_URL=...

uv run wd deploy azure --name my-wd --resource-group wd-rg --location japaneast \
    --config webhook-distributor.toml --dry-run     # preview every az command
uv run wd deploy azure --name my-wd --resource-group wd-rg --location japaneast \
    --config webhook-distributor.toml
```

What it does:

1. `az group create`
2. `az storage account create`
3. `az functionapp create --flexconsumption-location` (Python 3.13)
4. `az functionapp config appsettings set` (WD_CONFIG + secrets, via a temp file so secrets don't show up in the process list)
5. `az functionapp deployment source config-zip --build-remote true`

The function uses the v2 programming model with a catch-all route and `routePrefix: ""`, so URLs look like `https://my-wd.azurewebsites.net/hook/<token>/alerts`.

```bash
uv run wd url azure
uv run wd config push-azure                 # after editing the TOML
uv run wd logs azure --minutes 60           # Application Insights traces
uv run wd destroy azure --yes [--delete-resource-group]
```

The app name and resource group are saved in `.wd/azure.json`, so later commands don't need them.

## AWS Lambda

Prerequisite: `aws configure` or `aws sso login`.

```bash
uv run wd deploy aws --name my-wd --region ap-northeast-1 \
    --config webhook-distributor.toml --reserved-concurrency 5
```

What it does:

1. Creates an IAM role with only `AWSLambdaBasicExecutionRole`.
2. Vendors the dependencies for Lambda (arm64 by default) with `uv pip install --python-platform`.
3. Runs `create-function` or `update-function-code` (python3.13).
4. Sets the environment variables (`WD_CONFIG` + secrets).
5. Creates a Function URL with `--auth-type NONE` and adds the public-invoke resource policy.

```bash
uv run wd url aws
uv run wd config push-aws
uv run wd logs aws --follow
uv run wd destroy aws --yes
```

!!! warning "4 KB environment limit"
    Lambda caps all environment variables at 4 KB in total. If your config plus secrets is larger, bundle the TOML and set `WD_CONFIG_PATH`, or resolve the secrets from SSM.

!!! note "Function URL permissions"
    Since October 2025, new Function URLs need both `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction` (scoped with `lambda:InvokedViaFunctionUrl`). `wd deploy aws` adds both. If the URL returns `403`, check the function's resource-based policy.

## Declarative alternative

Prefer infrastructure as code? See [CLI vs IaC](cli-vs-iac.md) for the Bicep and SAM templates.

## Testing locally

```bash
# Call the Lambda handler directly
WD_CONFIG="$(cat webhook-distributor.toml)" uv run python -c "
from webhook_distributor.adapters.aws_lambda import handler
print(handler({'rawPath': '/healthz', 'requestContext': {'http': {'method': 'GET', 'sourceIp': '1.1.1.1'}}}))"

# Azure Functions Core Tools
uv run wd build azure && cd build/azure-functionapp && func start
```
