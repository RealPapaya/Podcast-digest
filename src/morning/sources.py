# -*- coding: utf-8 -*-
"""
早報的資料來源。全部是免費、免登入、不花 AI token 的取得方式：
RSS、鉅亨網公開 API、GitHub Trending 頁面、yfinance、證交所公開資料、Podcast 摘要。

安全：repo 和 Actions log 是公開的，這裡的 log 只印「來源名稱、抓到幾則」，不印內容。
每個來源失敗都只記一行警告，不讓整份早報失敗。
"""

import calendar
import html
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests

log = logging.getLogger("morning")

TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (compatible; podcast-digest-morning-brief/1.0; +https://github.com/RealPapaya/Podcast-digest)"
TIMEOUT = 20
DIGESTS_DIR = Path(".digests")


def _get(url: str, **kw) -> requests.Response:
    resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT, **kw)
    resp.raise_for_status()
    return resp


def _clean(text: str, n: int = 300) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def _safe_url(url) -> str:
    url = url.strip() if isinstance(url, str) else ""
    return url if url.startswith("https://") or url.startswith("http://") else ""


# ── 新聞 ─────────────────────────────────────────────────────────


def fetch_rss(name: str, url: str, since: datetime, limit: int = 25) -> list:
    import feedparser

    resp = _get(url)
    feed = feedparser.parse(resp.content)
    out = []
    for e in feed.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        ts = datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc) if t else None
        if ts and ts < since:
            continue
        link = _safe_url(e.get("link"))
        title = _clean(e.get("title", ""), 160)
        if not title or not link:
            continue
        out.append({
            "source": name,
            "title": title,
            "url": link,
            "snippet": _clean(e.get("summary", ""), 280),
            "published": ts.astimezone(TPE).strftime("%m/%d %H:%M") if ts else "",
        })
        if len(out) >= limit:
            break
    return out


def fetch_cnyes(name: str, category: str, since: datetime, limit: int = 25) -> list:
    """鉅亨網新聞列表（Solomon 的新聞 fetcher 用的同一個公開 API）。"""
    url = f"https://api.cnyes.com/media/api/v1/newslist/category/{category}"
    data = _get(url, params={"limit": 30}).json()
    out = []
    for it in (data.get("items") or {}).get("data") or []:
        ts = datetime.fromtimestamp(int(it.get("publishAt") or 0), tz=timezone.utc)
        if ts < since:
            continue
        news_id = it.get("newsId")
        if not news_id or not it.get("title"):
            continue
        out.append({
            "source": name,
            "title": _clean(it["title"], 160),
            "url": f"https://news.cnyes.com/news/id/{news_id}",
            "snippet": _clean(it.get("summary") or "", 280),
            "published": ts.astimezone(TPE).strftime("%m/%d %H:%M"),
        })
        if len(out) >= limit:
            break
    return out


def collect_news(feeds: list, hours: int) -> tuple:
    """回傳 (候選新聞清單, 讀不到的來源名稱)。同一網址只留一則。"""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    items, failed, seen = [], [], set()
    for f in feeds:
        name = f.get("name", "?")
        try:
            if f.get("type") == "cnyes":
                got = fetch_cnyes(name, f["category"], since)
            else:
                got = fetch_rss(name, f["url"], since)
            log.info(f"   📥 {name}：{len(got)} 則")
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ {name} 讀取失敗：{type(exc).__name__}")
            failed.append(name)
            continue
        for it in got:
            key = it["url"].split("?")[0]
            if key not in seen:
                seen.add(key)
                items.append(it)
    return items, failed


# ── GitHub Trending ─────────────────────────────────────────────


def fetch_github_trending(limit: int = 5) -> list:
    page = _get("https://github.com/trending", params={"since": "daily"}).text
    out = []
    for block in re.findall(r'<article class="Box-row">(.*?)</article>', page, re.S):
        m = re.search(r'<h2[^>]*>\s*<a[^>]+href="/([^"/]+/[^"/]+)"', block)
        if not m:
            continue
        repo = m.group(1)
        desc = re.search(r'<p class="col-9[^"]*">(.*?)</p>', block, re.S)
        lang = re.search(r'itemprop="programmingLanguage">([^<]+)<', block)
        today = re.search(r"([\d,]+)\s+stars today", block)
        meta = " · ".join(x for x in [
            lang.group(1).strip() if lang else "",
            f"今天 +{today.group(1)} ⭐" if today else "",
        ] if x)
        out.append({
            "title": repo,
            "url": f"https://github.com/{repo}",
            "source": meta or "GitHub",
            "summary": _clean(desc.group(1), 200) if desc else "",
        })
        if len(out) >= limit:
            break
    return out


# ── 市場數字（和 Solomon 盤前快報同一批資料源：yfinance、證交所） ─────

MARKET_TICKERS = [
    ("^TWII", "加權指數"),
    ("^SOX", "費城半導體"),
    ("^GSPC", "S&P 500"),
    ("^IXIC", "那斯達克"),
    ("^DJI", "道瓊"),
    ("TSM", "台積電 ADR"),
    ("NVDA", "NVIDIA"),
    ("TWD=X", "美元/台幣"),
]


def fetch_market_snapshot() -> list:
    """[{name, close, pct, date}]，抓不到的略過。"""
    import yfinance as yf

    out = []
    for symbol, name in MARKET_TICKERS:
        try:
            hist = yf.Ticker(symbol).history(period="7d", auto_adjust=False)
            closes = hist["Close"].dropna()
            if len(closes) < 2:
                continue
            last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
            out.append({
                "name": name,
                "symbol": symbol,
                "close": last,
                "pct": (last / prev - 1) * 100 if prev else None,
                "date": closes.index[-1].strftime("%m/%d"),
            })
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ 行情 {symbol} 讀取失敗：{type(exc).__name__}")
    log.info(f"   📥 行情：{len(out)}/{len(MARKET_TICKERS)} 檔")
    return out


def fetch_twse_institutional() -> Optional[dict]:
    """證交所三大法人買賣金額（最近一個交易日，往回找 6 天）。單位：億元。"""
    for back in range(0, 7):
        day = datetime.now(TPE) - timedelta(days=back)
        try:
            data = _get("https://www.twse.com.tw/rwd/zh/fund/BFI82U",
                        params={"response": "json", "type": "day", "dayDate": day.strftime("%Y%m%d")}).json()
        except Exception as exc:  # noqa: BLE001
            log.warning(f"   ⚠️ 三大法人讀取失敗：{type(exc).__name__}")
            return None
        rows = data.get("data") or []
        if data.get("stat") != "OK" or not rows:
            time.sleep(1)
            continue
        net = {}
        for r in rows:
            label = str(r[0])
            try:
                val = float(str(r[3]).replace(",", "")) / 1e8
            except (ValueError, IndexError):
                continue
            if label.startswith("外資及陸資"):
                net["外資"] = val
            elif label.startswith("投信"):
                net["投信"] = val
            elif label.startswith("自營商"):
                net["自營商"] = net.get("自營商", 0) + val
            elif label.startswith("合計"):
                net["合計"] = val
        if net:
            log.info("   📥 三大法人：OK")
            return {"date": day.strftime("%m/%d"), "net": net}
    return None


# ── Podcast ────────────────────────────────────────────────────


def load_podcast_digest(show_id: str, max_age_hours: int = 72) -> Optional[dict]:
    """main.py 處理完一集會存 .digests/<id>.json（由 Actions cache 帶到這裡）。只取最近的。"""
    path = DIGESTS_DIR / f"{show_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        saved = datetime.fromisoformat(data["saved_at"])
    except Exception:  # noqa: BLE001
        return None
    if datetime.now(timezone.utc) - saved > timedelta(hours=max_age_hours):
        return None
    return data


def fetch_creator_latest(creator: dict, hours: int = 24 * 8) -> Optional[dict]:
    """創作者 Podcast 最新一集（只讀節目標題和說明，不下載音檔、不花 token）。"""
    import feedparser

    from src.fetch_podcast import get_rss_url

    rss = get_rss_url(creator.get("apple_id", ""), creator.get("fallback_rss", ""))
    feed = feedparser.parse(_get(rss).content)
    if not feed.entries:
        return None

    def _ts(entry):
        t = entry.get("published_parsed") or entry.get("updated_parsed")
        return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc) if t else None

    # RSS 不一定照時間排，取最新的一集
    e = max(feed.entries, key=lambda x: _ts(x) or datetime.min.replace(tzinfo=timezone.utc))
    ts = _ts(e)
    if ts and datetime.now(timezone.utc) - ts > timedelta(hours=hours):
        log.info(f"   ℹ️ {creator['name']}：最近 {hours // 24} 天沒有新一集")
        return None
    link = _safe_url(e.get("link")) or _safe_url(feed.feed.get("link"))
    return {
        "title": _clean(e.get("title", ""), 120),
        "url": link,
        "source": f"{creator['name']} · {ts.astimezone(TPE).strftime('%m/%d') if ts else ''}".strip(" ·"),
        "summary": _clean(e.get("summary", ""), 220),
    }


# ── SOLOMON ─────────────────────────────────────────────────────


def fetch_solomon(url: str) -> Optional[str]:
    """
    讀 Solomon 在你電腦上產出的晨報／盤前快報。Solomon 跑在你的電腦（D:\\Google AI\\Solomon），
    雲端讀不到本機檔案，所以要由 Solomon 把當天的文字放到一個「秘密 Gist」，這裡讀它的 raw 網址。
    沒設定 SOLOMON_BRIEF_URL 就回 None。只接受 gist.githubusercontent.com。
    """
    if not url.startswith("https://gist.githubusercontent.com/"):
        log.warning("   ⚠️ SOLOMON_BRIEF_URL 要是 https://gist.githubusercontent.com/ 開頭，略過")
        return None
    try:
        text = _get(url).text.strip()
    except Exception as exc:  # noqa: BLE001
        log.warning(f"   ⚠️ Solomon 讀取失敗：{type(exc).__name__}")
        return None
    today = datetime.now(TPE).strftime("%Y-%m-%d")
    if today not in text[:300]:
        log.info("   ℹ️ Solomon 今天的內容還沒上傳（開頭找不到今天日期），略過")
        return None
    log.info("   📥 Solomon：OK")
    return text
