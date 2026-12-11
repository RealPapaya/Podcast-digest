# -*- coding: utf-8 -*-
"""
fetch_podcast.py
抓取 Podcast RSS（節目清單見 shows.json），取得最新集資訊並下載音檔
"""

import re
import time
import logging
import requests
import feedparser
from pathlib import Path
from datetime import datetime
from typing import Optional

log = logging.getLogger(__name__)

# Apple Podcasts ID → feedUrl 查詢
APPLE_LOOKUP_URL = "https://itunes.apple.com/lookup?id={apple_id}&entity=podcast"

# 股癌預設值（沒有傳 show 時使用，維持舊行為）
GOOAYE_APPLE_ID = "1500839292"
# 備用 RSS（若 Apple API 失敗）
FALLBACK_RSS = "https://feed.firstory.me/rss/user/ckf1r1aze1bgh0873p38u1pb7"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; GooayeDigestBot/1.0)"
}


def get_rss_url(apple_id: str = GOOAYE_APPLE_ID, fallback: str = FALLBACK_RSS) -> str:
    """透過 Apple iTunes API 取得 RSS Feed URL，失敗時用備用 RSS"""
    if apple_id:
        try:
            resp = requests.get(APPLE_LOOKUP_URL.format(apple_id=apple_id), timeout=15)
            data = resp.json()
            if data.get("resultCount", 0) > 0:
                feed_url = data["results"][0].get("feedUrl", "")
                if feed_url:
                    log.info(f"RSS URL: {feed_url}")
                    if fallback and feed_url.rstrip("/") != fallback.rstrip("/"):
                        log.info(f"  （與 shows.json 的備用 RSS 不同：{fallback}）")
                    return feed_url
        except Exception as e:
            log.warning(f"Apple API 查詢失敗：{e}，使用備用 RSS")
    log.info(f"使用備用 RSS：{fallback}")
    return fallback


def fetch_latest_episode(show: Optional[dict] = None) -> Optional[dict]:
    """
    解析 RSS 取得最新集資訊
    show: shows.json 裡的一個節目（不給就是股癌）
    回傳 dict: {title, ep_number, guid, date, audio_url, link, description}
    """
    if show:
        rss_url = get_rss_url(show.get("apple_id", ""), show.get("fallback_rss", ""))
    else:
        rss_url = get_rss_url()
    if not rss_url:
        log.error("沒有可用的 RSS 網址")
        return None

    try:
        feed = feedparser.parse(rss_url)
    except Exception as e:
        log.error(f"RSS 解析錯誤：{e}")
        return None

    if not feed.entries:
        log.error("RSS 無內容")
        return None

    entry = feed.entries[0]  # 最新一集

    # 取得音檔 URL
    audio_url = None
    for link in entry.get("links", []):
        if link.get("type", "").startswith("audio"):
            audio_url = link["href"]
            break
    if not audio_url and hasattr(entry, "enclosures"):
        for enc in entry.enclosures:
            if "audio" in enc.get("type", ""):
                audio_url = enc.href
                break

    if not audio_url:
        log.error("找不到音檔 URL")
        return None

    # 解析日期
    pub_date = entry.get("published_parsed") or entry.get("updated_parsed")
    if pub_date:
        date_str = datetime(*pub_date[:6]).strftime("%Y-%m-%d")
    else:
        date_str = datetime.now().strftime("%Y-%m-%d")

    # 取得集數編號（如 EP653）
    ep_match = re.search(r"EP\s*\d+", entry.title, re.IGNORECASE)
    ep_number = ep_match.group(0).upper() if ep_match else "EP???"

    return {
        "title": entry.title,
        "ep_number": ep_number,
        "guid": entry.get("id", audio_url),
        "date": date_str,
        "audio_url": audio_url,
        "link": _episode_link(entry, feed),
        "description": entry.get("summary", "")[:500],
    }


def _episode_link(entry, feed) -> str:
    """單集網頁連結（RSS 的 link），沒有就用節目首頁"""
    link = entry.get("link", "")
    if isinstance(link, str) and link.startswith("http"):
        return link
    show_link = feed.feed.get("link", "") if hasattr(feed, "feed") else ""
    return show_link if isinstance(show_link, str) and show_link.startswith("http") else ""


def download_audio(url: str, output_dir: Path, name: str = "episode") -> Optional[Path]:
    """
    串流下載音檔，顯示進度
    回傳本地路徑
    """
    filename = output_dir / f"{name}.mp3"

    try:
        log.info(f"下載：{url}")
        with requests.get(url, stream=True, headers=HEADERS, timeout=60) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            last_log = 0

            with open(filename, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):  # 1MB chunks
                    f.write(chunk)
                    downloaded += len(chunk)
                    pct = (downloaded / total * 100) if total else 0
                    if pct - last_log >= 10:
                        log.info(f"  下載進度：{pct:.0f}% ({downloaded // 1024 // 1024}MB)")
                        last_log = pct

        log.info(f"✅ 音檔儲存至：{filename}")
        return filename

    except Exception as e:
        log.error(f"下載失敗：{e}")
        return None
