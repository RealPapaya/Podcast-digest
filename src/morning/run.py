# -*- coding: utf-8 -*-
"""
每日早報：金融、時事、AI、全球四份，送到 Gmail、LINE、Discord。

整個流程在這個 repo 的 GitHub Actions 裡跑，不經過 Claude，不花 Claude 的 token：
  1. 抓新聞（RSS、鉅亨網 API）、行情（yfinance、證交所）、GitHub Trending、Podcast 摘要、
     muse 每天寄的整理信（IMAP）、Solomon 盤前快報（同一個 Actions 先跑）
  2. 每份早報呼叫一次 Gemini 挑重點寫摘要（免費額度內）；失敗就寄標題清單
  3. 用 brief_notify 的版面寄出：Email 每份一封、Discord 每份一則、LINE 每份一則
     （LINE 一次推送多則只算 1 則額度）

用法：
  python -m src.morning.run                # 正式寄出（今天寄過就略過）
  python -m src.morning.run --dry-run      # 只產生預覽到 brief_preview/，並檢查 LINE 格式，不寄
  python -m src.morning.run --force        # 今天寄過也再寄一次
  python -m src.morning.run --only ai      # 只做其中一份

說明見 docs/brief-redesign-plan.md。
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from src import brief_notify as bn
from src.morning import compose, sources
from src.morning.sources import TPE

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
logging.getLogger("matplotlib").setLevel(logging.ERROR)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
log = logging.getLogger("morning")

CONFIG_FILE = Path("briefs.json")
STATE_FILE = Path("state.json")
PREVIEW_DIR = Path("brief_preview")
LINE_MESSAGE_MAX_BYTES = 28_000  # 單則 Flex 上限 30KB
LINE_MAX_MESSAGES = 5  # 一次推送最多 5 則


# ── 各區塊 ──────────────────────────────────────────────────────


def _arrow(pct) -> str:
    if pct is None:
        return ""
    return f"▲{pct:.2f}%" if pct > 0 else f"▼{abs(pct):.2f}%" if pct < 0 else "－0.00%"


def market_section() -> tuple:
    """(section, chart)：行情和三大法人，純數字，不用 AI。"""
    snap = sources.fetch_market_snapshot()
    inst = sources.fetch_twse_institutional()
    items = []
    for s in snap:
        fmt = f"{s['close']:,.3f}" if s["symbol"] == "TWD=X" else f"{s['close']:,.2f}"
        items.append({"title": f"{s['name']} {fmt} {_arrow(s['pct'])}", "source": f"收盤 {s['date']} · Yahoo Finance"})
    if inst:
        order = ["外資", "投信", "自營商", "合計"]
        parts = [f"{k} {inst['net'][k]:+,.1f} 億" for k in order if k in inst["net"]]
        items.append({"title": "三大法人買賣超：" + "，".join(parts),
                      "url": "https://www.twse.com.tw/zh/trading/foreign/bfi82u.html",
                      "source": f"{inst['date']} · 臺灣證券交易所"})
    chart = None
    pts = [s for s in snap if s["symbol"] != "TWD=X" and s["pct"] is not None]
    if len(pts) >= 3:
        chart = {
            "title": "最近一個交易日漲跌幅",
            "type": "bar",
            "unit": "%",
            "labels": [s["name"] for s in pts],
            "series": [{"name": "漲跌幅", "values": [round(s["pct"], 2) for s in pts]}],
            "source_name": "Yahoo Finance",
            "source_url": "https://finance.yahoo.com/markets/",
            "note": "各市場最近一個收盤日和前一日相比。",
        }
    section = {"topic": "盤前數字", "items": items} if items else None
    return section, chart


def gooaye_section(d: dict) -> dict:
    dg, ep = d["digest"], d["episode"]
    url = ep.get("link", "")
    items = []
    mo = dg.get("market_outlook") or {}
    if mo.get("stance") or mo.get("description"):
        items.append({"title": f"大盤看法：{mo.get('stance', '')}", "url": url, "summary": mo.get("description", "")})
    for s in (dg.get("stocks") or [])[:4]:
        items.append({"title": f"{s.get('name', '')} {s.get('ticker', '')}｜{s.get('stance', '')}".strip(),
                      "url": url, "summary": str(s.get("description", ""))[:160]})
    return {"topic": f"股癌 {ep.get('ep_number', '')}（{ep.get('date', '')}）".strip(),
            "items": items, "note": "主持人觀點整理，不是投資建議。完整筆記另有一封股癌 Email。"}


def knowledge_section(d: dict, show_name: str) -> dict:
    dg, ep = d["digest"], d["episode"]
    url = ep.get("link", "")
    items = [{"title": ep.get("title", "")[:80], "url": url, "source": ep.get("date", ""),
              "summary": str(dg.get("summary", ""))[:260]}]
    for kp in (dg.get("key_points") or [])[:3]:
        items.append({"title": kp.get("title") or kp.get("content", "")[:30], "summary": kp.get("content", "")})
    return {"topic": f"{show_name}最新一集", "items": items}


def news_sections(brief: dict, items: list) -> list:
    cats = brief.get("categories") or []
    if not cats:
        return [{"topic": "新聞重點", "items": items}] if items else []
    groups = {c: [] for c in cats}
    other = []
    for it in items:
        (groups[it["category"]] if it.get("category") in groups else other).append(it)
    out = [{"topic": c, "items": v} for c, v in groups.items() if v]
    if other:
        out.append({"topic": "其他", "items": other})
    return out


# ── 組一份早報 ───────────────────────────────────────────────────


def build_brief(cfg: dict, brief: dict, shows: dict, today: str) -> dict:
    log.info(f"{brief['emoji']} {brief['name']}")
    sections, charts, failed = [], [], []

    if brief.get("market"):
        sec, chart = market_section()
        if sec:
            sections.append(sec)
        if chart:
            charts.append(chart)

    candidates, failed = sources.collect_news(brief.get("feeds", []), cfg.get("news_hours", 30))
    for spec in brief.get("mail_sources", []):
        try:
            got = sources.fetch_mail_items(spec)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ {spec['name']} 讀取失敗：{type(exc).__name__}")
            got = None
            failed.append(spec["name"])
        if got:
            seen = {c["url"].split("?")[0] for c in got}
            candidates = got + [c for c in candidates if c["url"].split("?")[0] not in seen]
    headline, items, used_ai = compose.summarize(brief, candidates, cfg.get("gemini_models", []))
    news = news_sections(brief, items)

    pods = []
    for sid in brief.get("podcasts", []):
        d = sources.load_podcast_digest(sid)
        if not d:
            log.info(f"   ℹ️ {shows.get(sid, sid)}：最近 4 天沒有新一集的摘要")
            continue
        pods.append(gooaye_section(d) if d.get("type") == "investing" else knowledge_section(d, shows.get(sid, sid)))

    # 金融：盤前數字 → 股癌 → 新聞；其他：新聞 → Podcast
    sections += pods + news if brief.get("market") else news + pods

    if brief.get("solomon"):
        text = sources.fetch_solomon(os.environ.get("SOLOMON_BRIEF_FILE", "").strip())
        if text:
            sections.append({"topic": "SOLOMON", "text": text[:3500]})
        else:
            failed.append("Solomon")

    if brief.get("github_trending"):
        try:
            repos = sources.fetch_github_trending()
            log.info(f"   📥 GitHub Trending：{len(repos)} 個")
            if repos:
                sections.append({"topic": "GitHub Trending", "items": repos})
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ GitHub Trending 讀取失敗：{type(exc).__name__}")
            failed.append("GitHub Trending")

    creators = []
    for c in brief.get("creators", []):
        try:
            ep = sources.fetch_creator_latest(c)
            if ep:
                creators.append(ep)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ {c['name']} 讀取失敗：{type(exc).__name__}")
            failed.append(c["name"])
    if creators:
        sections.append({"topic": "創作者解說", "items": creators,
                         "note": "創作者的解讀和觀點，不是一手新聞；事實以上面的新聞來源為準。"})

    if not headline:
        headline = next((it["title"] for s in sections for it in s.get("items", [])), "今天沒有抓到內容")
    footer = ("新聞摘要由 Gemini 依 RSS 標題和摘要整理" if used_ai else "今天 AI 摘要沒跑成，以下是原始標題") + \
             "，Podcast-digest 自動寄送。"
    if failed:
        footer += f" 今天讀不到：{'、'.join(dict.fromkeys(failed))}。"
    return {
        "id": brief["id"],
        "name": brief["name"],
        "emoji": brief["emoji"],
        "date": today,
        "headline": headline,
        "sections": [s for s in sections if s.get("items") or s.get("text")],
        "charts": charts,
        "footer": footer,
    }


# ── 寄送 ────────────────────────────────────────────────────────


def build_line_messages(payloads: list) -> list:
    """每份早報一則 Flex 訊息；一次推送最多 5 則，整次只算 1 則額度。"""
    msgs = []
    for p in payloads[:LINE_MAX_MESSAGES]:
        msg = None
        for n in (4, 3, 2, 1):
            msg = bn.build_line_flex(p, n)
            if len(json.dumps(msg, ensure_ascii=False).encode("utf-8")) <= LINE_MESSAGE_MAX_BYTES:
                break
        msgs.append(msg)
    return msgs


def send_line(payloads: list):
    import requests

    token, user_id = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN"), os.environ.get("LINE_USER_ID")
    if not token or not user_id:
        log.info("LINE 沒設定，略過")
        return None
    msgs = build_line_messages(payloads)
    try:
        resp = requests.post(bn.LINE_API_URL, timeout=15, json={"to": user_id, "messages": msgs},
                             headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    except requests.RequestException as exc:
        log.error(f"❌ LINE 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code == 200:
        log.info(f"✅ LINE 已推送 {len(msgs)} 則（一次推送，算 1 則額度）")
        return True
    log.error(f"❌ LINE 推送失敗 HTTP {resp.status_code}：{resp.text[:300]}")
    return False


def deliver(payloads: list) -> dict:
    results = {"gmail": [], "discord": []}
    for p in payloads:
        charts = bn.render_charts(p)
        results["gmail"].append(bn.send_gmail(p, charts))
        results["discord"].append(bn.send_discord(p, charts))
    results["line"] = [send_line(payloads)]
    return results


def dry_run(payloads: list) -> None:
    from src.notify import validate_line

    # 公開 repo 的 artifact 登入 GitHub 的人都能下載，所以預覽不放 Solomon 的內容
    payloads = [{**p, "sections": [{**s, "text": "（試跑預覽不放 Solomon 內容）"} if s.get("topic") == "SOLOMON" else s
                                   for s in p["sections"]]} for p in payloads]
    for p in payloads:
        out = PREVIEW_DIR / p["id"]
        out.mkdir(parents=True, exist_ok=True)
        charts = bn.render_charts(p)
        for i, ch in enumerate(charts):
            (out / f"chart{i}.png").write_bytes(ch["png"])
        (out / "email.html").write_text(bn.render_email_html(p, charts, img_src=lambda i: f"chart{i}.png"), encoding="utf-8")
        (out / "discord.json").write_text(json.dumps(bn.build_discord(p, charts), ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "payload.json").write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
    msgs = build_line_messages(payloads)
    (PREVIEW_DIR / "line.json").write_text(json.dumps(msgs, ensure_ascii=False, indent=2), encoding="utf-8")
    validate_line(msgs)
    log.info(f"預覽已寫到 {PREVIEW_DIR}/")


# ── 主程式 ───────────────────────────────────────────────────────


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)

    today = datetime.now(TPE).strftime("%Y-%m-%d")
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    if not args.dry_run and not args.force and state.get("morning_brief", {}).get("last_sent") == today:
        log.info(f"✅ {today} 的早報已經寄過，略過（要重寄用 --force）")
        return 0

    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    shows = {s["id"]: s["name"] for s in json.loads(Path("shows.json").read_text(encoding="utf-8"))["shows"]}
    briefs = [b for b in cfg["briefs"] if not args.only or b["id"] == args.only]
    payloads = [build_brief(cfg, b, shows, today) for b in briefs]

    if args.dry_run:
        dry_run(payloads)
        return 0

    results = deliver(payloads)
    flat = {k: v for k, v in results.items()}
    ok = [k for k, v in flat.items() if any(r is True for r in v)]
    failed = [k for k, v in flat.items() if any(r is False for r in v)]
    log.info(f"完成：成功 {ok or '無'}，失敗 {failed or '無'}")
    if ok:
        state.setdefault("morning_brief", {})["last_sent"] = today
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
