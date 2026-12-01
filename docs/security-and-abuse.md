# Security & Abuse Protection（安全與防濫用）

## TL;DR — 被 hack 之後該做什麼

舊版（v0.1）有兩個問題，組合起來就是「誰都能用你的 Discord webhook 發訊息」：

1. **沒有 auth**：任何能連到 port 的人都能透過 proxy 發訊息。
2. **Response 外洩 webhook URL**：舊版回傳 `{完整 Discord URL: status}`，只要打一次 proxy 就能拿到所有 Discord webhook 的 **id + token**，之後可以 **繞過 proxy 直接打 Discord**。

所以處理順序：

| 步驟 | 為什麼 |
|---|---|
| 1. **在 Discord 刪除並重建 webhook**（頻道設定 → 整合 → Webhooks） | 舊 URL 可能已外洩，proxy 端的任何設定都擋不住「直接打 Discord」。Discord webhook 不能 regenerate token，只能重建（約 30 秒）。 |
| 2. 升級到 v0.2，設定 `[auth].tokens` | 擋住透過 proxy 的匿名請求。 |
| 3. 新 URL 放進環境變數（`${DISCORD_..._URL}`），不要放進 repo | 避免再外洩。 |

之後如果 **proxy token** 外洩，只要 `wd token` 產生一個新的、更新 config、重啟（或 `wd config push-*`）即可，**不需要再動 Discord**，這就是 path token 的價值。

## Path token auth

```
POST https://<host>/hook/<token>            # rules → default route
POST https://<host>/hook/<token>/<route>    # 指定 route
```

- 和 Discord 一樣把 secret 放在 URL，因此 `python-discord-webhook` 等只能改 URL 的 client 完全相容。
- 每個 client 一個具名 token（`tokens = { nas = "...", ci = "..." }`），可以個別撤銷，log 會記錄 `token=<name>`（不會記錄 token 本身）。
- Token 比對用 `hmac.compare_digest`（constant time），最短 16 字元。
- Werkzeug access log 已關閉（它會把含 token 的 path 印出來）。
- 若 `[auth].tokens` 為空 → 退回舊行為（無 auth），啟動時會 WARNING。

## Mention sanitizing（`sanitize_mentions`，預設開啟）

就算 token 外洩，攻擊者也 **無法 `@everyone` / `@here` / tag role**：proxy 會強制把 Discord payload 的 `allowed_mentions` 設成 `{"parse": []}`。

- `application/json`：直接改寫。
- `multipart/form-data`（帶附件，`python-discord-webhook` 上傳檔案時會用）：改寫 `payload_json` part；`content` / `username` 純表單欄位則在 `@` 後插入 zero-width space。
- 非 Discord destination 可以設 `sanitize_mentions = false` 保持 payload 原樣。

## Abuse guard（`[abuse]`）

用 [`limits`](https://github.com/alisaifee/limits)（Flask-Limiter 的底層 library，framework-agnostic），Flask / Azure / Lambda 共用同一套。

| 設定 | 預設 | 意義 |
|---|---|---|
| `per_ip` | `60/minute` | 單一 IP 所有請求（auth 前檢查） |
| `per_token` | `120/minute` | 單一 token |
| `duplicate` | `5/minute` | 同 IP 送完全相同 body（sha256） |
| `auth_failures` | `10/hour` | 同 IP 錯誤/缺少 token（防 brute force） |
| `ban_after` / `ban_window` | `3` / `1/hour` | window 內第 N 次違規 → ban |
| `ban_seconds` | `3600` | ban 期間回 403 |
| `storage_uri` | `memory://` | `redis://...` 讓多 instance 共享計數與 ban |
| `trust_forwarded_for` | `false` | 在 **剛好一層** reverse proxy 後面才開；取 X-Forwarded-For **最右邊** 的 IP（最左邊可被偽造） |
| `allowlist` | `[]` | 永不限制的 IP |

超限回 `429`，被 ban 回 `403`。每次違規 log 一行 `ABUSE ip=<ip> reason=<reason>`。

### Self-hosted：串 fail2ban（OS 層 ban）

```bash
sudo cp deploy/fail2ban/webhook-distributor.conf /etc/fail2ban/filter.d/
sudo tee -a /etc/fail2ban/jail.local < deploy/fail2ban/jail.local.example   # 先檢查內容
sudo systemctl reload fail2ban
sudo fail2ban-client status webhook-distributor
```

In-app ban 只回 403（請求還是會進到 Python）；fail2ban 直接在 firewall 擋，適合長時間 / 大量攻擊。

### Serverless 注意事項

- `memory://` 是 **per-instance**：Lambda / Azure 會 scale out，冷啟動也會清空，所以 in-memory 限制只算 best effort。需要可靠的話用 `redis://`（例如 Azure Cache for Redis、ElastiCache、Upstash）。
- **成本上限**比 rate limit 更重要：
  - AWS：`wd deploy aws --reserved-concurrency 5`（或 SAM `ReservedConcurrency`）限制同時執行數。
  - Azure Flex Consumption：Bicep `maximumInstanceCount`（或 `az functionapp scale config set --maximum-instance-count`）。
- 平台級防護（需要時）：AWS WAF（需放在 CloudFront 前面，Function URL 不能直接掛 WAF）、Azure Front Door WAF / API Management。

## Response 不再外洩 URL

```json
{"route": "alerts", "results": {"alerts": 204, "ops": 502}}
```

只回 destination **名稱**。Overall status：全部成功 `200`、部分失敗 `207`、全部失敗 `502`。

## 其他

- 只轉發 `Content-Type` / `User-Agent` / `Accept` header（舊版會轉發所有 header，包括 cookie）。
- 只接受 `POST`；`GET /healthz` 作為 health check。舊版會把 `GET` 轉發給 Discord，而 Discord 的 `GET webhook` 會回傳 webhook 資訊。
- Discord 回 `429` 且 `Retry-After ≤ 5s` 時會重試一次。
