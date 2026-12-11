# -*- coding: utf-8 -*-
"""
brief_notify.py
把「時事早報」推送到 Gmail 和 LINE。固定流程，不呼叫任何 AI。

用法：
    python src/brief_notify.py <payload.json>            # 寄出
    python src/brief_notify.py <payload.json> --dry-run  # 只產生內容到 ./brief_preview/，不寄

payload 格式見 docs/brief-payload.example.json 和 docs/brief-delivery-plan.md。

安全：這個 repo 是公開的，Actions log 也是公開的。
這支程式只印出「寄了沒、HTTP 狀態」，不印早報內容。
"""

import html
import json
import logging
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("brief")

LINE_API_URL = "https://api.line.me/v2/bot/message/push"
LINE_TEXT_LIMIT = 5000


# ── 讀取與檢查 payload ───────────────────────────────────────────

def load_payload(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # repository_dispatch 的整包事件也接受
    if "client_payload" in data:
        data = data["client_payload"]
    if not data.get("date") or not data.get("sections"):
        raise ValueError("payload 缺少 date 或 sections")
    return data


def _safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if url.startswith("https://") or url.startswith("http://") else ""


# ── Email ────────────────────────────────────────────────────────

def render_email_html(brief: dict) -> str:
    e = html.escape
    date = e(brief["date"])
    headline = e(brief.get("headline", ""))
    doc_url = _safe_url(brief.get("doc_url", ""))

    parts = [
        '<div style="font-family:-apple-system,\'Segoe UI\',\'Noto Sans TC\',\'Microsoft JhengHei\',sans-serif;'
        'max-width:680px;margin:0 auto;color:#111827;line-height:1.6;">',
        f'<div style="background:#111827;color:#fff;padding:20px 24px;border-radius:10px 10px 0 0;">'
        f'<div style="font-size:13px;color:#9ca3af;">時事早報 · {date}</div>'
        f'<div style="font-size:20px;font-weight:700;margin-top:6px;">{headline}</div></div>',
        '<div style="padding:8px 24px 24px;border:1px solid #e5e7eb;border-top:none;border-radius:0 0 10px 10px;">',
    ]

    for section in brief.get("sections", []):
        items = section.get("items", [])
        if not items:
            continue
        parts.append(
            f'<h2 style="font-size:17px;margin:24px 0 8px;padding-bottom:4px;border-bottom:2px solid #e5e7eb;">'
            f'{e(section.get("topic", ""))}</h2>'
        )
        for it in items:
            title = e(it.get("title", ""))
            url = _safe_url(it.get("url", ""))
            title_html = (
                f'<a href="{e(url)}" style="color:#1d4ed8;text-decoration:none;">{title}</a>' if url else title
            )
            parts.append('<div style="margin:12px 0 16px;">')
            parts.append(f'<div style="font-weight:700;font-size:15px;">{title_html}</div>')
            if it.get("source"):
                parts.append(f'<div style="font-size:12px;color:#6b7280;">{e(it["source"])}</div>')
            if it.get("summary"):
                parts.append(f'<div style="font-size:14px;margin-top:4px;">{e(it["summary"])}</div>')
            if it.get("why"):
                parts.append(
                    f'<div style="font-size:13px;color:#374151;background:#f9fafb;border-left:3px solid #9ca3af;'
                    f'padding:6px 10px;margin-top:6px;">對你：{e(it["why"])}</div>'
                )
            parts.append("</div>")
        if section.get("note"):
            parts.append(f'<div style="font-size:13px;color:#6b7280;">{e(section["note"])}</div>')

    for_channels = brief.get("for_channels") or []
    if for_channels:
        parts.append('<h2 style="font-size:17px;margin:24px 0 8px;padding-bottom:4px;border-bottom:2px solid #e5e7eb;">給其他頻道</h2><ul style="padding-left:20px;font-size:14px;">')
        parts.extend(f"<li>{e(x)}</li>" for x in for_channels)
        parts.append("</ul>")

    if doc_url:
        parts.append(
            f'<p style="margin-top:24px;font-size:14px;">完整版和圖表：'
            f'<a href="{e(doc_url)}" style="color:#1d4ed8;">時事早報全文</a></p>'
        )
    parts.append('<p style="font-size:12px;color:#9ca3af;margin-top:16px;">由 Claude 整理，Podcast-digest 自動寄送</p>')
    parts.append("</div></div>")
    return "".join(parts)


def render_plain_text(brief: dict, link_note: str = "") -> str:
    lines = [f"📰 時事早報 {brief['date']}"]
    if brief.get("headline"):
        lines.append(brief["headline"])
    for section in brief.get("sections", []):
        items = section.get("items", [])
        if not items:
            continue
        lines.append("")
        lines.append(f"【{section.get('topic', '')}】")
        for it in items:
            line = f"• {it.get('title', '')}"
            if it.get("summary"):
                line += f"：{it['summary']}"
            lines.append(line)
            if it.get("why"):
                lines.append(f"  → {it['why']}")
    for_channels = brief.get("for_channels") or []
    if for_channels:
        lines.append("")
        lines.append("【給其他頻道】")
        lines.extend(f"• {x}" for x in for_channels)
    if link_note:
        lines.append("")
        lines.append(link_note)
    return "\n".join(lines)


def send_gmail(brief: dict) -> bool:
    user = os.environ.get("GMAIL_USER")
    password = os.environ.get("GMAIL_APP_PASSWORD")
    recipients = [r.strip() for r in os.environ.get("RECIPIENT_EMAIL", user or "").split(",") if r.strip()]
    if not user or not password or not recipients:
        log.warning("Gmail 沒設定，略過")
        return False

    subject = f"時事早報 {brief['date']}"
    if brief.get("headline"):
        subject += f"｜{brief['headline']}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"時事早報 <{user}>"
    msg["To"] = ", ".join(recipients)
    doc_url = _safe_url(brief.get("doc_url", ""))
    msg.attach(MIMEText(render_plain_text(brief, f"完整版：{doc_url}" if doc_url else ""), "plain", "utf-8"))
    msg.attach(MIMEText(render_email_html(brief), "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(user, password)
            server.sendmail(user, recipients, msg.as_string())
        log.info(f"✅ Email 已寄出（{len(recipients)} 位收件人）")
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("❌ Gmail 登入失敗，請檢查應用程式密碼")
    except Exception as exc:  # noqa: BLE001
        log.error(f"❌ Email 寄送失敗：{type(exc).__name__}")
    return False


# ── LINE ─────────────────────────────────────────────────────────

def build_line_text(brief: dict) -> str:
    text = render_plain_text(brief, "完整版和原文連結在 Email 📧")
    if len(text) > LINE_TEXT_LIMIT:
        text = text[: LINE_TEXT_LIMIT - 20].rstrip() + "\n…（完整版看 Email）"
    return text


def send_line(brief: dict) -> bool:
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN")
    user_id = os.environ.get("LINE_USER_ID")
    if not token or not user_id:
        log.warning("LINE 沒設定，略過")
        return False

    payload = {"to": user_id, "messages": [{"type": "text", "text": build_line_text(brief)}]}
    try:
        resp = requests.post(
            LINE_API_URL,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=15,
        )
    except requests.RequestException as exc:
        log.error(f"❌ LINE 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code == 200:
        log.info("✅ LINE 已推送（1 則）")
        return True
    # 錯誤訊息只印 LINE 回的說明，不印早報內容
    log.error(f"❌ LINE 推送失敗 HTTP {resp.status_code}：{resp.text[:200]}")
    return False


# ── 主程式 ───────────────────────────────────────────────────────

SENDERS = {
    "gmail": send_gmail,
    "line": send_line,
    # 之後加 telegram、discord、notion 等，照同樣的形式：有設定才寄，沒設定就略過
}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    brief = load_payload(argv[1])

    if "--dry-run" in argv:
        out = Path("brief_preview")
        out.mkdir(exist_ok=True)
        (out / "email.html").write_text(render_email_html(brief), encoding="utf-8")
        (out / "line.txt").write_text(build_line_text(brief), encoding="utf-8")
        log.info(f"預覽已寫到 {out}/（email.html、line.txt）")
        return 0

    results = {name: fn(brief) for name, fn in SENDERS.items()}
    ok = [n for n, r in results.items() if r]
    log.info(f"完成：成功 {ok or '無'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
