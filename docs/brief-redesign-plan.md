# 每日早報改版：金融、時事、AI 三份，穩定送達、少花 token

> 2026-12-16。取代 `docs/brief-delivery-plan.md` 的送達方式。程式在同一個 PR。

## 1. 結論

- **整條流程搬進這個 repo 的 GitHub Actions**：抓資料、寫摘要、寄送都在 `morning-brief.yml` 裡做，不再經過 Claude 的雲端排程，所以不會再被「排程拿不到 repo 權限」擋住（12/12–12/16 每天失敗的原因）。
- **不花 Claude token**。摘要改用 Gemini，用 repo 裡本來就有的 `GOOGLE_API_KEY`，每天 3 次呼叫、總共約 1–2 萬 token，在免費額度內。Gemini 掛掉時改寄「標題＋原文連結」清單，照樣送達。
- **準時要靠外部觸發**：GitHub 自己的排程這兩週平均延遲 7–19 小時（股癌 workflow 排 10:00，實際 17:00–05:00 才跑），所以 08:00 由 Google Apps Script 按下 Run workflow；GitHub 排程只當保底，同一天只寄一次。
- **送達**：Gmail 三封、Discord 三則、LINE 一則（三張卡片的輪播，只用 1 則額度）。

## 2. 三份早報的內容與來源

| 早報 | 區塊 | 來源 | 取得方式 | 花 AI 嗎 |
|---|---|---|---|---|
| 💹 金融 | 盤前數字 | Yahoo Finance（加權、費半、S&P、那斯達克、道瓊、TSM ADR、NVDA、美元台幣）、證交所三大法人 | yfinance、證交所公開 JSON（和 Solomon 盤前快報同一批資料源） | 不花 |
| | 股癌最新一集 | 既有股癌 pipeline 的摘要 | `daily.yml` 處理完存 `.digests/`，用 Actions cache 交給早報 | 不另外花（沿用原本那次） |
| | 新聞重點 | 鉅亨網台股、國際股、中央社財經、Yahoo 股市、CNBC、Fed 新聞稿 | 鉅亨網公開 API（Solomon 也用）、RSS | Gemini 1 次 |
| | SOLOMON | 你電腦上 Solomon 的晨報或盤前快報 | 見第 4 節，需要你加一步 | 不花 |
| 🌏 時事 | 新聞重點 | 中央社政治、國際、兩岸、社會、生活，BBC 中文 | RSS | Gemini 1 次 |
| | 通勤十分鐘最新一集 | 既有 pipeline 的知識類摘要（PR #4 已加這個節目，Firstory 代管） | 同股癌 | 不另外花 |
| 🤖 AI | 依類別分組：模型與產品發布、公司與產業動態、政策與監管、台灣相關 | OpenAI、Google AI 官方部落格，TechCrunch AI、iThome、中央社科技、Simon Willison、Hacker News（250 分以上） | RSS | Gemini 1 次 |
| | GitHub Trending | github.com/trending 當日前 5 | 讀網頁 | 不花 |
| | 創作者解說 | 科技浪 Tech.wav（哈利說）最新一集標題和節目說明 | Podcast RSS（Firstory） | 不花 |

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
| Solomon | 跑在你電腦上，雲端讀不到本機檔案 | 第 4 節 |

上面新聞 RSS 的網址是依各站公開的 RSS 寫的，我在這邊的環境連不出去驗證；PR 的試跑會在 GitHub 上實際抓一次，讀不到的會列在信件底部，我再換。

## 4. SOLOMON 怎麼接

Solomon 在你電腦上每天會產出 `data/briefs/YYYY-MM-DD.md`（Claude 晨報）或 `premarket-YYYY-MM-DD.md`（08:20 機器人送的盤前快報），雲端讀不到。兩個做法：

1. **（建議）Solomon 把當天的文字更新到一個秘密 Gist**，早報讀它的 raw 網址。你要做：建一個秘密 Gist、建一個只有 gist 權限的 token 給 Solomon 用、把 raw 網址存成這個 repo 的 secret `SOLOMON_BRIEF_URL`。Solomon 那邊要加一個小指令（例如 `solomon push --gist`），我可以另外做。早報只讀開頭有當天日期的內容，避免寄到舊的。限制：你電腦要開著，Solomon 才產得出來；沒產出就略過這一區。
2. **只用雲端數字**：金融早報的「盤前數字」已經用和 Solomon 盤前快報同一批資料源（Yahoo Finance、證交所），差在沒有 Solomon 的預測帳本和策略訊號。

在你決定之前，金融早報先只放盤前數字，SOLOMON 區塊自動略過。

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
  1. GitHub → Settings → Developer settings → Fine-grained tokens → 新增：只選 `Podcast-digest` 這個 repo，權限只開 **Actions: Read and write**，期限一年。
  2. 到 script.google.com 新增專案，貼上 `scripts/apps-script-trigger.gs`。
  3. 專案設定 → 指令碼屬性 → 新增 `GITHUB_TOKEN`，值貼上剛剛的 token。
  4. 執行一次 `setup()`（第一次會要你授權），之後每天自動觸發；想馬上測就執行 `runNow()`。
- **保底**：workflow 自己排 06:23 和 07:47 兩次。GitHub 準時的話 06:23 就寄出；延遲的話由 Apps Script 先寄。`state.json` 記「今天寄過了」，同一天不會重複寄。
- 寄送整個流程約 3–5 分鐘，所以 08:00 觸發大約 08:05 收到。

## 6. 成本

| 項目 | 用量 | 費用 |
|---|---|---|
| Claude | 0（不再每天跑 Claude 排程寫早報） | 0 |
| Gemini 2.5 Flash（備援 2.5 Flash-Lite） | 每天 3 次呼叫，每次約 3–6 千 token 輸入、1–2 千輸出 | 免費額度內（免費層有每日次數上限，見 [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)；若用付費價約每天不到 US$0.02，未確認最新價格：[Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)） |
| GitHub Actions | 公開 repo | 免費 |
| LINE | 每天 1 則（三張卡片放同一則輪播） | 台灣輕用量方案每月 200 則免費，一個月約 30 則 |
| Gmail、Discord | SMTP、webhook | 免費 |

注意：Gemini 免費層的資料可能被 Google 用來改善產品（Google 條款），內容都是公開新聞，影響不大。

## 7. 和既有東西的關係

- **每天 20:00 寄到你信箱的「每日 AI 金融科技新聞」**：從你自己的信箱寄給自己的 AI 整理信（看起來是你某個 AI 工具的排程，我無法確認是哪個），每天 5–8 則（Reuters、TechCrunch、中央社等）。和新的早報內容會有重疊，但時間不同（晚上 vs 早上）。要不要停一邊由你決定；新早報先不讀它。
- **股癌、通勤十分鐘各自的通知信**：照舊（`daily.yml` 沒改寄送行為，只多存一份摘要給早報）。因為 GitHub 排程延遲，新一集通常隔天早報才出現。之後若你只想收早報，可以把 `daily.yml` 的寄送關掉，由早報 workflow 一起處理。
- **現在 08:25 的 Claude「時事早報」排程**：這個 PR 合併、試過幾天沒問題後，再由你決定要不要停掉（停掉就不再每天花 Claude token，也不再更新 Claude Doc「時事早報全文」）。
- 舊的 `brief.yml`（repository_dispatch）保留，不影響。

## 8. 安全

- repo 和 Actions log 是公開的：程式只印「哪個來源抓到幾則、寄出沒有」，不印早報內容。
- 試跑的預覽 artifact 公開 repo 登入 GitHub 的人都能下載，所以預覽不放 Solomon 內容，3 天後自動刪除。
- 節目摘要放在 Actions cache，不 commit 進 repo。
- Apps Script 的 token 只開一個 repo 的 Actions 權限，外洩最多只能觸發 workflow。

## 9. 你要做的事

1. 看過 PR 的試跑預覽後，合併 PR。
2. 照第 5 節設定 Apps Script（約 5 分鐘）。不設也會寄，只是時間看 GitHub 排程。
3. 決定 SOLOMON 用第 4 節哪個做法。
4. 試跑幾天沒問題後，決定要不要停掉 08:25 的 Claude 早報排程。
