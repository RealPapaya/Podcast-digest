#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Podcast Digest Pipeline（多節目）
節目清單在 shows.json：
  - investing：股癌那套投資筆記（大盤、個股、族群、Q&A），寄送方式和以前一樣
  - knowledge：知識類摘要，同一次執行的集數合成一封 Email、一則 LINE、一則 Discord

用法：
  python main.py                  # 正式執行
  python main.py --check-feeds    # 只看各節目最新一集，不下載、不分析
  python main.py --dry-run        # 分析但不寄送、不更新 state.json，預覽寫到 preview/
  python main.py --show on-the-way-to-work --dry-run --force
"""

import os
import sys
import json
import logging
import argparse
from pathlib import Path
from typing import Optional

import dotenv

from src.fetch_podcast import fetch_latest_episode, download_audio
from src.transcribe import transcribe_audio
from src.analyze import analyze_audio_gemini, analyze_transcript, SYSTEM_PROMPT
from src.stock_data import enrich_stocks_with_data
from src.render import render_email_html
from src.notify import (
    send_gmail,
    send_line_message,
    send_email,
    push_line,
    validate_line,
    send_discord,
    build_discord_investing,
    _build_line_summary_card,
    _build_line_stocks_card,
)
from src import knowledge

dotenv.load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

SHOWS_FILE = Path("shows.json")
STATE_FILE = Path("state.json")
AUDIO_DIR = Path("audio")
PREVIEW_DIR = Path("preview")
AUDIO_DIR.mkdir(exist_ok=True)

# 舊版 state.json 只記股癌一集，搬到這個 id 底下
LEGACY_SHOW_ID = "gooaye"


# ── 設定與狀態 ────────────────────────────────────────────────────

def load_shows(only: Optional[str] = None) -> list:
    data = json.loads(SHOWS_FILE.read_text(encoding="utf-8"))
    shows = [s for s in data.get("shows", []) if s.get("enabled", True)]
    for s in shows:
        if s.get("type") not in ("investing", "knowledge"):
            raise ValueError(f"shows.json：{s.get('id')} 的 type 要是 investing 或 knowledge")
    if only:
        shows = [s for s in shows if s.get("id") == only]
        if not shows:
            raise ValueError(f"shows.json 找不到啟用中的節目：{only}")
    return shows


def load_state() -> dict:
    state = {}
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    if "shows" not in state:
        # 舊格式 {"last_processed_guid", "last_processed_title"} → 搬到股癌底下
        legacy = {k: state.pop(k) for k in ("last_processed_guid", "last_processed_title") if k in state}
        state["shows"] = {}
        if legacy.get("last_processed_guid"):
            state["shows"][LEGACY_SHOW_ID] = legacy
            log.info("🔁 state.json 已從單一節目格式轉成各節目分開記錄")
    return state


def save_state(state: dict):
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


DIGESTS_DIR = Path(".digests")


def save_digest(show: dict, episode: dict, digest: dict):
    """存最新一集的摘要給每日早報用（.digests/ 不進 git，由 Actions cache 帶到早報 workflow）。"""
    from datetime import datetime, timezone

    DIGESTS_DIR.mkdir(exist_ok=True)
    data = {
        "show_id": show["id"],
        "type": show["type"],
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "episode": {k: episode.get(k, "") for k in ("title", "ep_number", "date", "link", "guid")},
        "digest": digest,
    }
    (DIGESTS_DIR / f"{show['id']}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def mark_done(state: dict, show: dict, episode: dict):
    state["shows"][show["id"]] = {
        "last_processed_guid": episode["guid"],
        "last_processed_title": episode["title"],
    }


# ── 分析 ────────────────────────────────────────────────────────

def analyze_episode(show: dict, episode: dict, audio_path: Path) -> Optional[dict]:
    is_knowledge = show["type"] == "knowledge"
    prompt = knowledge.KNOWLEDGE_PROMPT if is_knowledge else SYSTEM_PROMPT
    name = show["name"]

    digest = None
    # 嘗試 1: Gemini 直接聆聽音檔
    if os.environ.get("GOOGLE_API_KEY"):
        log.info("🎧 嘗試 Gemini 直接聆聽音檔分析...")
        digest = analyze_audio_gemini(audio_path, episode, system_prompt=prompt, show_name=name)
        if is_knowledge:
            digest = knowledge.normalize(digest)

    # 嘗試 2: Whisper 轉錄 + 多 AI fallback（Claude → OpenAI → Gemini）
    if not digest:
        log.info("🎤 Gemini 音訊分析失敗，改用 Whisper 轉錄...")
        transcript = transcribe_audio(audio_path)
        if transcript:
            log.info("🤖 使用多 AI fallback 分析逐字稿 (Claude → OpenAI → Gemini)...")
            digest = analyze_transcript(transcript, episode, system_prompt=prompt, show_name=name)
            if is_knowledge:
                digest = knowledge.normalize(digest)
    return digest


# ── 寄送 ────────────────────────────────────────────────────────

def _write_preview(name: str, content) -> None:
    PREVIEW_DIR.mkdir(exist_ok=True)
    path = PREVIEW_DIR / name
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"👀 預覽：{path}")


def deliver_investing(show: dict, episode: dict, digest: dict, dry_run: bool):
    # 股票數據
    log.info("📊 獲取股價數據 (Price, P/E, RSI, 1M%)...")
    stocks = digest.get("stocks", [])
    if stocks:
        digest["stocks"] = enrich_stocks_with_data(stocks)
        log.info(f"✅ 已獲取 {len(stocks)} 檔個股數據")
    sector_stock_count = 0
    for sector in digest.get("sector_analysis", []):
        related = sector.get("related_stocks", [])
        if related:
            sector["related_stocks"] = enrich_stocks_with_data(related)
            sector_stock_count += len(related)
    if sector_stock_count > 0:
        log.info(f"✅ 已獲取 {sector_stock_count} 檔族群股票數據")

    log.info("🎨 渲染 Email HTML...")
    html_content = render_email_html(digest)
    discord_payloads = build_discord_investing(digest, episode, show["name"])

    if dry_run:
        _write_preview(f"{show['id']}.html", html_content)
        line_msgs = [_build_line_summary_card(digest), _build_line_stocks_card(digest)]
        _write_preview(f"{show['id']}-line.json", line_msgs)
        _write_preview(f"{show['id']}-discord.json", discord_payloads)
        validate_line(line_msgs)
        return

    log.info("📧 發送 Email...")
    send_gmail(html_content, digest)
    log.info("📱 發送 LINE 訊息...")
    send_line_message(digest)
    send_discord(discord_payloads)


def deliver_knowledge(items: list, dry_run: bool):
    html_content = knowledge.render_email_html(items)
    line_msg = knowledge.build_line_message(items)
    discord_payloads = knowledge.build_discord(items)

    if dry_run:
        _write_preview("knowledge.html", html_content)
        _write_preview("knowledge-line.json", [line_msg])
        _write_preview("knowledge-discord.json", discord_payloads)
        _write_preview("knowledge-digest.json", [
            {"show": it["show"]["id"], "episode": it["episode"]["title"], "digest": it["digest"]} for it in items
        ])
        validate_line([line_msg])
        return

    log.info(f"📧 發送知識類 Email（{len(items)} 集）...")
    send_email(knowledge.email_subject(items), html_content, knowledge.render_plain_text(items))
    log.info("📱 發送知識類 LINE（1 則）...")
    push_line([line_msg])
    send_discord(discord_payloads)


# ── 主流程 ───────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Podcast Digest Pipeline")
    parser.add_argument("--force", action="store_true", help="強制重新處理已處理過的集數（忽略 state.json）")
    parser.add_argument("--dry-run", action="store_true", help="分析但不寄送、不更新 state.json，預覽寫到 preview/")
    parser.add_argument("--check-feeds", action="store_true", help="只列出各節目最新一集，不下載、不分析")
    parser.add_argument("--show", default="", help="只跑 shows.json 裡這個 id 的節目")
    args = parser.parse_args()

    log.info("🎙️  Podcast Digest Pipeline 啟動")
    if args.force:
        log.info("⚡ 強制模式：將重新處理已處理過的集數")
    if args.dry_run:
        log.info("🧪 Dry-run：不寄送、不更新 state.json")

    shows = load_shows(args.show or None)
    state = load_state()
    failures = 0
    knowledge_items = []  # [{show, episode, digest}]

    for show in shows:
        log.info("═" * 50)
        log.info(f"📻 節目：{show['name']}（{show['id']}，{show['type']}）")

        episode = fetch_latest_episode(show)
        if not episode:
            log.error(f"{show['name']}：無法取得 Podcast 資訊")
            failures += 1
            continue
        log.info(f"📻 最新集：{episode['title']} ({episode['date']})")
        if episode.get("link"):
            log.info(f"🔗 單集連結：{episode['link']}")

        last = state["shows"].get(show["id"], {})
        if args.check_feeds:
            log.info(f"   上次處理：{last.get('last_processed_title') or '（還沒處理過）'}")
            continue
        if not args.force and episode["guid"] == last.get("last_processed_guid"):
            log.info("✅ 此集已處理過，略過")
            continue

        log.info("⬇️  下載音檔...")
        audio_path = download_audio(episode["audio_url"], AUDIO_DIR, name=show["id"])
        if not audio_path:
            log.error(f"{show['name']}：音檔下載失敗")
            failures += 1
            continue

        try:
            digest = analyze_episode(show, episode, audio_path)
        finally:
            audio_path.unlink(missing_ok=True)

        if not digest:
            log.error(f"❌ {show['name']}：所有 AI 分析方式都失敗")
            failures += 1
            continue
        log.info("✅ AI 分析完成")
        if not args.dry_run:
            save_digest(show, episode, digest)

        if show["type"] == "investing":
            deliver_investing(show, episode, digest, args.dry_run)
            mark_done(state, show, episode)
        else:
            knowledge_items.append({"show": show, "episode": episode, "digest": digest})

    if knowledge_items:
        log.info("═" * 50)
        deliver_knowledge(knowledge_items, args.dry_run)
        for it in knowledge_items:
            mark_done(state, it["show"], it["episode"])

    if args.dry_run or args.check_feeds:
        log.info("🧪 未更新 state.json")
    else:
        save_state(state)

    if failures:
        log.error(f"⚠️  有 {failures} 個節目處理失敗")
        sys.exit(1)
    log.info("🎉 完成！")


if __name__ == "__main__":
    main()
