# CLAUDE.md — 專案脈絡與開發規範

> 本檔案提供給 AI 開發助理(Claude Code 等)閱讀。開始任何開發工作前,請先讀完本檔與 `PLAN.md`,並依照 `PLAN.md` 的階段順序進行。

## 專案簡介

**演唱會清票通知服務(MVP)**:使用者透過 **Discord Bot 或 LINE 官方帳號** 訂閱特定演唱會的售票頁面,系統定時輪詢票務平台(MVP 僅支援 tixCraft),偵測到「售完 → 可購買」的狀態變化(即「清票」)時,立即透過使用者所在的通道推播通知。

## 系統架構

三條獨立元件,透過資料庫解耦:

1. **訂閱流(Discord)**:使用者 → Discord Gateway(slash commands)→ 寫入資料庫
2. **訂閱流(LINE)**:使用者 → LINE Platform → **HTTPS webhook** → FastAPI 伺服器 → 寫入資料庫
3. **監控流**:排程器 → 爬蟲 worker → 輪詢 tixCraft → 狀態 diff → 通知分派器 → 依使用者通道推播(Discord DM / LINE push message)

任一元件故障不得影響其他元件。Discord bot、LINE webhook 伺服器、爬蟲為三個獨立 process,僅共用 SQLite 資料庫。

### 通道接入方式差異(重要)

| | Discord | LINE |
|---|---|---|
| 接收指令 | Gateway(WebSocket 長連線,discord.py 處理),不需對外開放 port | Messaging API webhook(LINE 主動 POST 到我方 HTTPS endpoint) |
| 指令形式 | slash commands(`/subscribe` 等) | 純文字指令(`訂閱 <網址>`、`清單`、`取消 <編號>`),未來可加 rich menu |
| 回覆使用者 | interaction response | reply message(使用 reply token,不計推播額度) |
| 主動推播 | Bot 發送 DM,無額度限制 | push message,**計入 LINE 官方帳號的月推播額度**(免費方案額度很低,部署前務必確認目前方案額度) |
| 對外網路需求 | 無(出站連線即可) | 必須有可公開存取的 HTTPS URL |

## 技術棧(不可擅自更換)

| 元件 | 選型 |
|---|---|
| 語言 | Python 3.12+ |
| Discord | discord.py 2.x(app commands / slash commands) |
| LINE | line-bot-sdk 3.x + FastAPI(webhook 伺服器)+ uvicorn |
| HTTP 客戶端 | httpx(async);頁面需執行 JS 時才用 Playwright |
| 資料庫 | SQLite(經 aiosqlite 存取),schema 見下方 |
| 排程 | asyncio 迴圈 + `asyncio.sleep`,不引入 Celery/APScheduler |
| 設定管理 | pydantic-settings,讀取 `.env` |
| 容器化 | Docker + Docker Compose;HTTPS 由 Caddy 反向代理處理(正式環境) |
| 本機 webhook 測試 | ngrok 或 cloudflared tunnel(擇一,寫入 README) |
| 測試 | pytest + pytest-asyncio |
| Lint/Format | ruff |

## 目錄結構

```
concert-notifier/
├── CLAUDE.md
├── PLAN.md
├── docker-compose.yml
├── Dockerfile
├── Caddyfile                  # 正式環境 HTTPS 反向代理設定
├── pyproject.toml
├── .env.example
├── src/
│   └── notifier/
│       ├── __init__.py
│       ├── config.py          # pydantic-settings 設定
│       ├── db.py              # 資料庫連線與 migration
│       ├── models.py          # dataclass / TypedDict 資料模型
│       ├── core/
│       │   ├── __init__.py
│       │   └── subscriptions.py  # 訂閱/退訂/清單的共用業務邏輯(通道無關)
│       ├── channels/
│       │   ├── __init__.py
│       │   ├── discord_bot/
│       │   │   ├── __init__.py
│       │   │   ├── main.py    # Discord bot 進入點(Gateway)
│       │   │   └── commands.py
│       │   └── line_webhook/
│       │       ├── __init__.py
│       │       ├── main.py    # FastAPI app 進入點(uvicorn)
│       │       ├── handlers.py    # follow / message / unfollow 事件處理
│       │       └── signature.py   # X-Line-Signature 驗證
│       ├── scraper/
│       │   ├── __init__.py
│       │   ├── main.py        # 監控迴圈進入點
│       │   ├── base.py        # Scraper 抽象介面
│       │   └── tixcraft.py    # tixCraft 實作
│       └── notify/
│           ├── __init__.py
│           ├── base.py        # Notifier 抽象介面
│           ├── dispatcher.py  # 依使用者通道分派通知
│           ├── discord_notify.py
│           └── line_notify.py # push message 實作
└── tests/
    ├── test_tixcraft_parser.py
    ├── test_diff.py
    ├── test_subscriptions.py
    ├── test_line_signature.py
    ├── test_line_commands.py
    └── fixtures/              # tixCraft HTML 快照、LINE webhook 事件 JSON 範例
```

## 資料庫 Schema

```sql
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL CHECK (channel IN ('discord', 'line')),
    channel_user_id TEXT NOT NULL,   -- Discord user ID 或 LINE userId
    display_name TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,  -- LINE 使用者封鎖官方帳號(unfollow)時設 0
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (channel, channel_user_id)
);

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL DEFAULT 'tixcraft',
    url TEXT NOT NULL UNIQUE,
    title TEXT,
    last_state TEXT,            -- JSON: {票區名稱: 狀態} 的快照
    last_checked_at TEXT,       -- ISO 8601
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    event_id INTEGER NOT NULL REFERENCES events(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, event_id)
);

CREATE TABLE notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id),
    user_id INTEGER REFERENCES users(id),
    channel TEXT,               -- 實際發送的通道
    section TEXT,               -- 觸發通知的票區
    detail TEXT,                -- 狀態變化描述
    status TEXT NOT NULL DEFAULT 'sent',  -- sent / failed
    sent_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

免費版推播限量與付費追蹤券為後續階段功能,MVP 不實作,但 schema 設計時不要做出會阻礙未來加上 `credits` 表的決策。`notifications` 記錄到 user 層級,正是為了未來計算每位使用者的用量。

## LINE Webhook 設計(必須遵守)

- Endpoint:`POST /webhook/line`,由 FastAPI 提供;另提供 `GET /healthz` 供健康檢查。
- **簽章驗證**:每個請求必須以 channel secret 對「原始 request body」計算 HMAC-SHA256,再與 `X-Line-Signature` header 的 base64 值比對;不符即回 400 並記 WARNING log。驗證邏輯獨立在 `signature.py`,以固定測試向量做單元測試。
- **回應時限**:webhook 必須在收到後立即回 200,耗時操作(抓場次標題等)放入背景任務,不可阻塞回應。
- 處理事件:
  - `follow`:建立/啟用 user,回覆歡迎訊息與指令說明。
  - `unfollow`:將 user 的 `is_active` 設 0(不得再對其 push,否則 API 會報錯且浪費額度)。
  - `message`(text):解析文字指令 —— `訂閱 <網址>`、`清單`、`取消 <編號>`;無法解析時回覆使用說明。回覆一律用 reply token(免費),不用 push。
- Webhook 重送:LINE 可能重送同一事件,handler 需以 `webhookEventId` 去重(記憶體 LRU 即可,MVP 不需持久化)。
- 本機開發以 ngrok/cloudflared 取得暫時 HTTPS URL,填入 LINE Developers Console 的 Webhook URL;正式環境由 Caddy 反向代理 uvicorn 並自動簽發憑證。

## Discord 接入設計

- 使用 discord.py 的 Gateway 連線與 slash commands(`/subscribe <url>`、`/list`、`/unsubscribe <編號或url>`),不需要對外開放 port,也不使用 Interactions Endpoint URL。
- 推播採 Bot 對使用者發 DM;使用者關閉 DM 導致發送失敗時,將該筆 `notifications.status` 記為 failed,不重試。

## 通知分派設計

- `notify/base.py` 定義 `Notifier` 介面:`async send(user, event, changed_sections) -> bool`。
- `discord_notify.py` 與 `line_notify.py` 各自實作;`dispatcher.py` 依 `users.channel` 選擇對應 Notifier。
- 訊息內容(兩通道一致):場次標題、轉為可購買的票區、偵測時間、售票頁連結。
- LINE push 失敗(額度用盡、使用者封鎖)與 Discord DM 失敗都不可讓監控迴圈中斷;記 log、標 failed、繼續。

## 清票偵測邏輯(核心規則)

1. 每個 active event 依 `POLL_INTERVAL_SECONDS`(預設 60)輪詢一次,**每次間隔加上 ±20% 隨機抖動**。
2. 解析頁面得到 `{票區: 狀態}`,與 `events.last_state` 做 diff。
3. 任一票區從「不可購買」(售完/暫停)變為「可購買」→ 觸發清票事件。
4. **去重冷卻**:同一 event 的同一票區,`NOTIFY_COOLDOWN_SECONDS`(預設 300)內不重複推播。
5. 推播後將每位收件者寫入 `notifications` 表,並更新 `events.last_state`。

## 爬蟲行為準則(必須遵守)

- 請求必須帶正常瀏覽器 User-Agent,並支援自訂 headers。
- 輪詢頻率有下限保護:`POLL_INTERVAL_SECONDS` 不得設定低於 30。
- 收到 429 或連續錯誤時採指數退避(exponential backoff),不得加速重試。
- 單一 event 連續失敗超過門檻(預設 10 次)→ 標記異常並通知管理員,不無限重試。
- 解析邏輯與網路請求分離:parser 函式只吃 HTML 字串,方便用 fixtures 做離線測試。
- 不得實作任何自動下單、自動搶票、繞過驗證碼的功能。本專案只做「通知」。

## 環境變數(.env.example 需涵蓋)

```
DISCORD_BOT_TOKEN=
LINE_CHANNEL_SECRET=
LINE_CHANNEL_ACCESS_TOKEN=
DATABASE_PATH=./data/notifier.db
POLL_INTERVAL_SECONDS=60
NOTIFY_COOLDOWN_SECONDS=300
WEBHOOK_PORT=8000
PUBLIC_BASE_URL=            # 正式環境的 https 網域,Caddy 使用
```

## 程式碼慣例

- 程式碼識別字(變數、函式、類別)一律英文;註解與文件使用繁體中文(zh-TW),不得出現簡體字。
- 全面使用 type hints;公開函式需有 docstring。
- 所有 I/O 使用 async;不要混用同步 requests。
- 訂閱/退訂/清單的業務邏輯只寫一份在 `core/subscriptions.py`,Discord 與 LINE 的指令層都呼叫它,不得在通道層重複實作。
- 設定值一律經由 `config.py` 讀取環境變數,禁止硬編碼 token、URL、間隔秒數。
- 機密(Discord token、LINE secret/token)只存在 `.env`,`.env` 必須在 `.gitignore` 內,`.env.example` 只放假值。
- log 使用標準 `logging`,格式包含時間、模組、等級;清票事件用 INFO,爬蟲與 webhook 異常用 WARNING 以上。log 內不得輸出完整 token 或簽章。
- Git commit 訊息使用英文,格式 `type: summary`(feat/fix/chore/test/docs)。

## 測試要求

- `tixcraft.py` parser:針對 fixtures HTML 的單元測試(至少涵蓋:有票、售完、部分票區可購買)。
- diff 與冷卻邏輯:單元測試,不依賴網路。
- `core/subscriptions.py`:單元測試(用暫存 SQLite)。
- LINE 簽章驗證:以固定 secret + body 的測試向量驗證通過與拒絕兩種情況。
- LINE 文字指令解析:以 fixtures 的 webhook 事件 JSON 測試 `訂閱/清單/取消` 與無法解析的訊息。
- 不要求對 Discord/LINE 遠端 API 做整合測試,以手動驗收為主。

## AI 開發助理注意事項

- 依照 `PLAN.md` 的階段順序開發,完成一個階段的驗收條件後再進入下一階段。
- 每個階段完成後更新 `PLAN.md` 中的核取方塊。
- 遇到 tixCraft 頁面結構不確定時,先建立 fixtures 與 parser 介面,把「取得真實頁面快照」列為待辦交還給開發者,不要憑空猜測 HTML 結構寫死 selector。
- LINE Developers Console 的設定(建立 provider/channel、取得 secret 與 access token、填 webhook URL)屬於開發者手動作業,AI 只需在 README 寫清楚步驟。
- 不確定的產品決策(例如指令文案、通知訊息格式)先以合理預設實作,並在 PR/commit 說明中標註供開發者確認。
