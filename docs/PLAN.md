# PLAN.md — MVP 開發計畫與工作流程(Discord + LINE 雙通道版)

> 依階段順序執行。每個階段都有明確的「驗收條件」,全部通過才進入下一階段。完成的項目請將 `[ ]` 改為 `[x]`。

## 開發工作流程(每個階段皆適用)

1. 閱讀該階段的任務與驗收條件。
2. 實作前先列出將新增/修改的檔案清單。
3. 實作,並同步撰寫該階段要求的測試。
4. 執行 `ruff check .` 與 `pytest`,全數通過。
5. 以 `type: summary` 格式 commit。
6. 更新本檔案的核取方塊,附上一句話的完成摘要。

---

## Phase 0 — 專案初始化

- [x] 建立 `pyproject.toml`(專案名 `concert-notifier`,相依:discord.py、line-bot-sdk、fastapi、uvicorn、httpx、aiosqlite、pydantic-settings、beautifulsoup4;dev 相依:pytest、pytest-asyncio、ruff)
- [x] 建立 CLAUDE.md 所定義的目錄結構(空模組檔含 docstring)
- [x] 建立 `.env.example`(照 CLAUDE.md「環境變數」一節)與 `.gitignore`
- [x] `config.py`:pydantic-settings 讀取環境變數,含預設值與 `POLL_INTERVAL_SECONDS >= 30` 驗證
- [x] `db.py`:啟動時自動建立 CLAUDE.md 中的四張表(users/events/subscriptions/notifications,idempotent migration)

**驗收條件**:dry-run 指令可正常載入設定並初始化資料庫檔案;`ruff check .` 通過。
> 完成摘要:以 uv + Python 3.12 建立專案骨架,dry-run 確認設定載入與四張表建立成功。

## Phase 1 — tixCraft 爬蟲與清票偵測(不含推播)

- [x] `scraper/base.py`:定義 `Scraper` 抽象介面 —— `fetch(url) -> str` 與 `parse(html) -> dict[str, SectionState]`
- [x] `tests/fixtures/`:建立至少三個 tixCraft 頁面 HTML 快照(有票 / 售完 / 部分可購買)。**⚠️ 待開發者補真實快照**:目前 fixtures 依 tixCraft 票區頁常見結構(`.area-list li`)假設撰寫;實測 tixCraft 的 detail/game 頁對非瀏覽器請求回 401(反爬保護),取得真實快照可能需要瀏覽器另存或 Playwright
- [x] `scraper/tixcraft.py`:實作 parser(只吃 HTML 字串)與 fetch(httpx async、自訂 User-Agent、timeout)
- [x] diff 邏輯:比較新舊 `{票區: 狀態}`,輸出「轉為可購買」的票區清單(首次輪詢與新出現票區不觸發,避免誤報)
- [x] 冷卻去重邏輯:同 event 同票區在冷卻秒數內不重複產生事件
- [x] 單元測試:parser 三種頁面、diff 各種轉換情境、冷卻邏輯(全部離線可跑)

**驗收條件**:`pytest` 全綠;提供 `python -m notifier.scraper.main --once --url <URL>` 可對單一網址跑一次抓取並印出解析結果。
> 完成摘要:parser/diff/冷卻邏輯與離線測試全綠;`--once` CLI 可執行。
> 後續更新:參考 AnselCh/ticket_refresh 與 wooooody98/ticket-bot-public(僅其 parser)後,
> parser 已依真實票區頁結構校正(areaUrlList 連結對照、多語售完字樣、disabled 判斷),
> fixtures 改為真實結構;401 問題以 `TIXCRAFT_COOKIES_FILE`(瀏覽器匯出 cookies)解決,
> 步驟見 README。仍建議開發者以登入後的真實頁面快照做最終驗證。

## Phase 2 — 共用訂閱邏輯(通道無關)

- [x] `core/subscriptions.py`:實作 `subscribe(user, url)`、`list_subscriptions(user)`、`unsubscribe(user, ref)` —— 含網址驗證(僅接受 tixCraft 售票頁)、upsert event、重複訂閱處理、最後一位訂閱者退訂時將 event 標記 inactive
- [x] users 的取得或建立:`get_or_create_user(channel, channel_user_id)`
- [x] 錯誤以自訂例外表達(InvalidUrl、AlreadySubscribed、NotFound),由通道層轉成各自的訊息文案
- [x] 單元測試:上述所有情境(用暫存 SQLite)

**驗收條件**:`pytest` 全綠;此模組不 import 任何 discord/line 套件。
> 完成摘要:通道無關的訂閱邏輯與 13 項測試完成,含 event 重啟時清除舊快照避免誤報。

## Phase 3 — Discord Bot(Gateway + slash commands)

- [x] `channels/discord_bot/main.py`:bot 啟動、slash command 註冊、資料庫連線
- [x] `/subscribe <url>`、`/list`、`/unsubscribe <編號或url>`:全部呼叫 `core/subscriptions.py`,只負責參數解析與訊息文案(繁體中文)
- [x] 錯誤處理:非法網址、重複訂閱、查無訂閱皆回覆友善訊息

**驗收條件**:在測試伺服器中三個指令均可正常操作,資料庫內容正確(users.channel = 'discord');重開 bot 後資料仍在。
> 完成摘要:bot 與三個 slash commands 實作完成、lint/import 通過;**測試伺服器實測需開發者提供 DISCORD_BOT_TOKEN 手動驗收**。

## Phase 4 — LINE Webhook 伺服器

- [x] `channels/line_webhook/signature.py`:HMAC-SHA256 簽章驗證,含固定測試向量的單元測試(通過與拒絕)
- [x] `channels/line_webhook/main.py`:FastAPI app —— `POST /webhook/line`(先驗簽章,立即回 200,事件交背景處理)、`GET /healthz`
- [x] `channels/line_webhook/handlers.py`:
  - [x] `follow`:get_or_create_user(channel='line')並啟用,以 reply token 回覆歡迎與指令說明
  - [x] `unfollow`:將該 user 設為 inactive
  - [x] `message`(text):解析 `訂閱 <網址>` / `清單` / `取消 <編號>`,呼叫 core 邏輯,以 reply token 回覆;無法解析時回覆使用說明
  - [x] 以 `webhookEventId` 做事件去重(記憶體 LRU)
- [x] `tests/fixtures/` 加入 LINE webhook 事件 JSON 範例(follow / 各種 message / unfollow / 重送)
- [x] 單元測試:指令解析與 handler 行為(mock LINE reply API)
- [x] README 補「LINE Developers Console 設定步驟」與「本機用 ngrok/cloudflared 接 webhook 的步驟」(開發者手動作業)

**驗收條件**:`pytest` 全綠;本機以 uvicorn + ngrok 實測 —— 加好友收到歡迎訊息、`訂閱 <網址>` 成功寫入資料庫(users.channel = 'line')、`清單` 與 `取消` 正常、錯誤簽章的請求被拒回 400。
> 完成摘要:webhook 伺服器、事件 handler、LRU 去重與 18 項測試完成;**ngrok 實測需開發者提供 LINE channel 憑證手動驗收**。

## Phase 5 — 監控迴圈與雙通道推播

- [x] `notify/base.py`:`Notifier` 抽象介面;`discord_notify.py`(Bot DM)與 `line_notify.py`(push message)各自實作
- [x] `notify/dispatcher.py`:依訂閱者的 `users.channel` 分派,任何單一收件者失敗不中斷整批發送,失敗記入 `notifications.status = 'failed'`
- [x] `scraper/main.py`:async 主迴圈 —— 讀取 active events → 輪詢(間隔含 ±20% 抖動)→ diff → 冷卻過濾 → 交 dispatcher 推播(迴圈本體在 `scraper/loop.py`)
- [x] 指數退避與連續失敗門檻(見 CLAUDE.md 爬蟲行為準則;達門檻停用 event 並記 CRITICAL log)
- [x] 推播訊息內容兩通道一致:場次、票區、時間、售票頁連結
- [x] logging:清票事件、各通道推播結果、爬蟲與 webhook 異常皆有清楚 log

**驗收條件**:手動修改資料庫中的 `last_state` 模擬「售完 → 可購買」,監控迴圈能在下一輪偵測到,且 Discord 訂閱者收到 DM、LINE 訂閱者收到 push;冷卻期內不重複推播;其中一個通道故意設錯 token 時另一通道不受影響。
> 完成摘要:監控迴圈、退避、分派器完成;以離線測試模擬「售完→可購買」驗證推播流程與單通道失敗隔離;**真實 DM/push 實測需開發者提供憑證手動驗收**。

## Phase 6 — 容器化與部署

- [x] `Dockerfile`(python slim base,非 root 使用者執行)
- [x] `docker-compose.yml`:四個 service —— `discord-bot`、`line-webhook`(uvicorn)、`scraper`、`caddy`(反向代理,對外 443 → line-webhook:8000),共用掛載的 SQLite volume 與 `.env`
- [x] `Caddyfile`:以 `PUBLIC_BASE_URL` 網域自動簽發憑證,僅轉發 `/webhook/line` 與 `/healthz`
- [x] 所有 service 設 `restart: unless-stopped`
- [x] `README.md`:本機開發(含 ngrok 流程)、環境變數說明、LINE Console 設定、VPS 部署步驟(DNS 指向 → docker compose up -d → 到 LINE Console 更新正式 webhook URL 並 Verify)

**驗收條件**:全新環境只靠 README 步驟即可啟動整套服務;LINE Console 的 webhook Verify 通過;重啟容器後訂閱資料不遺失。
> 完成摘要:映像可建置且容器內三個進入點 import 正常、compose 設定驗證通過;**VPS 部署與 LINE Verify 需開發者手動驗收**。

## Phase 7 — 實測驗證(開發者主導,AI 協助修正)

- [ ] 部署至 VPS,邀請 10–20 位測試者(兩通道都要有人)
- [ ] 追蹤 2–3 場熱門演唱會,收集:通知延遲(相對人肉刷新)、誤報/漏報、被平台封鎖狀況、LINE 推播額度消耗速度
- [ ] 依實測結果修正 parser、輪詢參數與訊息文案

**驗收條件**:至少一場演唱會的真實清票事件被成功偵測,且兩個通道的訂閱者都收到推播;測試者回饋通知速度有實用價值。

---

## 明確不在 MVP 範圍(不要實作)

- 付費金流、追蹤券、免費版推播限量
- LINE rich menu、LIFF 網頁介面
- tixCraft 以外的票務平台
- 網頁介面 / 管理後台
- 任何自動下單、自動搶票、繞過驗證機制的功能

## MVP 之後的方向(僅供參考,勿提前實作)

1. 追蹤券制一次性收費(綠界 ECPay / LINE Pay)+ 免費版延遲通知(`notifications` 已記到 user 層級,可直接計量)
2. LINE rich menu 與 LIFF 訂閱介面,降低文字指令門檻
3. 多平台支援(KKTIX 等,靠 `Scraper` 抽象介面擴充)
4. SQLite → PostgreSQL、多 worker 水平擴充
