# -*- coding: utf-8 -*-
"""
knowledge.py
知識類節目（如通勤十分鐘）的摘要格式：
這集在講什麼、3–5 個重點、金句、提到的書或人、可以做的一件事。

同一次執行的所有知識類集數合成：一封 Email（每集一段）、
一則 LINE 訊息（carousel，每集一張卡）、一則 Discord 訊息（每集一張 embed），
省 LINE 每月免費額度。
"""

import html
import logging
from typing import Optional

log = logging.getLogger(__name__)

KNOWLEDGE_PROMPT = """你是 Podcast 內容整理員，幫忙把一集知識類 Podcast 整理成好讀的筆記。

請確保：
1. 完全使用繁體中文（書名、人名可保留原文）
2. 只寫節目裡真的講到的內容，不要自行補充或評論
3. 只輸出合法 JSON，不要加 markdown 符號或說明文字

JSON 格式：
{
  "summary": "這集在講什麼（150–250 字，講清楚主題、來龍去脈和主持人的結論）",
  "key_points": [
    {"title": "重點標題（15 字以內）", "content": "說明（80 字以內）"}
  ],
  "quotes": ["節目中的金句，盡量貼近原話（50 字以內）"],
  "mentions": [
    {"type": "書 | 人 | 作品 | 其他", "name": "名稱", "note": "在節目中的脈絡（30 字以內）"}
  ],
  "action": "聽完可以做的一件事（一句話，具體可行，40 字以內）"
}

注意：
- key_points 3–5 個
- quotes 1–3 句；真的沒有就給空陣列
- mentions 列出節目裡提到的書、人、作品；沒有就給空陣列
- action 要從節目內容延伸，不要寫成空泛的勵志話
"""


# ── 資料整理 ─────────────────────────────────────────────────────

def normalize(digest: Optional[dict]) -> Optional[dict]:
    """檢查 AI 回傳的格式，補齊欄位；summary 和 key_points 都沒有就當失敗"""
    if not isinstance(digest, dict):
        return None
    out = {
        "summary": str(digest.get("summary") or "").strip(),
        "key_points": [],
        "quotes": [],
        "mentions": [],
        "action": str(digest.get("action") or "").strip(),
    }
    for kp in digest.get("key_points") or []:
        if isinstance(kp, dict) and (kp.get("title") or kp.get("content")):
            out["key_points"].append({
                "title": str(kp.get("title") or "").strip(),
                "content": str(kp.get("content") or "").strip(),
            })
        elif isinstance(kp, str) and kp.strip():
            out["key_points"].append({"title": "", "content": kp.strip()})
    out["key_points"] = out["key_points"][:5]
    out["quotes"] = [str(q).strip() for q in (digest.get("quotes") or []) if str(q).strip()][:3]
    for m in digest.get("mentions") or []:
        if isinstance(m, dict) and m.get("name"):
            out["mentions"].append({
                "type": str(m.get("type") or "其他").strip(),
                "name": str(m.get("name")).strip(),
                "note": str(m.get("note") or "").strip(),
            })
    if not out["summary"] and not out["key_points"]:
        log.warning("知識類摘要缺 summary 和 key_points，視為失敗")
        return None
    return out


def _clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _safe_url(url: str) -> str:
    return url if isinstance(url, str) and url.startswith("https://") else ""


# ── Email ────────────────────────────────────────────────────────

def email_subject(items: list) -> str:
    if len(items) == 1:
        it = items[0]
        return f"🎧 {it['show']['name']}｜{_clip(it['episode']['title'], 40)}"
    names = "、".join(dict.fromkeys(it["show"]["name"] for it in items))
    return f"🎧 Podcast 筆記 {len(items)} 集｜{names}"


def _render_episode_section(item: dict) -> str:
    show, ep, d = item["show"], item["episode"], item["digest"]
    link = _safe_url(ep.get("link", ""))
    title_html = _esc(ep.get("title", ""))
    if link:
        title_html = f'<a href="{_esc(link)}" style="color:#111827;text-decoration:none;">{title_html}</a>'

    points = "".join(
        f'<li style="margin-bottom:10px;line-height:1.6;">'
        f'{"<b>" + _esc(kp["title"]) + "</b>：" if kp["title"] else ""}{_esc(kp["content"])}</li>'
        for kp in d["key_points"]
    )
    quotes = "".join(
        f'<div style="margin:8px 0;padding:12px 16px;background:#fefce8;border-left:3px solid #eab308;'
        f'border-radius:0 8px 8px 0;font-size:14px;color:#854d0e;line-height:1.6;">💬 {_esc(q)}</div>'
        for q in d["quotes"]
    )
    mentions = "".join(
        f'<li style="margin-bottom:6px;line-height:1.6;"><span style="display:inline-block;padding:1px 6px;'
        f'border-radius:4px;background:#ede9fe;color:#6d28d9;font-size:12px;margin-right:6px;">{_esc(m["type"])}</span>'
        f'<b>{_esc(m["name"])}</b>{"：" + _esc(m["note"]) if m["note"] else ""}</li>'
        for m in d["mentions"]
    )
    h = lambda t: f'<h3 style="font-size:15px;color:#111827;margin:20px 0 8px;">{t}</h3>'
    parts = [
        f'<div style="font-size:12px;color:#6b7280;">{_esc(show["name"])} · {_esc(ep.get("date", ""))}</div>',
        f'<h2 style="font-size:19px;margin:6px 0 14px;line-height:1.4;">{title_html}</h2>',
    ]
    if d["summary"]:
        parts += [h("📝 這集在講什麼"), f'<p style="font-size:14px;color:#374151;line-height:1.8;margin:0;">{_esc(d["summary"])}</p>']
    if points:
        parts += [h("📌 重點"), f'<ol style="font-size:14px;color:#374151;padding-left:20px;margin:0;">{points}</ol>']
    if quotes:
        parts += [h("💡 金句"), quotes]
    if mentions:
        parts += [h("📚 提到的書和人"), f'<ul style="font-size:14px;color:#374151;padding-left:20px;margin:0;">{mentions}</ul>']
    if d["action"]:
        parts += [h("✅ 可以做的一件事"),
                  f'<div style="padding:12px 16px;background:#f0fdf4;border-radius:8px;font-size:14px;color:#166534;line-height:1.6;">{_esc(d["action"])}</div>']
    if link:
        parts.append(f'<p style="margin:18px 0 0;"><a href="{_esc(link)}" style="display:inline-block;padding:8px 16px;'
                     f'background:#111827;color:#fff;border-radius:6px;text-decoration:none;font-size:13px;">▶ 收聽這集</a></p>')
    return ('<div style="background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:24px;margin-bottom:20px;">'
            + "".join(parts) + "</div>")


def render_email_html(items: list) -> str:
    sections = "".join(_render_episode_section(it) for it in items)
    return f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,'PingFang TC','Noto Sans TC','Microsoft JhengHei',sans-serif;color:#111827;">
<div style="max-width:680px;margin:0 auto;padding:24px 16px;">
  <div style="font-size:22px;font-weight:700;margin-bottom:4px;">🎧 Podcast 筆記</div>
  <div style="font-size:13px;color:#6b7280;margin-bottom:20px;">{len(items)} 集 · AI 整理，內容以節目為準</div>
  {sections}
</div></body></html>"""


def render_plain_text(items: list) -> str:
    lines = []
    for it in items:
        d = it["digest"]
        lines.append(f"{it['show']['name']}｜{it['episode']['title']}")
        if d["summary"]:
            lines.append(d["summary"])
        for i, kp in enumerate(d["key_points"], 1):
            lines.append(f"{i}. {kp['title']}：{kp['content']}" if kp["title"] else f"{i}. {kp['content']}")
        if d["action"]:
            lines.append(f"可以做的一件事：{d['action']}")
        if _safe_url(it["episode"].get("link", "")):
            lines.append(it["episode"]["link"])
        lines.append("")
    return "\n".join(lines)


# ── LINE（一則 carousel，每集一張卡）──────────────────────────────

def _line_text(text: str, **kw) -> Optional[dict]:
    text = (text or "").strip()
    if not text:  # LINE 不接受空字串
        return None
    return {"type": "text", "text": text, "wrap": True, **kw}


def _line_bubble(item: dict) -> dict:
    show, ep, d = item["show"], item["episode"], item["digest"]
    body = [
        _line_text("📝 這集在講什麼", size="sm", weight="bold", color="#111827"),
        _line_text(_clip(d["summary"], 160), size="sm", color="#374151", margin="sm"),
    ]
    if d["key_points"]:
        body.append({"type": "separator", "margin": "lg", "color": "#e5e7eb"})
        body.append(_line_text("📌 重點", size="sm", weight="bold", color="#111827", margin="lg"))
        for i, kp in enumerate(d["key_points"], 1):
            body.append(_line_text(f"{i}. {_clip(kp['title'] or kp['content'], 40)}", size="sm", color="#374151", margin="sm"))
    if d["action"]:
        body.append({"type": "separator", "margin": "lg", "color": "#e5e7eb"})
        body.append(_line_text("✅ 可以做的一件事", size="sm", weight="bold", color="#166534", margin="lg"))
        body.append(_line_text(_clip(d["action"], 80), size="sm", color="#374151", margin="sm"))

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#111827", "paddingAll": "16px",
            "contents": [c for c in [
                _line_text(f"🎧 {show['name']}", color="#9ca3af", size="xs"),
                _line_text(_clip(ep.get("title", ""), 60), color="#ffffff", size="md", weight="bold", margin="sm"),
                _line_text(ep.get("date", ""), color="#9ca3af", size="xxs", margin="sm"),
            ] if c],
        },
        "body": {"type": "box", "layout": "vertical", "paddingAll": "16px", "contents": [c for c in body if c]},
    }
    link = _safe_url(ep.get("link", ""))
    if link and len(link) <= 1000:
        bubble["footer"] = {
            "type": "box", "layout": "vertical", "paddingAll": "12px",
            "contents": [{"type": "button", "style": "primary", "color": "#111827", "height": "sm",
                          "action": {"type": "uri", "label": "收聽這集", "uri": link}}],
        }
    return bubble


def build_line_message(items: list) -> dict:
    bubbles = [_line_bubble(it) for it in items[:12]]  # carousel 上限 12 張
    contents = bubbles[0] if len(bubbles) == 1 else {"type": "carousel", "contents": bubbles}
    alt = email_subject(items)
    return {"type": "flex", "altText": _clip(alt, 400), "contents": contents}


# ── Discord（一則訊息，每集一張 embed）────────────────────────────

def _discord_embed(item: dict) -> dict:
    show, ep, d = item["show"], item["episode"], item["digest"]
    fields = []
    if d["key_points"]:
        pts = "\n".join(
            f"{i}. **{kp['title']}**：{kp['content']}" if kp["title"] else f"{i}. {kp['content']}"
            for i, kp in enumerate(d["key_points"], 1)
        )
        fields.append({"name": "📌 重點", "value": _clip(pts, 1024)})
    if d["quotes"]:
        fields.append({"name": "💡 金句", "value": _clip("\n".join(f"> {q}" for q in d["quotes"]), 1024)})
    if d["mentions"]:
        ms = "\n".join(f"・[{m['type']}] {m['name']}" + (f"：{m['note']}" if m["note"] else "") for m in d["mentions"])
        fields.append({"name": "📚 提到的書和人", "value": _clip(ms, 1024)})
    if d["action"]:
        fields.append({"name": "✅ 可以做的一件事", "value": _clip(d["action"], 1024)})
    embed = {
        "title": _clip(f"🎧 {show['name']}｜{ep.get('title', '')}", 256),
        "description": _clip(d["summary"], 1200),
        "color": 0x111827,
        "fields": fields,
        "footer": {"text": f"{ep.get('date', '')} · AI 整理，內容以節目為準"},
    }
    link = _safe_url(ep.get("link", ""))
    if link:
        embed["url"] = link
    return embed


def _embed_size(e: dict) -> int:
    n = len(e.get("title", "")) + len(e.get("description", "")) + len(e.get("footer", {}).get("text", ""))
    return n + sum(len(f["name"]) + len(f["value"]) for f in e.get("fields", []))


def build_discord(items: list) -> list:
    """回傳要送的 Discord 訊息清單；Discord 一則最多 10 張 embed、合計 6000 字，超過就拆成多則"""
    payloads, cur, size = [], [], 0
    for it in items:
        e = _discord_embed(it)
        n = _embed_size(e)
        if cur and (len(cur) >= 10 or size + n > 5800):
            payloads.append({"username": "Podcast 筆記", "embeds": cur})
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        payloads.append({"username": "Podcast 筆記", "embeds": cur})
    return payloads
