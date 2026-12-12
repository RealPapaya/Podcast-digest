# 開源撞題調查：Podcast-digest

> 2026-12-12 調查。星數與狀態來自各專案 GitHub 頁面、PyPI 或作者部落格的快取版本，可能落後幾週。

## 結論

**沒有找到一個成熟開源專案完整做到「多節目 → AI 摘要（投資筆記 / 知識摘要兩種格式）→ 免費 GitHub Actions 排程 → Gmail + LINE + Discord 推送」。** 相近的專案各做其中一段。**建議繼續自己做**，可借鏡轉錄與搜尋的做法。

## 撞題專案

| 專案 | 規模 | 做到哪一段 | 值得借鏡 |
|---|---|---|---|
| [cast2md](https://pypi.org/project/cast2md/) | MIT，2026.8.0 版 | RSS 下載 → 轉錄 → Web UI / CLI / REST / MCP；全文與語意搜尋（pgvector） | **先找現成逐字稿**（Podcasting 2.0 transcript 或 Pocket Casts 自動逐字稿），沒有才自己轉錄，省成本；本機 faster-whisper；MCP 讓 Claude 查歷史集數 |
| [TL;DL](https://github.com/rianvdm/tldl) | v2.5.0（2026-08），授權未標 | 轉錄 → 摘要 → Email 摘要（Postmark）→ RSS | 每集「導言 + 金句」的 Email 版型 |
| [Podly Pure Podcasts](https://github.com/jdrbc/podly_pure_podcasts) | 約 527 星，MIT | Whisper 轉錄 + LLM 標記廣告 → 產生無廣告 RSS | 用 LLM 標出廣告段落，摘要前可先剔除業配，減少 token 與雜訊 |

## 你的獨特之處

- 兩種摘要格式（股癌式投資筆記、知識類重點）與多節目設定 `shows.json`。
- Gemini 直接聽音檔，加上 Claude → OpenAI → Gemini 容錯。
- 全部跑在 GitHub Actions，推送 Gmail、LINE（多集合併成一則省額度）、Discord。

## 建議借鏡

1. 轉錄前先檢查 RSS 有沒有 `podcast:transcript`（cast2md 做法），有就跳過音檔，零成本。
2. 摘要前剔除廣告段落（Podly 做法）。
3. 累積的逐字稿 / 摘要可以加一個簡單搜尋或 MCP，讓之後能問「上個月提過哪些個股」。

## 來源

- cast2md：<https://pypi.org/project/cast2md/>
- TL;DL：<https://elezea.com/2026/08/tldl-v2-5-0/>
- Podly：<https://github.com/jdrbc/podly_pure_podcasts>
