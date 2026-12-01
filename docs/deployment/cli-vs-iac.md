# `wd deploy` vs IaC (Bicep / SAM)

Both approaches deploy the same thing. They differ in **who remembers what the infrastructure should look like**.

| | `wd deploy …` (wraps `az` / `aws`) | IaC: Bicep / SAM |
|---|---|---|
| Style | Imperative: "run these commands in order" | Declarative: "the infra should look like this" |
| Idempotency | Hand-written existence checks (handled by `wd`) | Built in (ARM / CloudFormation diff) |
| Drift (manual portal edits) | Goes unnoticed | Reverted on the next deploy; preview with what-if / change sets |
| State | `.wd/*.json` (names only) | ARM deployment history / CloudFormation stack |
| Teardown | `wd destroy` deletes resources one by one | `az group delete` / `sam delete` removes the whole stack |
| Learning curve | Low, and every command is visible with `--dry-run` | Learn Bicep / CloudFormation |
| CI/CD | Possible; you handle errors and retries | First-class (`azure/arm-deploy`, `sam deploy --no-confirm-changeset`) |
| Code upload | Built in | Bicep: infra only (pair with `wd deploy azure --skip-infra`). SAM uploads the zip. |
| Best for | Personal projects, quick experiments | Teams, multiple environments, reviewed infra changes |

Suggested path: run `wd deploy … --dry-run` to see exactly what happens, then move to IaC if this becomes long-lived infrastructure.

## Azure: Bicep

[`deploy/azure/main.bicep`](https://github.com/daviddwlee84/Webhook-Distributor/blob/main/deploy/azure/main.bicep) creates:

- Storage with a deployment container.
- Log Analytics and Application Insights.
- A Flex Consumption plan. `maximumInstanceCount` defaults to 10 as a cost cap.
- The Function App on Python 3.13, with `WD_CONFIG` and the extra settings.

```bash
RG=wd-rg; NAME=my-wd
az group create -n $RG -l japaneast

PARAMS=(appName=$NAME wdConfig="$(cat webhook-distributor.toml)"
        extraSettings="{\"WD_TOKEN_NAS\":\"$WD_TOKEN_NAS\",\"DISCORD_ALERTS_URL\":\"$DISCORD_ALERTS_URL\"}")

az deployment group what-if -g $RG -f deploy/azure/main.bicep -p "${PARAMS[@]}"   # preview
az deployment group create  -g $RG -f deploy/azure/main.bicep -p "${PARAMS[@]}"

uv run wd deploy azure --name $NAME --resource-group $RG --skip-infra   # upload code only
```

!!! tip "Production hardening"
    Store secrets in Key Vault and use `@Microsoft.KeyVault(SecretUri=...)` references. Use managed identity for storage instead of a connection string. The template keeps things simple.

## AWS: SAM

[`deploy/aws/template.yaml`](https://github.com/daviddwlee84/Webhook-Distributor/blob/main/deploy/aws/template.yaml) creates:

- The Lambda function (arm64, python3.13).
- A Function URL with `AuthType: NONE`. SAM adds the resource policy automatically.
- A log group with 14-day retention.
- Reserved concurrency.

```bash
uv run wd build aws                  # -> build/aws-lambda.zip
cd deploy/aws
sam deploy --guided \
  --parameter-overrides "WdConfig=$(cat ../../webhook-distributor.toml)" ReservedConcurrency=5
sam delete                           # remove the stack
```

Keep secrets in SSM Parameter Store or Secrets Manager. Reference them in `Environment.Variables` with `{{resolve:ssm:...}}`, and write them as `${VAR}` in the TOML as usual.

!!! warning "Not yet validated with real tooling"
    These templates were written without access to `az`, `sam` or `cfn-lint`. Run `az bicep build -f deploy/azure/main.bicep` and `sam validate --lint` before the first deployment.
