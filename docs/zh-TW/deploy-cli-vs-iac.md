# `wd` CLI vs IaC（Bicep / SAM）

兩條路線部署出來的東西相同，差別在 **誰負責記住 infra 長什麼樣子**。

| | `wd deploy …`（包 az / aws CLI） | IaC：Bicep / SAM |
|---|---|---|
| 風格 | Imperative：「依序執行這些指令」 | Declarative：「infra 應該長這樣」 |
| Idempotency | 自己寫 `show`/`get` 判斷存在與否（`wd` 已處理） | 平台處理（ARM / CloudFormation diff） |
| Drift（手動在 portal 改設定） | 不會發現 | 下次 deploy 會被拉回 template 狀態；可用 what-if / change set 預覽 |
| State | `.wd/*.json` 只記名字 | ARM deployment history / CloudFormation stack |
| 刪除 | `wd destroy` 逐一刪除 | `az group delete` / `sam delete`，整個 stack 一起刪 |
| 改一個設定 | 改 CLI flag 或用 az/aws 單獨指令 | 改 template 再 deploy |
| 學習曲線 | 低，看得到每個 az/aws 指令（`--dry-run`） | 要學 Bicep / CloudFormation 語法 |
| CI/CD | 可行，但要自己處理錯誤和重試 | 原生支援（GitHub Actions `azure/arm-deploy`、`aws-actions/...`、`sam deploy --no-confirm-changeset`） |
| Code 上傳 | 內建 | Bicep 不管 code（另外用 `wd deploy azure --skip-infra`）；SAM 會上傳 zip |
| 適合 | 個人專案、快速試、一次性 | 團隊、多環境（dev/prod）、需要 review infra 變更 |

建議：先用 `wd deploy … --dry-run` 看懂實際做了什麼，正式長期使用再換 IaC。

## Azure：Bicep

```bash
RG=wd-rg; NAME=my-wd
az group create -n $RG -l japaneast

# what-if 預覽變更（IaC 才有的能力）
az deployment group what-if -g $RG -f deploy/azure/main.bicep \
  -p appName=$NAME wdConfig="$(cat webhook-distributor.toml)" \
     extraSettings="{\"WD_TOKEN_NAS\":\"$WD_TOKEN_NAS\",\"DISCORD_ALERTS_URL\":\"$DISCORD_ALERTS_URL\"}"

az deployment group create -g $RG -f deploy/azure/main.bicep \
  -p appName=$NAME wdConfig="$(cat webhook-distributor.toml)" \
     extraSettings="{\"WD_TOKEN_NAS\":\"$WD_TOKEN_NAS\",\"DISCORD_ALERTS_URL\":\"$DISCORD_ALERTS_URL\"}"

# Bicep 只管 infra；上傳 code：
uv run wd deploy azure --name $NAME --resource-group $RG --skip-infra
```

`main.bicep` 建立：Storage（含 deployment container）、Log Analytics + Application Insights、Flex Consumption plan（`maximumInstanceCount` 預設 10 作為成本上限）、Function App（Python 3.13，App Settings 含 `WD_CONFIG`）。

> Production 建議把 secrets 放 Key Vault，app setting 改成 `@Microsoft.KeyVault(SecretUri=...)` reference，並改用 managed identity 存取 storage（目前 template 為求簡單使用 connection string）。

## AWS：SAM

```bash
uv run wd build aws                  # -> build/aws-lambda.zip
cd deploy/aws
sam deploy --guided \
  --parameter-overrides "WdConfig=$(cat ../../webhook-distributor.toml)" ReservedConcurrency=5
# 之後：sam deploy（設定存在 samconfig.toml）
sam delete                           # 移除整個 stack
```

`template.yaml` 建立：Lambda（arm64, python3.13）+ Function URL（`AuthType: NONE`，SAM 自動加 resource policy）+ log group（保留 14 天）+ reserved concurrency。

Secrets：建議放 SSM Parameter Store / Secrets Manager，在 template 的 `Environment.Variables` 用 `{{resolve:ssm:...}}` 引用，TOML 中照常寫 `${DISCORD_ALERTS_URL}`。

> ⚠️ 這兩份 template 在開發環境中沒有 `az` / `sam` / `cfn-lint` 可驗證，第一次使用請先 `az bicep build -f deploy/azure/main.bicep`、`sam validate --lint`。
