# 寄送流程研究：Gmail 與 LINE

> 研究日期：2026-12-11，依據 `main` 分支 commit `9808a0f`（2026-12-09）。
> 目的：讓其他專案（例如每日新聞摘要）重用這個 repo 已經在跑的 Gmail / LINE 寄送，寄送本身不花 AI token。
> 這份文件只是研究紀錄，沒有改動任何程式碼。

## 一句話結論

Gmail 和 LINE 都是直接打 API，寄送不需要 AI。但目前兩個寄送函式都綁死股癌筆記的格式，沒有能接收任意外部內容的入口，要重用需要加一層通用函式和一個新的 workflow。

## Gmail

- **方式**：Gmail SMTP + 應用程式密碼（`smtplib.SMTP_SSL("smtp.gmail.com", 465)`），不是 Gmail API。
- **位置**：`src/notify.py` → `send_gmail(html_content: str, digest: dict) -> bool`
- **環境變數 / GitHub Secrets**（只列名稱）：
  - `GMAIL_USER`
  - `GMAIL_APP_PASSWORD`
  - `RECIPIENT_EMAIL`（沒設時寄給 `GMAIL_USER`）
- **綁死的部分**：
  - 主旨寫死為 `股癌 {ep_number} 投資筆記 {大盤燈號} {date}`
  - 寄件人名稱寫死為 `股癌 AI 筆記`
  - 純文字備用版從 `digest["market_outlook"]` 組出來
  - 會把 HTML 另外附成 `stock_digest_{ep}.html` 附件
- 未設定 `GMAIL_USER` 或 `GMAIL_APP_PASSWORD` 時只記 warning 並略過，不會讓流程失敗。

## LINE

- **方式**：LINE Messaging API 的 push（`POST https://api.line.me/v2/bot/message/push`，常數 `LINE_API_URL`）。
  **不是 LINE Notify**，所以不受 LINE Notify 2025 年停用影響。
- **位置**：`src/notify.py` → `send_line_message(digest: dict) -> bool`
  - 內部用 `_build_line_summary_card(digest)` 和 `_build_line_stocks_card(digest)` 組兩張 Flex bubble，一次 push 兩則訊息。
- **環境變數 / GitHub Secrets**（只列名稱）：
  - `LINE_CHANNEL_ACCESS_TOKEN`
  - `LINE_USER_ID`（只推給單一使用者）
- **綁死的部分**：卡片內容完全從股癌 `digest` 欄位（`ep_number`、`market_outlook`、`stocks`、`news`、`sector_analysis`）組出，沒辦法直接傳文字。

## 觸發方式

- **`.github/workflows/daily.yml`**
  - `schedule: cron "0 2 * * *"` → 台灣時間每天 10:00
  - `workflow_dispatch`，只有一個 boolean input `force`（強制重跑已處理過的集數）
  - 跑完會把 `state.json` commit 回 repo（`chore: update state [skip ci]`）
  - 沒有 `repository_dispatch`
- **流程**：`main.py` → `main()`
  1. `fetch_latest_episode()` 讀 RSS，比對 `state.json` 的 `last_processed_guid`
  2. `download_audio()`
  3. `analyze_audio_gemini()`，失敗時改 `transcribe_audio()` + `analyze_transcript()`
  4. `enrich_stocks_with_data()` 補股價
  5. `render_email_html(digest)` 產生 HTML
  6. `send_gmail(html_content, digest)`
  7. `send_line_message(digest)`
  8. 寫回 `state.json`

## 外部內容的入口：目前沒有

沒有任何 CLI 參數、workflow input 或讀檔步驟能把外部內容交給寄送函式。整條流程只會寄股癌筆記。

## 建議的通用入口（未實作）

1. **在 `src/notify.py` 加兩個通用函式**，沿用同一組環境變數，現有股癌流程不用動：
   - `send_email(subject: str, html: str, text: str = "") -> bool`：共用現有的 SMTP 連線邏輯，不加附件。
   - `send_line_text(text: str) -> bool`：用同一個 `LINE_API_URL` push 一則 `{"type": "text", "text": ...}`。
   - 之後 `send_gmail()` 可以改成內部呼叫 `send_email()`，但不是必要。
2. **在同一個 repo 加新的 workflow**（例如 `.github/workflows/news.yml`）：
   - 用 `repository_dispatch`（內容放 `client_payload`）或 `workflow_dispatch` 的 input 把摘要傳進來。
   - 呼叫一支小腳本（例如 `send_external.py`），讀入內容後呼叫上面兩個函式。
   - 放在同一個 repo 才能直接使用現有的 GitHub Secrets，不用複製密鑰到別處。
   - 不需要 checkout 後 commit `state.json`，也不需要裝 Whisper / yfinance 等套件。
3. **觸發端**：外部（例如每日新聞摘要的排程）需要一個對這個 repo 有權限的 GitHub token，打 `POST /repos/RealPapaya/Podcast-digest/dispatches` 或 workflow dispatch API。

## 順手發現的兩件事

- **`test.yml` 會失敗**：`.github/workflows/test.yml` 執行 `tests/test_pipeline.py`，但 repo 裡沒有 `tests/` 資料夾（`.gitignore` 沒排除它，應該是本機沒 push）。`CLAUDE.md` 列出的其他測試腳本也一樣不在 repo 裡。
- **LINE 推播額度**：LINE 官方帳號免費方案每月推播則數有上限。股癌每集推 2 則，如果再加每日新聞，建議先到官方帳號後台看用量。

另外，`CLAUDE.md` 寫「scheduled daily at 8 PM Taiwan time」，但 `daily.yml` 實際是 UTC 02:00（台灣 10:00）；`daily.yml` 也只傳 `GOOGLE_API_KEY`，沒有傳 `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`，所以 Actions 上的備援鏈實際只有 Gemini。
