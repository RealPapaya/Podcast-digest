# 時事早報推送計畫（Gmail / LINE / 更多管道）

> 狀態：2026-12-11 Morris 同意，採用做法 C 實作。程式：`.github/workflows/brief.yml`、`src/brief_notify.py`、範例 `docs/brief-payload.example.json`。
> 第二版（2026-12-11 Morris 回饋後）：拿掉每則的「對你」；Gmail 是完整版（原文連結、來源、摘要、圖表）；LINE 是 1 則 Flex 卡片；新增 Discord。股癌流程沒動。

## 目標

每天 8:25（台北）跑的 Claude 例行「時事早報」寫完後，同一份內容自動送到 Gmail 和 LINE，之後再加更多管道。

限制（Morris 2026-12-11）：推送是固定流程，不花 LLM token。花 token 的只有整理新聞和聽 Podcast。

## 1. 現況：Podcast-digest 怎麼寄

| 項目 | 現況 |
|---|---|
| 觸發 | `.github/workflows/daily.yml`，`schedule: cron "0 2 * * *"`（台北 10:00）+ `workflow_dispatch` |
| Gmail | `src/notify.py::send_gmail`，`smtplib.SMTP_SSL("smtp.gmail.com", 465)`，用 Gmail 應用程式密碼。HTML 本文 + HTML 附件 |
| LINE | `src/notify.py::send_line_message`，**LINE Messaging API** push（`https://api.line.me/v2/bot/message/push`），一次推 2 則 Flex Message。不是 LINE Notify（已於 2025-03-31 停止服務） |
| Secrets | `GMAIL_USER`、`GMAIL_APP_PASSWORD`、`RECIPIENT_EMAIL`、`LINE_CHANNEL_ACCESS_TOKEN`、`LINE_USER_ID`（還有 `GOOGLE_API_KEY` 給分析用） |
| 狀態 | 跑完把 `state.json` commit 回 main |
| 架構 | main 上還是 `main.py` + `src/*.py` 的線性 pipeline。GitHub 上只有 main 一個分支，沒看到 typed node registry 的程式碼，重構應該還在本機沒 push |

兩個觀察：

- **repo 是公開的。** 任何 commit 進來的檔案、Actions log 都是公開的。
- **排程常常晚好幾個小時。** cron 設 02:00 UTC，但 12/5–12/10 實際開跑時間是 09:48、10:05、10:55、12:45、14:10、16:17 UTC（台北晚上）。GitHub 的 `schedule` 在尖峰時段會延遲或略過，所以早報不能靠 cron 觸發。

## 2. 三種接法比較

例行早報是一個無人值守的 Claude session，本來就會寫完整版到 Claude Doc、發短版到聊天室。差別在它把內容交給誰去寄。

### A. 例行把當天早報 commit 成檔案，push 觸發 workflow

- 例行寫 `briefs/2026-12-12.json` push 到 repo；新 workflow `on: push: paths: briefs/**` 讀檔寄出。
- 優點：最簡單；有完整歷史，可以拿來做 RSS 或同步到 Obsidian。
- 缺點：**repo 公開，早報會公開。** 早報裡有寫給 Morris 個人的段落（「對 Morris 的意義」「給其他頻道」），這些不該公開。要用 A，得先把早報放到另一個 private repo，或推送前刪掉個人段落。
- 每天多一個 commit，會跟 `state.json` 的 commit 搶 push（機率低，可 rebase 重試）。

### B. Actions 自己 cron 去抓早報內容

- Claude Doc 要登入才讀得到，沒有公開來源可抓；加上 cron 會晚好幾小時。**不可行。**

### C. 例行呼叫 `repository_dispatch`，內容放在 payload（推薦）

- 例行寫完早報後執行：
  `gh api -X POST repos/RealPapaya/podcast-digest/dispatches --input /tmp/brief.json`
  其中 `event_type: "daily-brief"`，`client_payload` 帶當天內容。
- 新 workflow `on: repository_dispatch: types: [daily-brief]`，幾十秒內就開跑，不受 cron 延遲影響。
- 內容不進 repo，公開 repo 也不會曝光（前提：寄送程式**不把內容印到 log**）。
- 已確認：從 Claude session 呼叫 `/dispatches` 能通過 proxy（2026-12-11 送空 event_type 測試，回 422 參數錯誤，不是 403 被擋）。
- 限制：`client_payload` 最多 10 個頂層欄位，總大小有上限（GitHub 沒公開確切數字）。所以 payload 只放短版加每則的標題、網址、一句摘要，完整版仍在 Claude Doc，信裡附連結。估計 5–10 KB，實作時用一次真實早報試送確認。
- 失敗時可以在 Actions 頁面按 Re-run，payload 會保留。
- 若之後想要歷史存檔，可以讓 workflow 把 payload 寫進另一個 **private** repo 或 Notion。

| | A commit 檔案 | B cron 抓 | C dispatch |
|---|---|---|---|
| 可靠度 | 高 | 低（cron 晚、抓不到） | 高 |
| 準時 | push 後立刻 | 晚數小時 | dispatch 後立刻 |
| 隱私（公開 repo） | 會公開 | — | 不公開 |
| 要改的量 | 小 | — | 小 |
| 例行需要的權限 | push 到 repo | — | 對 repo 有寫入權（dispatch 需要） |

## 3. 推薦做法（C）要改的地方

### Podcast-digest（新增，不動股癌流程）

1. `.github/workflows/brief.yml`
   - `on: repository_dispatch: types: [daily-brief]` + `workflow_dispatch`（用一份範例 payload 手動測試）。
   - 只裝 `requests`（和可選的 `markdown`），不裝 AI 套件，跑一次約 30 秒。
   - 用現有 secrets：`GMAIL_USER`、`GMAIL_APP_PASSWORD`、`RECIPIENT_EMAIL`、`LINE_CHANNEL_ACCESS_TOKEN`、`LINE_USER_ID`。**不需要新 secret。**
   - payload 用 `toJSON(github.event.client_payload)` 寫到暫存檔再交給 Python，不直接把內容塞進 shell 指令（避免引號和注入問題）。
2. `src/brief_notify.py`（或 `send_brief.py`）
   - 讀 payload JSON，產生：
     - Email：主旨「時事早報 YYYY-MM-DD｜頭條一句」，HTML 依主題分段，每則標題連原文，最後附「完整版（Claude Doc）」連結。
     - LINE：**1 則**訊息（文字或一張 Flex），頭條 + 每主題 2–3 行，最後一行「完整版在 Email」。
   - Gmail / LINE 的呼叫方式照抄 `notify.py`。先不重構 `notify.py`，避免影響股癌；等 node registry 版上線，這兩個函式就是兩個 sink node。
   - 不印內容到 log，只印「Email 已寄出 / LINE 已推送」和 HTTP 狀態。
   - 某個管道失敗不影響其他管道；全部失敗才讓 job 失敗（會收到 GitHub 的失敗通知信）。
3. `docs/brief-payload.example.json`：payload 格式範例，給 workflow_dispatch 測試用。

### payload 格式（草案）

```json
{
  "event_type": "daily-brief",
  "client_payload": {
    "date": "2026-12-12",
    "headline": "今天最重要的一件事，一句話",
    "doc_url": "https://claude.ai/artifact/PHXHLtxNNuZdb6SzgGS1gd",
    "sections": [
      {
        "topic": "半導體",
        "items": [
          {"title": "…", "url": "https://…", "summary": "一兩句", "why": "對 Morris 的意義"}
        ]
      }
    ],
    "for_channels": ["給其他頻道 1", "給其他頻道 2"]
  }
}
```

5 個頂層欄位，在 10 個以內。

### 時事追蹤頻道 / 例行早報

1. 把 `RealPapaya/podcast-digest` 以寫入權限加進「時事追蹤」頻道（例行跑在這個頻道的 session 上，跟投資頻道加 Solomon 的方式一樣）。
2. 例行 prompt 加一步：寫完 Doc 和聊天室短版後，把同一份內容寫成上面的 JSON，執行 `gh api -X POST …/dispatches --input`，失敗就在聊天室短版最後註明「Email/LINE 推送失敗」。
3. Token：寄送本身不經 LLM。例行多出的只有把 JSON 寫出來那一次輸出，估計一兩千 token，跟整理新聞比是小數目。要做到 0 額外 token 不可行，因為內容本來就是例行產生的。

### 需要確認或可能踩雷

- **例行能不能 dispatch**：例行 session 要能用到 repo 的寫入權限。實作時先手動觸發一次例行確認；不行的話改用 A，並把檔案放到 private repo。
- **LINE 免費額度**：台灣「輕用量」方案每月 200 則免費（2026-11 起，月費 0），push 訊息計入、reply 不計。早報每天 1 則約 31 則/月，股癌每集 2 則；合計遠低於 200。早報若改成 2 則，也還在額度內。
- **Gmail SMTP**：沿用應用程式密碼即可；若之後 Google 停用應用程式密碼，要改用 Gmail API（OAuth）。
- **公開 log**：workflow 不能 `echo` payload，也不要開 `ACTIONS_STEP_DEBUG`。

## 4. 還能加的推送管道

全部都是 Actions 裡的 HTTP 呼叫，不花 LLM token。

| 管道 | 費用 | 設定難度 | 需要的 secret | 備註 |
|---|---|---|---|---|
| Telegram Bot | 免費 | 低：找 @BotFather 建 bot，跟 bot 說一句話拿 chat_id | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` | 單則 4096 字，支援連結預覽、Markdown/HTML；也能推到頻道讓別人訂閱（推廣） |
| Discord Webhook | 免費 | 最低：頻道設定建 webhook 拿 URL | `DISCORD_WEBHOOK_URL` | 單則 2000 字，embed 可較長；適合朋友群 |
| Slack Incoming Webhook | 免費 | 低：建 Slack app 開 webhook | `SLACK_WEBHOOK_URL` | 有在用 Slack 才有意義 |
| ntfy.sh | 免費、免帳號 | 最低：手機裝 ntfy，訂閱一個難猜的 topic 名稱 | `NTFY_TOPIC` | 純手機推播，topic 名稱就是密碼，要取長一點 |
| Notion | 免費 | 中：建 integration、分享一個資料庫給它 | `NOTION_TOKEN`、`NOTION_DATABASE_ID` | 每天一頁，可搜尋、可當長期存檔 |
| 更多 Email 收件人 | 免費 | 最低 | 把 `RECIPIENT_EMAIL` 改成逗號分隔 | Gmail 個人帳號每日寄信上限約 500 封 |
| RSS / Atom（GitHub Pages） | 免費 | 中 | 不需要 | 會**公開**，個人段落要拿掉；適合「推廣」版本 |
| Obsidian | 免費 | 中 | private repo 的寫入權 | 寫成 md 到 private repo，用 Obsidian Git 同步到筆電 |
| Pushover | 一次性約 5 美元 | 低 | `PUSHOVER_TOKEN`、`PUSHOVER_USER` | 推播穩定，ntfy 的付費替代 |

建議順序：先做 Gmail + LINE；第二批 Telegram（手機上讀長文最舒服）和 Notion（存檔可搜尋）；想推廣給別人時再做 Telegram 頻道或 RSS 公開版（不含個人段落）。

每加一個管道只要：在 `brief_notify.py` 加一個 `send_xxx(payload)`，有對應 secret 才執行，沒設定就略過。

## 5. 實作步驟（等同意）

1. 在新分支加 `brief.yml`、`brief_notify.py`、範例 payload，開 PR。
2. 用 workflow_dispatch + 範例 payload 試送一次 Gmail 和 LINE。
3. 把 repo 加進時事追蹤頻道，更新例行 prompt。
4. 手動觸發一次例行，確認 dispatch 成功、兩邊都收到。
5. 之後再逐一加 Telegram / Notion 等。

## 參考

- LINE 官方帳號 2026-11 方案：https://tw.linebiz.com/column/LINEOA-2026-Price-Plan/
- repository_dispatch 欄位限制：https://github.com/peter-evans/repository-dispatch


## 6. 第二版 payload 與管道（2026-12-11）

每則的 `why` 不再使用（有也不會顯示）。新增 `charts`，最多 3 張，由 workflow 用 matplotlib 畫成 PNG：Gmail 用 CID 內嵌，Discord 當附件圖片，LINE 不放圖。

```json
"charts": [
  {
    "title": "台積電月營收",
    "type": "bar",
    "unit": "億元",
    "labels": ["7月", "8月", "9月", "10月", "11月"],
    "series": [{"name": "月營收", "values": [3232, 3358, 3310, 5871, 5619]}],
    "source_name": "台積電新聞稿",
    "source_url": "https://實際讀過的資料頁",
    "note": "一句說明這張圖在看什麼"
  }
]
```

- `type`：`bar` 或 `line`（預設 line）。
- `labels` 和每個 `series[].values` 長度要一樣；值是數字，缺值用 `null`。最多 4 條 series。
- 格式不對的圖表會略過，不影響寄送。
- 數字只能用早報實際讀到的資料，不要編。

各管道：

| 管道 | 內容 | 額度 |
|---|---|---|
| Gmail | 完整版：圖表、每則標題連原文、來源、摘要、給其他頻道、完整版按鈕 | — |
| LINE | 1 則 Flex 卡片：頭條、各主題最多 3 則標題（可點到原文）、「看完整版」按鈕 | 每天 1 則，免費方案 200 則/月 |
| Discord | Webhook：頭條卡 + 每主題一張 embed（標題連原文、摘要）+ 圖表 | 免費 |

沒設定 secret 的管道會略過；有設定但寄失敗，job 會變紅，GitHub 會寄失敗通知。

### Discord 設定步驟（Morris 要做）

1. 在 Discord 開一個要收早報的伺服器頻道（例如自己的伺服器裡建 `#時事早報`）。
2. 頻道名稱旁的齒輪「編輯頻道」→「整合」→「Webhook」→「新 Webhook」，名稱可填「時事早報」，按「複製 Webhook 網址」。
3. 到 GitHub 的 Podcast-digest repo →「Settings」→「Secrets and variables」→「Actions」→「New repository secret」。
   名稱：`DISCORD_WEBHOOK_URL`，值：剛複製的網址（`https://discord.com/api/webhooks/...`）。
4. 網址等於密碼，不要貼在聊天或公開的地方；外洩的話在 Discord 刪掉那個 webhook 重建即可。
