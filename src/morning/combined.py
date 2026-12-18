# -*- coding: utf-8 -*-
"""
把四份早報（金融、時事、AI、全球）合成一份寄出：
  - Email：一封信，分四段
  - Discord：一則訊息（每段一張卡，加上盤前圖表）
  - LINE：一則 Flex 訊息（左右滑的四張卡，整則只算 1 則額度）

內容還是每份各自呼叫一次 Gemini 整理（run.build_brief），這裡只管排版和寄送。
"""

import html
import json
import logging
import os
import smtplib
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

from src import brief_notify as bn

log = logging.getLogger("morning")

NAME = "每日早報"
EMOJI = "🗞️"
_PART_COLORS = ["#2563eb", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#db2777"]
_DISCORD_COLORS = [0x2563EB, 0x16A34A, 0x9333EA, 0xEA580C, 0x0891B2, 0xDB2777]
LINE_BUBBLE_MAX_BYTES = 10_000   # 每張卡控制在 10KB，四張加起來遠低於 Flex 上限
DISCORD_TOTAL = 5800              # Discord 一則訊息所有卡片文字上限 6000，留點空間
DISCORD_DESC_LIMIT = 4000


def _short(name: str) -> str:
    return name.replace("早報", "").strip() or name


def combine(payloads: list, today: str) -> dict:
    """四份 payload → 一份合併 payload。"""
    parts = [p for p in payloads if p.get("sections")]
    failed = list(dict.fromkeys(f for p in payloads for f in p.get("failed", [])))
    used_ai = any(p.get("used_ai") for p in payloads)
    footer = ("新聞摘要由 Gemini 依 RSS 標題和摘要整理" if used_ai else "今天 AI 摘要沒跑成，以下是原始標題") + \
             "，Podcast-digest 自動寄送。"
    if failed:
        footer += f" 今天讀不到：{'、'.join(failed)}。"
    headline = next((p["headline"] for p in parts if p.get("headline")), "今天沒有抓到內容")
    return {
        "name": NAME,
        "emoji": EMOJI,
        "date": today,
        "headline": headline,
        "parts": [{"name": _short(p["name"]), "emoji": p["emoji"], "headline": p.get("headline", ""),
                   "sections": p["sections"], "charts": p.get("charts", [])} for p in parts],
        "footer": footer,
    }


def render_charts(c: dict) -> list:
    """把各段的圖表畫成 PNG（目前只有金融有盤前圖），回傳 [(段落序號, chart)]。"""
    out = []
    for i, part in enumerate(c["parts"]):
        if part["charts"]:
            for ch in bn.render_charts({"charts": part["charts"]}):
                out.append((i, ch))
    return out[: bn.MAX_CHARTS]


# ── Email ───────────────────────────────────────────────────────


def _email_section(section: dict) -> list:
    e = html.escape
    p = [f'<h3 style="font-size:15px;margin:20px 0 4px;color:#374151;">{e(section.get("topic", ""))}</h3>']
    for it in bn._items(section):
        url = bn._safe_url(it.get("url"))
        title = e(it["title"])
        title_html = f'<a href="{e(url)}" style="color:#1d4ed8;text-decoration:none;">{title}</a>' if url else title
        p.append('<div style="margin:8px 0 14px;">')
        p.append(f'<div style="font-weight:700;font-size:15px;">{title_html}</div>')
        meta = []
        if it.get("source"):
            meta.append(e(it["source"]))
        if url:
            meta.append(f'<a href="{e(url)}" style="color:#6b7280;">閱讀原文 →</a>')
        if meta:
            p.append(f'<div style="font-size:12px;color:#6b7280;margin-top:2px;">{" · ".join(meta)}</div>')
        if it.get("summary"):
            p.append(f'<div style="font-size:14px;margin-top:6px;color:#1f2937;">{e(it["summary"])}</div>')
        p.append("</div>")
    if section.get("text"):
        for para in str(section["text"]).split("\n\n"):
            p.append(f'<p style="font-size:14px;color:#1f2937;white-space:pre-line;margin:8px 0;">{e(para)}</p>')
    if section.get("note"):
        p.append(f'<div style="font-size:12px;color:#9ca3af;">{e(section["note"])}</div>')
    return p


def render_email_html(c: dict, charts: list, img_src=lambda i: f"cid:chart{i}") -> str:
    e = html.escape
    p = [
        f'<div style="font-family:{bn._FONT};max-width:680px;margin:0 auto;color:#111827;line-height:1.65;">',
        '<div style="background:#111827;color:#fff;padding:22px 24px;border-radius:12px 12px 0 0;">'
        f'<div style="font-size:13px;color:#9ca3af;letter-spacing:.5px;">{e(EMOJI)} {e(NAME)} · {e(c["date"])}</div>'
        f'<div style="font-size:21px;font-weight:700;margin-top:6px;">{e(c["headline"])}</div></div>',
        '<div style="padding:4px 24px 24px;border:1px solid #e5e7eb;border-top:none;border-radius:0 0 12px 12px;">',
        f'<p style="font-size:13px;color:#6b7280;margin:14px 0 0;">今天四段：'
        f'{e(" · ".join(pt["emoji"] + " " + pt["name"] for pt in c["parts"]))}</p>',
    ]
    for i, part in enumerate(c["parts"]):
        color = _PART_COLORS[i % len(_PART_COLORS)]
        p.append(f'<div style="margin:30px 0 4px;padding:10px 14px;border-left:5px solid {color};background:#f9fafb;'
                 f'border-radius:6px;"><div style="font-size:18px;font-weight:700;color:{color};">'
                 f'{e(part["emoji"])} {e(part["name"])}</div>')
        if part["headline"]:
            p.append(f'<div style="font-size:14px;color:#374151;margin-top:2px;">{e(part["headline"])}</div>')
        p.append("</div>")
        for n, (pi, ch) in enumerate(charts):
            if pi != i:
                continue
            ct = ch["chart"]
            p.append(f'<img src="{img_src(n)}" alt="{e(ct["title"])}" style="width:100%;max-width:640px;'
                     f'border:1px solid #f3f4f6;border-radius:8px;margin-top:10px;">')
            cap = e(ct.get("note", ""))
            src_name, src_url = e(ct.get("source_name", "")), bn._safe_url(ct.get("source_url"))
            if src_name or src_url:
                src = f'<a href="{e(src_url)}" style="color:#6b7280;">{src_name or "資料來源"}</a>' if src_url else src_name
                cap = f"{cap}　資料來源：{src}" if cap else f"資料來源：{src}"
            if cap:
                p.append(f'<div style="font-size:12px;color:#6b7280;margin:4px 0 12px;">{cap}</div>')
        for section in part["sections"]:
            if bn._items(section) or section.get("text"):
                p.extend(_email_section(section))
    p.append(f'<p style="font-size:12px;color:#9ca3af;margin-top:24px;">{e(c["footer"])}</p>')
    p.append("</div></div>")
    return "".join(p)


def render_plain_text(c: dict) -> str:
    lines = [f"{NAME} {c['date']}", c["headline"]]
    for part in c["parts"]:
        lines += ["", f"==== {part['emoji']} {part['name']} ====", part["headline"]]
        for section in part["sections"]:
            items = bn._items(section)
            if not items and not section.get("text"):
                continue
            lines += ["", f"【{section.get('topic', '')}】"]
            if section.get("text"):
                lines.append(str(section["text"]))
            for it in items:
                lines.append(f"• {it['title']}" + (f"（{it['source']}）" if it.get("source") else ""))
                if it.get("summary"):
                    lines.append(f"  {it['summary']}")
                if bn._safe_url(it.get("url")):
                    lines.append(f"  {it['url']}")
    lines += ["", c["footer"]]
    return "\n".join(lines)


def build_email(c: dict, charts: list, sender: str, recipients: list) -> MIMEMultipart:
    root = MIMEMultipart("related")
    root["Subject"] = f"{NAME} {c['date']}｜{c['headline']}"
    root["From"] = f"{NAME} <{sender}>"
    root["To"] = ", ".join(recipients)
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(render_plain_text(c), "plain", "utf-8"))
    alt.attach(MIMEText(render_email_html(c, charts), "html", "utf-8"))
    root.attach(alt)
    for n, (_, ch) in enumerate(charts):
        img = MIMEImage(ch["png"], "png")
        img.add_header("Content-ID", f"<chart{n}>")
        img.add_header("Content-Disposition", "inline", filename=f"chart{n}.png")
        root.attach(img)
    return root


def send_gmail(c: dict, charts: list):
    user = os.environ.get("GMAIL_USER")
    password = os.environ.get("GMAIL_APP_PASSWORD")
    recipients = [r.strip() for r in os.environ.get("RECIPIENT_EMAIL", user or "").split(",") if r.strip()]
    if not user or not password or not recipients:
        log.info("Gmail 沒設定，略過")
        return None
    msg = build_email(c, charts, user, recipients)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(user, password)
            server.sendmail(user, recipients, msg.as_string())
        log.info(f"✅ Email 已寄出 1 封（{len(recipients)} 位收件人，{len(charts)} 張圖）")
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("❌ Gmail 登入失敗，請檢查應用程式密碼")
    except Exception as exc:  # noqa: BLE001
        log.error(f"❌ Email 寄送失敗：{type(exc).__name__}")
    return False


# ── Discord：一則訊息 ───────────────────────────────────────────


def _discord_part_desc(part: dict, per_section: int, with_links: bool, text_len: int) -> str:
    lines = []
    if part["headline"]:
        lines += [f"*{part['headline']}*", ""]
    for section in part["sections"]:
        items = bn._items(section)
        if not items and not section.get("text"):
            continue
        lines.append(f"**{section.get('topic', '') or '其他'}**")
        for it in items[:per_section]:
            title = it["title"].replace("[", "［").replace("]", "］")
            url = bn._safe_url(it.get("url"))
            lines.append(f"• [{title}]({url})" if url and with_links else f"• {title}")
        if section.get("text") and text_len:
            lines.append(bn._clip_text(section["text"], text_len))
        lines.append("")
    return "\n".join(lines).strip()[:DISCORD_DESC_LIMIT]


def build_discord(c: dict, charts: list) -> dict:
    embeds = []
    for per_section, with_links, text_len in ((3, True, 400), (2, True, 300), (2, False, 300),
                                              (1, True, 200), (1, False, 150), (1, False, 0)):
        embeds = [{"title": f"{EMOJI} {NAME} · {c['date']}"[:256], "description": c["headline"][:DISCORD_DESC_LIMIT],
                   "color": 0x111827}]
        for i, part in enumerate(c["parts"]):
            embeds.append({"title": f"{part['emoji']} {part['name']}"[:256], "color": _DISCORD_COLORS[i % 6],
                           "description": _discord_part_desc(part, per_section, with_links, text_len) or "今天沒有內容"})
        for n, (_, ch) in enumerate(charts):
            ct = ch["chart"]
            embeds.append({"title": ct["title"][:256], "color": 0x6B7280, "image": {"url": f"attachment://chart{n}.png"}})
        embeds.append({"description": c["footer"][:500], "color": 0x111827})
        total = sum(len(x.get("title", "")) + len(x.get("description", "")) for x in embeds)
        if total <= DISCORD_TOTAL:
            break
    return {"username": NAME, "embeds": embeds[:10], "allowed_mentions": {"parse": []}}


def send_discord(c: dict, charts: list):
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        log.info("Discord 沒設定，略過")
        return None
    if not (url.startswith("https://discord.com/api/webhooks/") or url.startswith("https://discordapp.com/api/webhooks/")):
        log.error("❌ DISCORD_WEBHOOK_URL 格式不對（要是 https://discord.com/api/webhooks/...）")
        return False
    payload = build_discord(c, charts)
    try:
        if charts:
            files = {f"files[{n}]": (f"chart{n}.png", ch["png"], "image/png") for n, (_, ch) in enumerate(charts)}
            resp = requests.post(url, data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                                 files=files, timeout=20)
        else:
            resp = requests.post(url, json=payload, timeout=20)
    except requests.RequestException as exc:
        log.error(f"❌ Discord 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code in (200, 204):
        log.info(f"✅ Discord 已推送 1 則（{len(payload['embeds'])} 張卡，{len(charts)} 張圖）")
        return True
    log.error(f"❌ Discord 推送失敗 HTTP {resp.status_code}：{resp.text[:300]}")
    return False


# ── LINE：一則 Flex（左右滑的四張卡） ─────────────────────────


def _bubble(part: dict, date: str) -> dict:
    for n in (3, 2, 1):
        bubble = bn.build_line_flex({**part, "name": part["name"], "date": date}, n)["contents"]
        bubble["header"]["contents"][0]["text"] = f"{part['emoji']} {part['name']} · {bn._short_date(date)}"
        if len(json.dumps(bubble, ensure_ascii=False).encode("utf-8")) <= LINE_BUBBLE_MAX_BYTES:
            break
    bubble["size"] = "mega"
    return bubble


def build_line_message(c: dict) -> dict:
    bubbles = [_bubble(part, c["date"]) for part in c["parts"]][:12]
    alt = f"{NAME} {bn._short_date(c['date'])}：{c['headline']}"[:400]
    return {"type": "flex", "altText": alt, "contents": {"type": "carousel", "contents": bubbles}}


def send_line(c: dict):
    token, user_id = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN"), os.environ.get("LINE_USER_ID")
    if not token or not user_id:
        log.info("LINE 沒設定，略過")
        return None
    msg = build_line_message(c)
    try:
        resp = requests.post(bn.LINE_API_URL, timeout=15, json={"to": user_id, "messages": [msg]},
                             headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    except requests.RequestException as exc:
        log.error(f"❌ LINE 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code == 200:
        log.info(f"✅ LINE 已推送 1 則（{len(msg['contents']['contents'])} 張卡左右滑）")
        return True
    log.error(f"❌ LINE 推送失敗 HTTP {resp.status_code}：{resp.text[:300]}")
    return False
