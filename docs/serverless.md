# Serverless Deployment（Azure Functions / AWS Lambda）

Core 邏輯（`webhook_distributor/core.py`）不依賴任何 framework，三種部署共用同一份：

```
             ┌──────────── webhook_distributor.core.Distributor ────────────┐
             │  auth (path token) → abuse guard → router → dispatcher        │
             └──────────────────────────────────────────────────────────────┘
                 ▲                        ▲                          ▲
     adapters/flask_app.py     adapters/azure.py           adapters/aws_lambda.py
     (wd serve/Docker/systemd)  (Functions v2 model)       (Function URL, payload v2)
```

Config 在 serverless 透過環境變數提供：

- `WD_CONFIG`：整份 TOML（inline）
- TOML 中的 `${VAR}` → 同樣以 app setting / env var 提供（`wd config push-*` 會自動把引用到的變數一起上傳）

## 選哪個？

| | Azure Functions (Flex Consumption) | AWS Lambda + Function URL | Self-hosted (`wd serve`) |
|---|---|---|---|
| 費用 | 免費額度 + 按量 | 免費額度（1M req/月）+ 按量 | 自己的機器 |
| Cold start | 有（可設 always-ready） | 有（約數百 ms） | 無 |
| Abuse state | per-instance（建議 redis） | per-instance（建議 redis） | 單 process，`memory://` 即可 |
| OS 層 ban | ✗（用 Front Door/APIM） | ✗（用 CloudFront+WAF） | ✓ fail2ban |
| 境外出口（GFW 情境） | 選境外 region | 選境外 region | 部署在境外機器 |

## 路線 A：`wd` CLI（imperative，包 az / aws）

需求：已安裝並登入 `az` 或 `aws` CLI。所有指令都支援 `--dry-run`，可以先預覽實際會跑的 az/aws 指令。

### Azure

```bash
az login
cp webhook-distributor.toml.example webhook-distributor.toml   # 編輯
export WD_TOKEN_NAS=$(uv run wd token)
export DISCORD_ALERTS_URL=... DISCORD_OPS_URL=...

uv run wd deploy azure --name my-wd --resource-group wd-rg --location japaneast \
    --config webhook-distributor.toml --dry-run      # 先預覽
uv run wd deploy azure --name my-wd --resource-group wd-rg --location japaneast \
    --config webhook-distributor.toml

uv run wd url azure                 # https://my-wd.azurewebsites.net
uv run wd config push-azure         # 改 config 後重新上傳（name/rg 記在 .wd/azure.json）
uv run wd logs azure --minutes 60   # Application Insights traces
uv run wd destroy azure --yes       # 刪 function app + storage + app insights
```

`wd deploy azure` 做的事：`az group create` → `az storage account create` → `az functionapp create --flexconsumption-location` → `appsettings set`（WD_CONFIG + secrets）→ `config-zip --build-remote`。

### AWS

```bash
aws configure   # 或 aws sso login
uv run wd deploy aws --name my-wd --region ap-northeast-1 \
    --config webhook-distributor.toml --reserved-concurrency 5

uv run wd url aws
uv run wd config push-aws
uv run wd logs aws --follow
uv run wd destroy aws --yes
```

`wd deploy aws` 做的事：建立 IAM role（只有 `AWSLambdaBasicExecutionRole`）→ 用 `uv pip install --python-platform aarch64-manylinux2014` vendor 依賴 → `create-function`/`update-function-code` → `update-function-configuration`（env）→ `create-function-url-config --auth-type NONE` + resource policy。

> Lambda 環境變數總共上限 4 KB。Config 太大時改把 TOML 放在 Lambda bundle / S3 並設 `WD_CONFIG_PATH`。

## 路線 B：IaC（declarative）

見 [deploy-cli-vs-iac.md](deploy-cli-vs-iac.md)。

- Azure：`deploy/azure/main.bicep` 負責 infra，`wd deploy azure --skip-infra` 只上傳 code。
- AWS：`wd build aws` 產生 `build/aws-lambda.zip`，`deploy/aws/template.yaml`（SAM）負責其餘一切。

## 本機測試

```bash
# Lambda handler（不用 SAM）
WD_CONFIG="$(cat webhook-distributor.toml)" uv run python -c "
from webhook_distributor.adapters.aws_lambda import handler
print(handler({'rawPath': '/healthz', 'requestContext': {'http': {'method': 'GET', 'sourceIp': '1.1.1.1'}}}))"

# Azure Functions Core Tools
uv run wd build azure && cd build/azure-functionapp && func start
```

## Client 端

```python
from discord_webhook import DiscordWebhook
DiscordWebhook(url="https://my-wd.azurewebsites.net/hook/<token>/alerts", content="hi").execute()
```
