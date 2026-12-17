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
import os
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


def load_podcast_digest(show_id: str, max_age_hours: int = 100) -> Optional[dict]:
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


def fetch_solomon(path: str) -> Optional[str]:
    """
    讀 Solomon 在 Actions 裡跑出來的盤前快報（morning-brief.yml 先 checkout RealPapaya/Solomon、
    跑 scripts/solomon_premarket.py，把結果寫到 SOLOMON_BRIEF_FILE）。沒有檔案就回 None。
    """
    if not path:
        return None
    f = Path(path)
    if not f.exists():
        log.info("   ℹ️ Solomon 今天沒有產出（沒設定 SOLOMON_REPO_TOKEN 或執行失敗），略過")
        return None
    text = f.read_text(encoding="utf-8").strip()
    if not text:
        return None
    log.info("   📥 Solomon：OK")
    return text


# ── 信箱（muse 的每日整理信）───────────────────────────────────


_URL_RE = re.compile(r"https?://[^\s)）>\]】]+")
_ITEM_HEAD_RE = re.compile(r"^\s*(?:\d+\s*[.、．)]|[-•●■◆])\s*")
_FIELD_RE = re.compile(r"^\s*(摘要|來源|為什麼重要|原文連結|原文|連結|發布日期)\s*[：:]\s*(.*)$")


def _mail_text(msg) -> str:
    """取信件的純文字內容；只有 HTML 就粗略去掉標籤。"""

    plain, html = [], []
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        ctype = part.get_content_type()
        if part.get_filename():
            continue
        try:
            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        if ctype == "text/plain":
            plain.append(body)
        elif ctype == "text/html":
            html.append(body)
    if plain:
        return "\n".join(plain)
    text = "\n".join(html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text)
    text = re.sub(r'(?i)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"\2 \1", text)
    return re.sub(r"<[^>]+>", "", text)


def parse_mail_items(text: str, mail_name: str, published: str) -> list:
    """
    把整理信切成一則一則：每則以一個原文網址為界，往前找標題和「摘要／來源」欄位。
    信件內容只當資料用，裡面寫什麼都不會被當成指令執行。
    """
    lines = [ln.rstrip() for ln in text.replace("\r", "").split("\n")]
    items, block = [], []
    for ln in lines:
        block.append(ln)
        m = _URL_RE.search(ln)
        if not m:
            continue
        url = _safe_url(m.group(0).rstrip(".,，。"))
        fields, title_lines, leftover = {}, [], {}
        for b in block:
            fm = _FIELD_RE.match(b)
            if fm:
                # 有些信把「摘要」放在網址後面：標題出現前的欄位屬於上一則
                (fields if title_lines else leftover).setdefault(fm.group(1), fm.group(2).strip())
            elif b.strip() and not _URL_RE.search(b) and not set(b.strip()) <= set("-=—_*"):
                title_lines.append(b.strip())
        block = []
        if items and leftover.get("摘要") and not items[-1]["snippet"]:
            items[-1]["snippet"] = _clean(leftover["摘要"], 400)
        if not title_lines:
            fields = {**leftover, **fields}
        if not url or not title_lines:
            continue
        numbered = [t for t in title_lines if _ITEM_HEAD_RE.match(t)]
        title = _ITEM_HEAD_RE.sub("", numbered[-1] if numbered else title_lines[-1])
        source = fields.get("來源", "").split("｜")[0].split("，")[0].split(",")[0].strip()
        items.append({
            "title": _clean(title, 120),
            "url": url,
            "source": f"{mail_name}（{source}）" if source else mail_name,
            "published": published,
            "snippet": _clean(fields.get("摘要", "") + " " + fields.get("為什麼重要", ""), 400),
        })
    for b in block:  # 最後一則網址後面的摘要
        fm = _FIELD_RE.match(b)
        if fm and fm.group(1) == "摘要" and items and not items[-1]["snippet"]:
            items[-1]["snippet"] = _clean(fm.group(2), 400)
    return items


def fetch_mail_items(spec: dict) -> Optional[list]:
    """
    用 IMAP 讀信箱裡最新一封符合主旨的整理信（例如 muse 每天 20:00 寄的「每日 AI 金融科技新聞」）。
    需要 MAIL_IMAP_USER、MAIL_IMAP_APP_PASSWORD 兩個 secret（Gmail 應用程式密碼）。
    沒設定回 None；設定了但沒有信回 []。log 只寫封數和則數，不寫內容。
    """
    import email
    import imaplib
    from email.header import decode_header, make_header
    from email.utils import parsedate_to_datetime

    user = os.environ.get("MAIL_IMAP_USER", "").strip()
    password = os.environ.get("MAIL_IMAP_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not password:
        log.info(f"   ℹ️ 沒設定 MAIL_IMAP_USER／MAIL_IMAP_APP_PASSWORD，{spec['name']} 略過")
        return None
    since = datetime.now(timezone.utc) - timedelta(hours=spec.get("hours", 36))
    imap = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30)
    try:
        imap.login(user, password)
        imap.select('"[Gmail]/All Mail"', readonly=True)
        days = max(1, spec.get("hours", 36) // 24 + 1)
        typ, data = imap.search(None, "X-GM-RAW", f'"from:me newer_than:{days}d"')
        ids = (data[0] or b"").split()[-30:] if typ == "OK" else []
        best = None
        for mid in reversed(ids):
            typ, msg_data = imap.fetch(mid, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            subject = str(make_header(decode_header(msg.get("Subject", ""))))
            if spec["subject"] not in subject:
                continue
            try:
                ts = parsedate_to_datetime(msg.get("Date"))
            except Exception:  # noqa: BLE001
                continue
            if ts < since:
                continue
            if best is None or ts > best[0]:
                best = (ts, msg)
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass
    if not best:
        log.info(f"   📥 {spec['name']}：最近沒有新信")
        return []
    items = parse_mail_items(_mail_text(best[1]), spec["name"], best[0].astimezone(TPE).strftime("%m/%d %H:%M"))
    log.info(f"   📥 {spec['name']}：1 封，{len(items)} 則")
    return items
