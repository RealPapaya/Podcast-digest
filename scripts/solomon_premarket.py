# -*- coding: utf-8 -*-
"""
在 GitHub Actions 裡跑 Solomon 的盤前快報，給金融早報用。

morning-brief.yml 會先用 SOLOMON_REPO_TOKEN 把私人 repo RealPapaya/Solomon checkout 到 _solomon/，
在那個資料夾裡執行這支程式：
  1. 跑 Solomon 的 run_morning（補抓前一晚公布的法人、融資、美股收盤，重建台股日報）
  2. 用 Solomon 的 render_premarket 排成盤前快報純文字，寫到第一個參數指定的檔案
不呼叫 Solomon 自己的 Discord／Email 推播（由早報統一寄送），也不呼叫任何 LLM。

雲端第一次跑時資料庫是空的。Solomon 預設會回補一年的全市場資料，要跑好幾個小時，
所以這裡把回補天數壓到 SOLOMON_BACKFILL_DAYS（預設 10 天）；資料夾由 actions/cache 保留，之後每天只補新的。
公開 repo 的 log 誰都看得到，所以只印字數，不印內容。
"""
import json
import logging
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")

import solomon.jobs.sync as sync  # noqa: E402

N = int(os.environ.get("SOLOMON_BACKFILL_DAYS", "10"))
for table in (sync._BACKFILL_DAYS, sync._MARKET_BACKFILL_DAYS):
    for key in table:
        table[key] = min(table[key], N)
# 盤前快報用不到 ETF 持股、新聞、董監持股、集保週報，這幾個每天要打上百個請求，略過省時間
_SKIP = ("news", "director_holding", "tdcc_weekly")
sync._DIRECT_DATASETS = tuple(d for d in sync._DIRECT_DATASETS if not d.startswith("etf_") and d not in _SKIP)

from solomon.data.store import ParquetStore  # noqa: E402
from solomon.jobs.morning import run_morning  # noqa: E402
from solomon.jobs.premarket import _load_report, render_premarket  # noqa: E402


def main(out_path: str) -> int:
    store = ParquetStore()
    today = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y-%m-%d")
    run_morning(store=store, today=today)
    ctx_file = store.root.parent / "briefs" / f"context-{today}.json"
    ctx = json.loads(ctx_file.read_text(encoding="utf-8"))
    text = render_premarket(ctx, _load_report(ctx.get("latest_tw_report")))
    # 雲端沒有 Claude 晨報，Solomon 預設的「Claude 晨報沒有產出」提示換成雲端版說明
    text = text.replace("（今天的 Claude 晨報沒有產出，這是只有數字的保底版）", "（Solomon 在雲端跑的數字版，不做推論）")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Solomon 盤前快報：{len(text)} 字")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
