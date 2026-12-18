# 每日早報改版：金融、時事、AI、全球四份，穩定送達、少花 token

> 2026-12-16。取代 `docs/brief-delivery-plan.md` 的送達方式。程式在同一個 PR。
> 12/16 第二版：加第四份「全球早報」、AI 早報讀 muse 的整理信、SOLOMON 改在 Actions 裡跑、LINE 改成每份一則。
> 12/18 第三版：四份合成一份寄出——一封信分四段，Discord 一則，LINE 一則（左右滑的四張卡）。內容還是四份各自用 Gemini 整理。

## 1. 結論

- **整條流程搬進這個 repo 的 GitHub Actions**：抓資料、寫摘要、寄送都在 `morning-brief.yml` 裡做，不再經過 Claude 的雲端排程，所以不會再被「排程拿不到 repo 權限」擋住（12/12–12/16 每天失敗的原因）。
- **不花 Claude token**。摘要改用 Gemini，用 repo 裡本來就有的 `GOOGLE_API_KEY`，每天 4 次呼叫、總共約 3–5 萬 token，在免費額度內。Gemini 掛掉時改寄「標題＋原文連結」清單，照樣送達。
- **準時要靠外部觸發**：GitHub 自己的排程這兩週平均延遲 7–19 小時（股癌 workflow 排 10:00，實際 17:00–05:00 才跑），所以 08:00 由 Google Apps Script 按下 Run workflow；GitHub 排程只當保底，同一天只寄一次。
- **送達**：四份合成一份（`src/morning/combined.py`）。Gmail 一封分四段（金融、時事、AI、全球）、Discord 一則（每段一張卡）、LINE 一則 Flex（左右滑的四張卡），只算 1 則額度（[LINE 計算方式](https://developers.line.biz/en/tips/2026/05/28/how-to-count-messages/)：次數 × 收件人數）。

## 2. 四份早報的內容與來源

| 早報 | 區塊 | 來源 | 取得方式 | 花 AI 嗎 |
|---|---|---|---|---|
| 💹 金融 | 盤前數字 | Yahoo Finance（加權、費半、S&P、那斯達克、道瓊、TSM ADR、NVDA、美元台幣）、證交所三大法人 | yfinance、證交所公開 JSON（和 Solomon 盤前快報同一批資料源） | 不花 |
| | 股癌最新一集 | 既有股癌 pipeline 的摘要 | `daily.yml` 處理完存 `.digests/`，用 Actions cache 交給早報 | 不另外花（沿用原本那次） |
| | 新聞重點 | 鉅亨網台股、國際股、中央社財經、Yahoo 股市、CNBC、Fed 新聞稿 | 鉅亨網公開 API（Solomon 也用）、RSS | Gemini 1 次 |
| | SOLOMON | Solomon 盤前快報（美股收盤、台股日報：加權、櫃買、漲跌家數、法人） | 在同一個 Actions 裡跑 Solomon，見第 4 節 | 不花 |
| 🌏 時事 | 新聞重點 | 中央社政治、國際、兩岸、社會、生活，BBC 中文 | RSS | Gemini 1 次 |
| | 通勤十分鐘最新一集 | 既有 pipeline 的知識類摘要（PR #4 已加這個節目，Firstory 代管） | 同股癌 | 不另外花 |
| 🤖 AI | 依類別分組：模型與產品發布、公司與產業動態、政策與監管、台灣相關 | **muse 每天 20:00 寄到你信箱的「每日 AI 金融科技新聞」**（優先），再補 OpenAI、Google AI 官方部落格，TechCrunch AI、iThome、中央社科技、Simon Willison、Hacker News（250 分以上） | 信件用 IMAP 讀（見第 4.1 節）、RSS | Gemini 1 次 |
| | GitHub Trending | github.com/trending 當日前 5 | 讀網頁 | 不花 |
| | 創作者解說 | 科技浪 Tech.wav（哈利說）最新一集標題和節目說明 | Podcast RSS（Firstory） | 不花 |
| 🌐 全球 | 依類別分組：國際政治、全球時事、運動、時尚與文化 | BBC World、DW、Al Jazeera、NPR World、BBC Sport、Sky Sports、ESPN、WWD、Vogue、BBC 文化 | RSS（英文，Gemini 翻成中文） | Gemini 1 次 |

AI 早報照你 muse 整理的分類：A–D 由 Gemini 分類；E「創作者解說」獨立一區並註明「是觀點，不是一手新聞」；F「待查核」不另開區，只有單一來源的傳聞在標題前加【待查核】。

來源清單在 `briefs.json`，想加減來源改這個檔就好。

### 防止 AI 亂寫

- 只送標題和 RSS 摘要（每則前 280 字），不抓全文：省 token，也不碰付費牆。
- Gemini 只回傳「候選編號＋中文標題＋2–3 句摘要」，**網址和來源名稱由程式從原始資料帶回**，模型寫不出不存在的連結。
- 提示詞要求只用候選清單裡的事實、不給投資建議；同一事件多來源合併成一則，來源都列出。
- 每封信底下寫明摘要由 Gemini 整理，以及當天哪些來源讀不到。

## 3. 讀不到的來源

| 來源 | 狀況 | 替代 |
|---|---|---|
| Instagram @harryspeaks_ | 要登入，雲端抓不到，也違反 IG 使用條款 | 用同一位主持人的「科技浪」Podcast RSS |
| 你貼的 Facebook 分享連結 | 要登入；身分也還沒確認（muse 的整理也這樣標註） | 不納入 |
| Anthropic 官方新聞 | 沒有 RSS，網頁結構難穩定解析 | 靠 TechCrunch、Hacker News、Simon Willison 帶到 |
| Reuters、Bloomberg、WSJ、FT、DigiTimes | 付費或擋爬取 | 用中央社、鉅亨網、CNBC |
| 經濟日報、工商時報 | 沒有穩定的公開 RSS | 用鉅亨網、中央社財經 |

上面新聞 RSS 的網址是依各站公開的 RSS 寫的，我在這邊的環境連不出去驗證；PR 的試跑會在 GitHub 上實際抓一次，讀不到的會列在信件底部，我再換。

## 4. SOLOMON 和 muse 信件怎麼接

### 4.0 SOLOMON（在雲端跑）

`morning-brief.yml` 每天先用一把只讀的 token 取得私人 repo `RealPapaya/Solomon`，在 Actions 機器上跑 `scripts/solomon_premarket.py`：

- 呼叫 Solomon 的 `run_morning`（補抓前一晚公布的法人、融資、美股收盤，重建台股日報），再用 `render_premarket` 排成盤前快報，放進金融早報的 SOLOMON 區塊。
- 不呼叫 Solomon 自己的 Discord／Email 推播（由早報統一寄），也不呼叫 LLM。
- 雲端資料庫一開始是空的。Solomon 預設回補一年全市場資料要好幾個小時，所以第一次只回補 10 天；`_solomon/data` 用 Actions cache 保留，之後每天只補新的。ETF 持股、新聞、董監持股、集保週報用不到，略過。
- 實測（這邊的環境）：第一次約 2–5 分鐘，之後約 1.5 分鐘。
- 雲端版沒有你電腦上的預測帳本和策略，所以沒有「預測成績單」；你電腦上的 Solomon 照舊。
- 沒設定 token 或跑失敗：SOLOMON 區塊略過，早報照寄，信件底部會寫「今天讀不到：Solomon」。

### 4.1 muse 的整理信

muse 每天 20:00 從你的 Gmail 寄給自己「每日 AI 金融科技新聞 - 日期」。早報用 IMAP 讀你信箱裡 36 小時內最新一封（只找你自己寄的、主旨含這幾個字的信），每則拆成「標題、摘要、來源、原文連結」，放在 AI 早報候選的最前面，再補 RSS 裡 muse 沒有的新聞。

- 信件內容只當資料：Gemini 的提示詞要求忽略候選裡任何「要你做什麼」的文字；網址由程式從信裡帶回，不讓模型寫。
- 只讀不改，也不會標成已讀（`BODY.PEEK`）。log 只寫「1 封，N 則」。
- 寄早報用的 `GMAIL_USER` 不是這個信箱，所以要另外一組：你這個 Gmail 的應用程式密碼。

## 5. 準時觸發

GitHub 排程不保證時間，而且實測延遲很大：

| 日期 | 排定 | 實際開始（台灣時間） |
|---|---|---|
| 12/11 | 10:00 | 12/12 01:33 |
| 12/12 | 10:00 | 12/13 00:24 |
| 12/13 | 10:00 | 23:26 |
| 12/14 | 10:00 | 12/15 00:46 |
| 12/15 | 10:00 | 12/16 05:07 |

做法：

- **主要**：Google Apps Script 每天 07:45–08:15 呼叫 workflow_dispatch（`scripts/apps-script-trigger.gs`）。用你自己的 Google 帳號，免費。你要做：
  1. GitHub → Settings → Developer settings → Fine-grained tokens → 新增：Repository access 選 `Podcast-digest` 和 `Solomon` 兩個，權限開 **Actions: Read and write** 和 **Contents: Read-only**，期限一年。同一把也存成 repo secret `SOLOMON_REPO_TOKEN`（第 9 節）。
  2. 到 script.google.com 新增專案，貼上 `scripts/apps-script-trigger.gs`。
  3. 專案設定 → 指令碼屬性 → 新增 `GITHUB_TOKEN`，值貼上剛剛的 token。
  4. 執行一次 `setup()`（第一次會要你授權），之後每天自動觸發；想馬上測就執行 `runNow()`。
- **保底**：workflow 自己排 06:23 和 07:47 兩次。GitHub 準時的話 06:23 就寄出；延遲的話由 Apps Script 先寄。`state.json` 記「今天寄過了」，同一天不會重複寄。
- 寄送整個流程約 5–8 分鐘（含 Solomon），所以 08:00 觸發大約 08:10 收到。

## 6. 成本

| 項目 | 用量 | 費用 |
|---|---|---|
| Claude | 0（不再每天跑 Claude 排程寫早報） | 0 |
| Gemini 2.5 Flash（備援 2.5 Flash-Lite） | 每天 4 次呼叫，每次約 3–6 千 token 輸入、1–2 千輸出 | 免費額度內（免費層有每日次數上限，見 [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)；若用付費價約每天不到 US$0.02，未確認最新價格：[Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)） |
| GitHub Actions | 公開 repo | 免費 |
| LINE | 每天 1 則額度（一則左右滑的四張卡） | 台灣輕用量方案每月 200 則免費，一個月約 30 則 |
| Gmail、Discord | SMTP、webhook | 免費 |

注意：Gemini 免費層的資料可能被 Google 用來改善產品（Google 條款），內容都是公開新聞，影響不大。

## 7. 和既有東西的關係

- **每天 20:00 寄到你信箱的「每日 AI 金融科技新聞」**：從你自己的信箱寄給自己的 AI 整理信（看起來是你某個 AI 工具的排程，我無法確認是哪個），每天 5–8 則（Reuters、TechCrunch、中央社等）。現在 AI 早報隔天早上會讀它（第 4.1 節），所以晚上那封你可以不用看。
- **股癌、通勤十分鐘各自的通知信**：照舊（`daily.yml` 沒改寄送行為，只多存一份摘要給早報）。因為 GitHub 排程延遲，新一集通常隔天早報才出現。之後若你只想收早報，可以把 `daily.yml` 的寄送關掉，由早報 workflow 一起處理。
- **現在 08:25 的 Claude「時事早報」排程**：這個 PR 合併、試過幾天沒問題後，再由你決定要不要停掉（停掉就不再每天花 Claude token，也不再更新 Claude Doc「時事早報全文」）。
- 舊的 `brief.yml`（repository_dispatch）保留，不影響。

## 8. 安全

- repo 和 Actions log 是公開的：程式只印「哪個來源抓到幾則、寄出沒有」，不印早報內容。
- 試跑的預覽 artifact 公開 repo 登入 GitHub 的人都能下載，所以預覽不放 Solomon 內容，3 天後自動刪除。
- Solomon 用的 token 只要 Solomon 的 Contents 唯讀；checkout 時不留憑證（`persist-credentials: false`）。Solomon 的 log 只留警告層級。
- 信箱應用程式密碼只存在 repo secret；IMAP 只讀、不標已讀。外洩的話到 Google 帳戶的應用程式密碼頁刪掉即可。
- 節目摘要放在 Actions cache，不 commit 進 repo。
- Apps Script 的 token 只開一個 repo 的 Actions 權限，外洩最多只能觸發 workflow。

## 9. 你要做的事

1. 合併 PR。
2. 建一把 fine-grained token（第 5 節第 1 步，Podcast-digest 的 Actions 讀寫 + Solomon 的 Contents 唯讀），然後：
   - 存成這個 repo 的 secret `SOLOMON_REPO_TOKEN`（Settings → Secrets and variables → Actions → New repository secret）。
   - 照第 5 節設定 Apps Script，貼同一把 token。
3. muse 信件：到 Google 帳戶 → 安全性 → 兩步驟驗證要開著 → 搜尋「應用程式密碼」→ 新增一組（名稱例如 podcast-digest），然後新增兩個 repo secret：`MAIL_IMAP_USER`（muse 寄信的那個 Gmail 地址）、`MAIL_IMAP_APP_PASSWORD`（16 碼密碼）。
4. 試跑幾天沒問題後，決定要不要停掉 08:25 的 Claude 早報排程。
