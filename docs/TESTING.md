# TESTING.md — 手動驗收清單

> 自動化測試(`uv run pytest`)已涵蓋離線邏輯;本清單是**需要真實憑證或外部服務**的手動驗收步驟,照順序執行即可完成 PLAN.md 各 Phase 的驗收條件。每一步都寫明「預期看到什麼」。

## 0. 前置準備

- [ ] `cp .env.example .env`,填入 `DISCORD_BOT_TOKEN`、`LINE_CHANNEL_SECRET`、`LINE_CHANNEL_ACCESS_TOKEN`(取得步驟見 README 的「Discord Bot 建立步驟」與「LINE Developers Console 設定步驟」)
- [ ] 登入 tixCraft 後匯出 cookies(README「tixCraft cookies 設定」),設定 `TIXCRAFT_COOKIES_FILE=./data/tixcraft_cookies.txt`
- [ ] `uv sync && uv run pytest` 全綠

檢視資料庫用這個指令(之後多次用到):

```bash
sqlite3 ./data/notifier.db "SELECT * FROM users; SELECT id, url, title, is_active, last_state FROM events;"
```

## 1. Parser 對真實頁面驗證(Phase 1 遺留)

- [ ] 找一個正在售票的活動,取得其**票區頁**網址(`https://tixcraft.com/ticket/area/<活動>/<場次id>`)
- [ ] 執行:
  ```bash
  uv run python -m notifier.scraper.main --once --url "https://tixcraft.com/ticket/area/xxx/yyyy"
  ```
- [ ] **預期**:印出場次標題與各票區狀態(`available` / `sold_out` / `suspended`),票區名稱乾淨(不含價格與「剩餘 N」字樣)
- [ ] 若仍收到 401:cookies 已過期,重新匯出;若印出「未解析到任何票區」:把該頁面另存 HTML 回報,parser 需要校正
- [ ] (建議)把這個真實頁面另存為 HTML,替換 `tests/fixtures/` 內的假設性 fixtures,跑 `uv run pytest` 確認 parser 測試仍全綠

## 2. Discord Bot(Phase 3 驗收)

- [ ] 啟動:`uv run python -m notifier.channels.discord_bot.main`,log 出現「Discord bot 已上線」
- [ ] 在測試伺服器輸入 `/subscribe <tixCraft 網址>` → **預期**:回覆「訂閱成功!(清單編號 1)」
- [ ] `/subscribe` 同一網址再一次 → **預期**:「你已經訂閱過這個售票頁囉!」
- [ ] `/subscribe https://kktix.com/xxx` → **預期**:「這不是有效的 tixCraft 售票頁網址…」
- [ ] `/list` → **預期**:顯示編號清單
- [ ] `/unsubscribe 1` → **預期**:「已取消訂閱:<網址>」;`/unsubscribe 99` → **預期**:「查無這筆訂閱…」
- [ ] 檢查資料庫:`users.channel = 'discord'`、訂閱/退訂後 `subscriptions` 筆數正確
- [ ] 重啟 bot → `/list` **預期**資料仍在

## 3. LINE Webhook(Phase 4 驗收)

- [ ] 啟動:`uv run uvicorn notifier.channels.line_webhook.main:app --port 8000`,另開終端 `ngrok http 8000`
- [ ] 到 LINE Console 填 Webhook URL(`https://<ngrok網址>/webhook/line`)按 **Verify** → **預期**:Success
- [ ] 手機加官方帳號好友 → **預期**:收到歡迎訊息與指令說明
- [ ] 傳「`訂閱 <tixCraft 網址>`」 → **預期**:「訂閱成功!(清單編號 1)」;資料庫 `users.channel = 'line'`
- [ ] 傳「`清單`」→ 有編號清單;「`取消 1`」→ 已取消;「`隨便打字`」→ 使用說明
- [ ] 錯誤簽章測試:
  ```bash
  curl -i -X POST https://<ngrok網址>/webhook/line \
    -H "X-Line-Signature: invalid" -d '{"events":[]}'
  ```
  **預期**:HTTP 400,伺服器 log 出現簽章驗證失敗的 WARNING
- [ ] 封鎖官方帳號(unfollow)→ **預期**:資料庫該 user 的 `is_active = 0`

## 4. 清票偵測與雙通道推播(Phase 5 驗收)

準備:Discord 與 LINE 各用一個帳號訂閱**同一個**真實票區頁網址。

- [ ] 啟動監控迴圈:`uv run python -m notifier.scraper.main`,等它跑完第一輪(log 有輪詢紀錄,資料庫 `events.last_state` 有 JSON 快照)
- [ ] **模擬清票**:先看目前快照,挑一個 `available` 的票區,把它改成 `sold_out`:
  ```bash
  # 看目前快照(記下票區名稱,例如 紅2A區)
  sqlite3 ./data/notifier.db "SELECT last_state FROM events;"

  # 把該票區改成 sold_out(整段 JSON 貼回,只改目標票區的值)
  sqlite3 ./data/notifier.db \
    "UPDATE events SET last_state = '{\"紅2A區\": \"sold_out\", \"黃2C區\": \"available\"}' WHERE id = 1;"
  ```
  下一輪輪詢時,真實頁面該票區仍是可購買,系統就會判定「售完 → 可購買」
- [ ] **預期**:log 出現「清票事件」;Discord 帳號收到 DM、LINE 帳號收到 push,內容一致(場次、票區、時間、連結)
- [ ] **冷卻驗證**:立刻再執行同一條 UPDATE → **預期**:`NOTIFY_COOLDOWN_SECONDS`(預設 300 秒)內不再推播;`notifications` 表沒有新增同票區紀錄
- [ ] **通道隔離**:把 `.env` 的 `DISCORD_BOT_TOKEN` 改成錯的,重啟監控迴圈,再模擬一次清票(等冷卻過或換一個票區)→ **預期**:LINE 照常收到、Discord 該筆 `notifications.status = 'failed'`、迴圈不中斷。測完把 token 改回來
- [ ] **退避驗證**:訂閱一個不存在的網址(如 `https://tixcraft.com/ticket/area/fake/1`)→ **預期**:log 顯示連續失敗且間隔逐次拉長,失敗 10 次後該 event 被停用並出現 CRITICAL log

## 5. 容器化部署(Phase 6 驗收)

- [ ] VPS 上依 README「VPS 部署」執行,`docker compose ps` 四個 service 皆 Up
- [ ] `curl https://<網域>/healthz` → `{"status":"ok"}`;`curl https://<網域>/其他路徑` → 404
- [ ] LINE Console 的 Webhook URL 改為正式網域,**Verify** → Success
- [ ] 兩通道各做一次訂閱 → `docker compose restart` → 訂閱資料仍在(`/list`、「清單」可查到)

## 6. 實測追蹤(Phase 7,持續進行)

- [ ] 邀請 10–20 位測試者(兩通道都要有),追蹤 2–3 場熱門演唱會
- [ ] 記錄:通知延遲(相對人肉刷新)、誤報/漏報各幾次、是否被平台擋(401/403/429 的 log)、LINE 推播額度消耗(官方帳號後台看)
- [ ] 回報異常時附上:`docker compose logs scraper` 相關片段、當下的 `events.last_state`
