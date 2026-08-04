# concert-notifier — 演唱會清票通知服務(MVP)

透過 **Discord Bot 或 LINE 官方帳號** 訂閱 tixCraft 售票頁,系統定時輪詢,
偵測到「售完 → 可購買」(清票)時立即推播通知。

## 功能

- Discord slash commands:`/subscribe <url>`、`/list`、`/unsubscribe <編號或url>`
- LINE 文字指令:`訂閱 <網址>`、`清單`、`取消 <編號>`
- 監控迴圈:輪詢 active 售票頁(間隔含 ±20% 抖動)、diff 狀態、冷卻去重後推播
- 通知通道:Discord DM 與 LINE push message

## 本機開發

需求:Python 3.12+、[uv](https://docs.astral.sh/uv/)

```bash
uv sync                 # 建立虛擬環境並安裝相依
cp .env.example .env    # 填入 token(見下方環境變數說明)

uv run ruff check .     # lint
uv run pytest           # 測試

# 各元件啟動(三個獨立 process,共用 SQLite)
uv run python -m notifier.channels.discord_bot.main          # Discord bot
uv run uvicorn notifier.channels.line_webhook.main:app --port 8000   # LINE webhook
uv run python -m notifier.scraper.main                        # 監控迴圈

# 單次抓取除錯
uv run python -m notifier.scraper.main --once --url "https://tixcraft.com/activity/detail/xxx"
```

## 環境變數(.env)

| 變數 | 說明 |
|---|---|
| `DISCORD_BOT_TOKEN` | Discord Developer Portal 建立的 bot token |
| `LINE_CHANNEL_SECRET` | LINE Messaging API channel 的 Channel secret |
| `LINE_CHANNEL_ACCESS_TOKEN` | LINE channel 的長期 access token |
| `DATABASE_PATH` | SQLite 檔案路徑,預設 `./data/notifier.db` |
| `POLL_INTERVAL_SECONDS` | 輪詢間隔秒數,預設 60,**不得低於 30** |
| `NOTIFY_COOLDOWN_SECONDS` | 同票區重複通知冷卻秒數,預設 300 |
| `WEBHOOK_PORT` | LINE webhook 伺服器埠號,預設 8000 |
| `PUBLIC_BASE_URL` | 正式環境 https 網域(Caddy 用),本機開發留空 |
| `TIXCRAFT_COOKIES_FILE` | 選配:瀏覽器匯出的 cookies.txt 路徑(見下節),留空則不帶 cookies |

## tixCraft cookies 設定(建議)

tixCraft 對部分頁面(activity/game、ticket/area)要求登入 session,
無 cookies 的請求會收到 401。設定方式:

1. 用 Chrome 登入 <https://tixcraft.com>。
2. 安裝 [Open Cookies.txt](https://chromewebstore.google.com/detail/open-cookiestxt/gdocmgbfkjnnpapoeobnolbbkoibbcif)
   之類的擴充功能,將 tixcraft.com 的 cookies 匯出成 Netscape 格式的 `cookies.txt`
   (匯出後即可停用或移除擴充功能)。
3. 把檔案放到專案目錄(已被 `.gitignore` 排除者為佳,例如 `data/tixcraft_cookies.txt`),
   在 `.env` 設定 `TIXCRAFT_COOKIES_FILE=./data/tixcraft_cookies.txt`。
4. cookies 過期時重新匯出覆蓋即可,監控迴圈每次抓取都會重讀檔案,不需重啟。

> 這是使用你自己的登入 session,僅用於「讀取」票區頁面;本專案不做任何自動下單或繞過驗證的行為。

## Discord Bot 建立步驟

1. 到 <https://discord.com/developers/applications> 登入,點 **New Application** 建立應用程式。
2. 左側 **Bot** 頁點 **Reset Token** 取得 bot token → 填入 `.env` 的 `DISCORD_BOT_TOKEN`。
   本 bot 只用 slash commands 與 DM,**不需開啟任何 Privileged Gateway Intents**(Presence / Server Members / Message Content 都保持關閉)。
3. 左側 **OAuth2 → URL Generator**:
   - **Scopes** 勾選 `bot` 與 `applications.commands`。
   - **Bot Permissions** 勾選 `Send Messages` 即可。
   - 複製產生的 URL,在瀏覽器開啟並選擇你的測試伺服器完成邀請。
4. 啟動 bot(`uv run python -m notifier.channels.discord_bot.main`)後,在測試伺服器輸入 `/` 應可看到 `/subscribe`、`/list`、`/unsubscribe` 三個指令。
   > slash commands 全域註冊後可能需要幾分鐘才會出現;若沒看到,重新整理 Discord 或稍等再試。
5. 通知是透過 **DM** 送達:訂閱者必須與 bot 在同一伺服器,且未關閉「允許來自伺服器成員的私人訊息」,否則會收不到推播。

## LINE Developers Console 設定步驟

1. 到 <https://developers.line.biz/console/> 登入,建立(或選擇)一個 **Provider**。
2. 建立 **Messaging API channel**(需先建立官方帳號並連結)。
3. 在 channel 的 **Basic settings** 頁取得 **Channel secret** → 填入 `.env` 的 `LINE_CHANNEL_SECRET`。
4. 在 **Messaging API** 頁點 **Issue** 取得 **Channel access token(long-lived)** → 填入 `LINE_CHANNEL_ACCESS_TOKEN`。
5. 在 **Messaging API** 頁:
   - **Webhook URL** 填入你的 HTTPS endpoint(本機開發見下節,正式環境為 `https://<你的網域>/webhook/line`),按 **Verify** 確認回 200。
   - 開啟 **Use webhook**。
   - 關閉 **Auto-reply messages**(避免官方帳號自動回罐頭訊息)。
6. 用手機掃 channel 的 QR code 加官方帳號好友,應收到歡迎訊息。

> 注意:LINE push message **計入官方帳號的月推播額度**(免費方案額度很低),
> 部署前請到官方帳號管理後台確認目前方案額度。回覆訊息用 reply token,不計額度。

## 本機測試 LINE webhook(ngrok)

LINE webhook 必須是公開 HTTPS URL,本機開發用 ngrok 建立暫時通道:

```bash
# 1. 啟動 webhook 伺服器
uv run uvicorn notifier.channels.line_webhook.main:app --port 8000

# 2. 另開終端啟動 ngrok(安裝:brew install ngrok)
ngrok http 8000

# 3. 複製 ngrok 顯示的 https URL(例如 https://abcd1234.ngrok-free.app),
#    到 LINE Console 的 Webhook URL 填入:https://abcd1234.ngrok-free.app/webhook/line
#    按 Verify,應顯示 Success。
```

也可用 cloudflared:`cloudflared tunnel --url http://localhost:8000`。

每次重啟 ngrok 網址都會變,需回 LINE Console 更新 Webhook URL。

## VPS 部署(Docker Compose)

需求:一台有公網 IP 的 VPS、一個網域、Docker 與 Docker Compose plugin。

1. **DNS 指向**:在 DNS 服務商將網域(例如 `notify.example.com`)的 A 記錄指向 VPS IP。
2. **準備環境**:
   ```bash
   git clone <本專案> && cd ticket-release-monitoring
   cp .env.example .env
   # 編輯 .env:填入三組 token,並設定
   # PUBLIC_BASE_URL=notify.example.com   (只填網域,不含 https://)
   ```
3. **啟動**:
   ```bash
   docker compose up -d --build
   docker compose logs -f     # 確認四個 service 正常
   ```
   Caddy 會自動為 `PUBLIC_BASE_URL` 網域簽發 Let's Encrypt 憑證,
   並僅轉發 `/webhook/line` 與 `/healthz` 到 line-webhook。
4. **更新 LINE webhook**:到 LINE Developers Console 將 Webhook URL 改為
   `https://notify.example.com/webhook/line`,按 **Verify** 應顯示 Success。
5. **驗證**:
   ```bash
   curl https://notify.example.com/healthz    # {"status":"ok"}
   ```
   Discord 端對 bot 下 `/subscribe`,LINE 端傳「訂閱 <網址>」確認流程完整。

四個 service 皆設 `restart: unless-stopped`;SQLite 存在 `notifier-data` volume,
重啟或重建容器後訂閱資料不遺失。

## 手動驗收清單

需要真實憑證/外部服務的測試步驟(含模擬清票的 SQL)整理在 [docs/TESTING.md](docs/TESTING.md),照順序執行即可。

## 專案結構與開發規範

見 [docs/CLAUDE.md](docs/CLAUDE.md) 與 [docs/PLAN.md](docs/PLAN.md)。
