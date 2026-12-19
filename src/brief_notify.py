# -*- coding: utf-8 -*-
"""
brief_notify.py
把「時事早報」推送到 Gmail、LINE、Discord。固定流程，不呼叫任何 AI。

用法：
    python src/brief_notify.py <payload.json>            # 寄出（有設定的管道才寄）
    python src/brief_notify.py <payload.json> --dry-run  # 只產生預覽到 ./brief_preview/，不寄

payload 格式見 docs/brief-payload.example.json 和 docs/brief-delivery-plan.md。

各管道的樣子：
- Gmail：完整版。每則標題連到原文、來源、摘要，加上用 payload 數字畫的圖表（PNG 內嵌）。
- LINE：簡短的 Flex 卡片（1 則訊息），標題可點到原文，底部按鈕開完整版。
- Discord：webhook + embed，每個主題一張卡，圖表當附件圖片。

安全：這個 repo 是公開的，Actions log 也是公開的。
這支程式只印出「寄了沒、HTTP 狀態」，不印早報內容。
"""

import html
import io
import json
import logging
import os
import smtplib
import sys
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("brief")
# matplotlib 的字型警告可能帶出圖表標題的字，公開 log 不要出現
logging.getLogger("matplotlib").setLevel(logging.ERROR)

MAX_CHARTS = 3

# ── 讀取與檢查 payload ───────────────────────────────────────────


def load_payload(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # repository_dispatch 的整包事件（$GITHUB_EVENT_PATH）也接受
    if "client_payload" in data:
        data = data["client_payload"]
    if not data.get("date") or not data.get("sections"):
        raise ValueError("payload 缺少 date 或 sections")
    return data


def _safe_url(url) -> str:
    url = url.strip() if isinstance(url, str) else ""
    return url if url.startswith("https://") or url.startswith("http://") else ""


def _items(section: dict) -> list:
    return [it for it in section.get("items", []) if it.get("title")]


def _short_date(date: str) -> str:
    parts = date.split("-")
    return f"{int(parts[1])}/{int(parts[2])}" if len(parts) == 3 and all(p.isdigit() for p in parts) else date


# ── 圖表（matplotlib，用 payload 裡的數字畫） ─────────────────────


def _valid_chart(c: dict) -> bool:
    try:
        labels = c["labels"]
        series = c["series"]
        if not c.get("title") or not labels or not series:
            return False
        for s in series:
            if len(s["values"]) != len(labels):
                return False
            [float(v) for v in s["values"] if v is not None]
        return True
    except (KeyError, TypeError, ValueError):
        return False


def render_charts(brief: dict) -> list:
    """回傳 [{"chart": 原始設定, "png": bytes}]。畫不出來的就略過，不讓整個寄送失敗。"""
    charts = [c for c in (brief.get("charts") or []) if isinstance(c, dict) and _valid_chart(c)][:MAX_CHARTS]
    if not charts:
        return []
    import warnings

    warnings.filterwarnings("ignore")  # 缺字警告會印出圖表標題的字
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        from matplotlib.ticker import FuncFormatter
    except ImportError:
        log.warning("沒有 matplotlib，略過圖表")
        return []

    wanted = ["Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans TC", "WenQuanYi Zen Hei", "Microsoft JhengHei"]
    have = {f.name for f in font_manager.fontManager.ttflist}
    family = [f for f in wanted if f in have] + ["DejaVu Sans"]
    plt.rcParams.update({
        "font.family": family,
        "axes.unicode_minus": False,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": "#9ca3af",
        "axes.labelcolor": "#374151",
        "xtick.color": "#4b5563",
        "ytick.color": "#4b5563",
        "axes.grid": True,
        "axes.grid.axis": "y",
        "axes.axisbelow": True,
        "grid.color": "#e5e7eb",
        "grid.linewidth": 0.8,
    })
    palette = ["#2563eb", "#f97316", "#16a34a", "#9333ea"]

    def _num(v):
        """1,234 / 36,814.39 / 34.3 — no scientific notation."""
        if abs(v) >= 1000:
            return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}".rstrip("0").rstrip(".")
        return f"{v:,.2f}".rstrip("0").rstrip(".")

    out = []
    for c in charts:
        try:
            fig, ax = plt.subplots(figsize=(7.2, 3.6), dpi=150)
            labels = [str(x) for x in c["labels"]]
            x = list(range(len(labels)))
            series = c["series"][:4]
            if c.get("type") == "bar":
                n = len(series)
                width = 0.8 / n
                for i, s in enumerate(series):
                    vals = [float(v) if v is not None else 0 for v in s["values"]]
                    xs = [p - 0.4 + width * (i + 0.5) for p in x]
                    bars = ax.bar(xs, vals, width=width * 0.9, color=palette[i % 4], label=s.get("name", ""))
                    if n == 1 and len(vals) <= 12:
                        ax.bar_label(bars, labels=[_num(v) for v in vals], fontsize=8, color="#374151", padding=2)
            else:
                for i, s in enumerate(series):
                    vals = [float(v) if v is not None else float("nan") for v in s["values"]]
                    ax.plot(x, vals, color=palette[i % 4], linewidth=2, marker="o", markersize=3.5,
                            label=s.get("name", ""))
                    if vals and vals[-1] == vals[-1]:
                        ax.annotate(_num(vals[-1]), (x[-1], vals[-1]), textcoords="offset points",
                                    xytext=(4, 4), fontsize=8, color=palette[i % 4])
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _num(v)))
            ax.set_xticks(x)
            many = len(labels) > 8
            ax.set_xticklabels(labels, rotation=45 if many else 0, ha="right" if many else "center")
            ax.set_title(c["title"], fontsize=12, loc="left", color="#111827", pad=10)
            if c.get("unit"):
                ax.set_ylabel(c["unit"], fontsize=9)
            if len(series) > 1:
                ax.legend(frameon=False, fontsize=8, loc="upper left")
            fig.tight_layout()
            buf = io.BytesIO()
            fig.savefig(buf, format="png")
            plt.close(fig)
            out.append({"chart": c, "png": buf.getvalue()})
        except Exception as exc:  # noqa: BLE001
            log.warning(f"一張圖表畫不出來，略過：{type(exc).__name__}")
    return out


# ── Email（完整版） ──────────────────────────────────────────────

_FONT = "-apple-system,'Segoe UI','Noto Sans TC','Microsoft JhengHei',sans-serif"


def _name(brief: dict) -> str:
    return brief.get("name") or "時事早報"


def _emoji(brief: dict) -> str:
    return brief.get("emoji") or "📰"


def _h2(text: str) -> str:
    return (f'<h2 style="font-size:17px;margin:26px 0 6px;padding-bottom:5px;border-bottom:2px solid #e5e7eb;">'
            f"{html.escape(text)}</h2>")


def render_email_html(brief: dict, charts: list, img_src=lambda i: f"cid:chart{i}") -> str:
    e = html.escape
    doc_url = _safe_url(brief.get("doc_url"))
    p = [
        f'<div style="font-family:{_FONT};max-width:680px;margin:0 auto;color:#111827;line-height:1.65;">',
        '<div style="background:#111827;color:#fff;padding:22px 24px;border-radius:12px 12px 0 0;">'
        f'<div style="font-size:13px;color:#9ca3af;letter-spacing:.5px;">{e(_emoji(brief))} {e(_name(brief))} · {e(brief["date"])}</div>'
        f'<div style="font-size:21px;font-weight:700;margin-top:6px;">{e(brief.get("headline", ""))}</div></div>',
        '<div style="padding:4px 24px 24px;border:1px solid #e5e7eb;border-top:none;border-radius:0 0 12px 12px;">',
    ]

    topics = [s.get("topic", "") for s in brief["sections"] if _items(s) or s.get("text")]
    if topics:
        p.append(f'<p style="font-size:13px;color:#6b7280;margin:14px 0 0;">今天：{e(" · ".join(topics))}</p>')

    if charts:
        p.append(_h2("今日圖表"))
        for i, ch in enumerate(charts):
            c = ch["chart"]
            p.append(f'<img src="{img_src(i)}" alt="{e(c["title"])}" style="width:100%;max-width:640px;'
                     f'border:1px solid #f3f4f6;border-radius:8px;margin-top:8px;">')
            cap = e(c.get("note", ""))
            src_name, src_url = e(c.get("source_name", "")), _safe_url(c.get("source_url"))
            if src_name or src_url:
                src = f'<a href="{e(src_url)}" style="color:#6b7280;">{src_name or "資料來源"}</a>' if src_url else src_name
                cap = f"{cap}　資料來源：{src}" if cap else f"資料來源：{src}"
            if cap:
                p.append(f'<div style="font-size:12px;color:#6b7280;margin:4px 0 12px;">{cap}</div>')

    for section in brief["sections"]:
        items = _items(section)
        if not items and not section.get("text"):
            continue
        p.append(_h2(section.get("topic", "")))
        for it in items:
            url = _safe_url(it.get("url"))
            title = e(it["title"])
            title_html = f'<a href="{e(url)}" style="color:#1d4ed8;text-decoration:none;">{title}</a>' if url else title
            p.append('<div style="margin:12px 0 18px;">')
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

    for_channels = brief.get("for_channels") or []
    if for_channels:
        p.append(_h2("給其他頻道"))
        p.append('<ul style="padding-left:20px;font-size:14px;margin:6px 0;">')
        p.extend(f"<li>{e(x)}</li>" for x in for_channels)
        p.append("</ul>")

    if doc_url:
        p.append(
            f'<div style="margin-top:24px;"><a href="{e(doc_url)}" style="display:inline-block;background:#111827;'
            f'color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;font-size:14px;">'
            f"看完整版（Claude Doc）</a></div>"
        )
    footer = brief.get("footer") or "由 Claude 整理，Podcast-digest 自動寄送"
    p.append(f'<p style="font-size:12px;color:#9ca3af;margin-top:18px;">{e(footer)}</p>')
    p.append("</div></div>")
    return "".join(p)


def render_plain_text(brief: dict) -> str:
    lines = [f"{_name(brief)} {brief['date']}", brief.get("headline", "")]
    for section in brief["sections"]:
        items = _items(section)
        if not items and not section.get("text"):
            continue
        lines += ["", f"【{section.get('topic', '')}】"]
        if section.get("text"):
            lines.append(str(section["text"]))
        for it in items:
            lines.append(f"• {it['title']}" + (f"（{it['source']}）" if it.get("source") else ""))
            if it.get("summary"):
                lines.append(f"  {it['summary']}")
            if _safe_url(it.get("url")):
                lines.append(f"  {it['url']}")
    if _safe_url(brief.get("doc_url")):
        lines += ["", f"完整版：{brief['doc_url']}"]
    return "\n".join(lines)


def build_email(brief: dict, charts: list, sender: str, recipients: list) -> MIMEMultipart:
    subject = f"{_name(brief)} {brief['date']}"
    if brief.get("headline"):
        subject += f"｜{brief['headline']}"
    root = MIMEMultipart("related")
    root["Subject"] = subject
    root["From"] = f"{_name(brief)} <{sender}>"
    root["To"] = ", ".join(recipients)
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(render_plain_text(brief), "plain", "utf-8"))
    alt.attach(MIMEText(render_email_html(brief, charts), "html", "utf-8"))
    root.attach(alt)
    for i, ch in enumerate(charts):
        img = MIMEImage(ch["png"], "png")
        img.add_header("Content-ID", f"<chart{i}>")
        img.add_header("Content-Disposition", "inline", filename=f"chart{i}.png")
        root.attach(img)
    return root


def send_gmail(brief: dict, charts: list):
    user = os.environ.get("GMAIL_USER")
    password = os.environ.get("GMAIL_APP_PASSWORD")
    recipients = [r.strip() for r in os.environ.get("RECIPIENT_EMAIL", user or "").split(",") if r.strip()]
    if not user or not password or not recipients:
        log.info("Gmail 沒設定，略過")
        return None
    msg = build_email(brief, charts, user, recipients)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(user, password)
            server.sendmail(user, recipients, msg.as_string())
        log.info(f"✅ Email 已寄出（{len(recipients)} 位收件人，{len(charts)} 張圖）")
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("❌ Gmail 登入失敗，請檢查應用程式密碼")
    except Exception as exc:  # noqa: BLE001
        log.error(f"❌ Email 寄送失敗：{type(exc).__name__}")
    return False


# ── LINE（簡短 Flex 卡片，1 則） ─────────────────────────────────

LINE_API_URL = "https://api.line.me/v2/bot/message/push"
LINE_MAX_ITEMS_PER_SECTION = 3
LINE_MAX_BYTES = 28_000  # Flex 單則上限約 30KB，留點空間
_TOPIC_COLORS = ["#2563eb", "#16a34a", "#ea580c", "#9333ea", "#0891b2", "#db2777"]


def _line_item(it: dict) -> dict:
    url = _safe_url(it.get("url"))
    title = {"type": "text", "text": it["title"][:80], "size": "sm", "wrap": True, "flex": 1,
             "color": "#1d4ed8" if url else "#111827"}
    if url:
        title["decoration"] = "underline"
    row = {
        "type": "box", "layout": "baseline", "spacing": "sm", "margin": "sm",
        "contents": [{"type": "text", "text": "•", "size": "sm", "color": "#9ca3af", "flex": 0}, title],
    }
    if url:
        row["action"] = {"type": "uri", "label": "原文", "uri": url}
    return row


def build_line_flex(brief: dict, per_section: int = LINE_MAX_ITEMS_PER_SECTION) -> dict:
    body = []
    for i, section in enumerate(s for s in brief["sections"] if _items(s)):
        if body:
            body.append({"type": "separator", "margin": "lg", "color": "#e5e7eb"})
        body.append({"type": "text", "text": section.get("topic", "")[:20] or "其他", "size": "sm", "weight": "bold",
                     "color": _TOPIC_COLORS[i % len(_TOPIC_COLORS)], "margin": "lg"})
        body.extend(_line_item(it) for it in _items(section)[:per_section])

    footer = []
    doc_url = _safe_url(brief.get("doc_url"))
    if doc_url:
        footer.append({"type": "button", "style": "primary", "color": "#111827", "height": "sm",
                       "action": {"type": "uri", "label": "看完整版", "uri": doc_url}})
    footer.append({"type": "text", "text": "圖表和摘要在 Email 📧", "size": "xxs", "color": "#9ca3af",
                   "align": "center", "margin": "md"})

    headline = brief.get("headline", "")
    bubble = {
        "type": "bubble",
        "size": "giga",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#111827", "paddingAll": "18px",
            "contents": [
                {"type": "text", "text": f"{_emoji(brief)} {_name(brief)} · {_short_date(brief['date'])}", "size": "xs", "color": "#9ca3af"},
                {"type": "text", "text": headline[:120] or "今日重點", "size": "md", "weight": "bold",
                 "color": "#ffffff", "wrap": True, "margin": "sm"},
            ],
        },
        "body": {"type": "box", "layout": "vertical", "paddingAll": "18px", "paddingTop": "6px", "contents": body},
        "footer": {"type": "box", "layout": "vertical", "paddingAll": "14px", "contents": footer},
    }
    alt = f"{_name(brief)} {_short_date(brief['date'])}：{headline}"[:400]
    return {"type": "flex", "altText": alt, "contents": bubble}


def build_line_message(brief: dict) -> dict:
    msg = None
    for n in (LINE_MAX_ITEMS_PER_SECTION, 2, 1):
        msg = build_line_flex(brief, n)
        if len(json.dumps(msg, ensure_ascii=False).encode("utf-8")) <= LINE_MAX_BYTES:
            break
    return msg


def send_line(brief: dict):
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN")
    user_id = os.environ.get("LINE_USER_ID")
    if not token or not user_id:
        log.info("LINE 沒設定，略過")
        return None
    payload = {"to": user_id, "messages": [build_line_message(brief)]}
    try:
        resp = requests.post(LINE_API_URL, json=payload, timeout=15,
                             headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    except requests.RequestException as exc:
        log.error(f"❌ LINE 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code == 200:
        log.info("✅ LINE 已推送（1 則 Flex 卡片）")
        return True
    # LINE 的錯誤說明只講哪個欄位有問題，不含早報內容
    log.error(f"❌ LINE 推送失敗 HTTP {resp.status_code}：{resp.text[:300]}")
    return False


# ── Discord（webhook + embed） ──────────────────────────────────

DISCORD_EMBED_TOTAL = 5800   # Discord 上限 6000，留點空間
DISCORD_DESC_LIMIT = 4000    # 單張 embed 上限 4096
_DISCORD_COLORS = [0x2563EB, 0x16A34A, 0xEA580C, 0x9333EA, 0x0891B2, 0xDB2777]


def _discord_section_desc(items: list, summary_len: int) -> str:
    lines = []
    for it in items:
        url = _safe_url(it.get("url"))
        title = it["title"].replace("[", "［").replace("]", "］")
        head = f"**[{title}]({url})**" if url else f"**{title}**"
        if it.get("source"):
            head += f"　*{it['source']}*"
        lines.append(head)
        if it.get("summary") and summary_len:
            s = it["summary"]
            lines.append(s if len(s) <= summary_len else s[: summary_len - 1] + "…")
        lines.append("")
    return "\n".join(lines).strip()[:DISCORD_DESC_LIMIT]


def _clip_text(text: str, n: int) -> str:
    text = str(text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def build_discord(brief: dict, charts: list) -> dict:
    doc_url = _safe_url(brief.get("doc_url"))
    sections = [s for s in brief["sections"] if _items(s) or s.get("text")][: 10 - 1 - len(charts)]
    embeds = []
    for summary_len in (400, 200, 120, 60, 0):
        embeds = [{"title": f"{_emoji(brief)} {_name(brief)} · {brief['date']}"[:256],
                   "description": brief.get("headline", "")[:DISCORD_DESC_LIMIT], "color": 0x111827}]
        if doc_url:
            embeds[0]["url"] = doc_url
        for i, s in enumerate(sections):
            embeds.append({"title": (s.get("topic", "") or "其他")[:256], "color": _DISCORD_COLORS[i % 6],
                           "description": _discord_section_desc(_items(s), summary_len)
                           or _clip_text(s.get("text", ""), max(summary_len * 3, 300))})
        for i, ch in enumerate(charts):
            c = ch["chart"]
            desc = c.get("note", "")
            src_url = _safe_url(c.get("source_url"))
            if c.get("source_name") or src_url:
                name = c.get("source_name") or "資料來源"
                desc += ("\n" if desc else "") + (f"資料來源：[{name}]({src_url})" if src_url else f"資料來源：{name}")
            embed = {"title": c["title"][:256], "color": 0x6B7280, "image": {"url": f"attachment://chart{i}.png"}}
            if desc:
                embed["description"] = desc[:DISCORD_DESC_LIMIT]
            embeds.append(embed)
        total = sum(len(x.get("title", "")) + len(x.get("description", "")) for x in embeds)
        if total <= DISCORD_EMBED_TOTAL:
            break
    return {"username": _name(brief), "embeds": embeds, "allowed_mentions": {"parse": []}}


def send_discord(brief: dict, charts: list):
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        log.info("Discord 沒設定，略過")
        return None
    if not (url.startswith("https://discord.com/api/webhooks/") or url.startswith("https://discordapp.com/api/webhooks/")):
        log.error("❌ DISCORD_WEBHOOK_URL 格式不對（要是 https://discord.com/api/webhooks/...）")
        return False
    payload = build_discord(brief, charts)
    try:
        if charts:
            files = {f"files[{i}]": (f"chart{i}.png", ch["png"], "image/png") for i, ch in enumerate(charts)}
            resp = requests.post(url, data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                                 files=files, timeout=20)
        else:
            resp = requests.post(url, json=payload, timeout=20)
    except requests.RequestException as exc:
        log.error(f"❌ Discord 連線失敗：{type(exc).__name__}")
        return False
    if resp.status_code in (200, 204):
        log.info(f"✅ Discord 已推送（{len(payload['embeds'])} 張卡，{len(charts)} 張圖）")
        return True
    log.error(f"❌ Discord 推送失敗 HTTP {resp.status_code}：{resp.text[:300]}")
    return False


# ── 主程式 ───────────────────────────────────────────────────────


def dry_run(brief: dict, charts: list) -> None:
    out = Path("brief_preview")
    out.mkdir(exist_ok=True)
    for i, ch in enumerate(charts):
        (out / f"chart{i}.png").write_bytes(ch["png"])
    (out / "email.html").write_text(render_email_html(brief, charts, img_src=lambda i: f"chart{i}.png"),
                                    encoding="utf-8")
    (out / "line.json").write_text(json.dumps(build_line_message(brief), ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    (out / "discord.json").write_text(json.dumps(build_discord(brief, charts), ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    log.info(f"預覽已寫到 {out}/（email.html、line.json、discord.json、{len(charts)} 張圖）")


def main(argv: list) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    brief = load_payload(argv[1])
    charts = render_charts(brief)

    if "--dry-run" in argv:
        dry_run(brief, charts)
        return 0

    results = {
        "gmail": send_gmail(brief, charts),
        "line": send_line(brief),
        "discord": send_discord(brief, charts),
    }
    ok = [n for n, r in results.items() if r is True]
    failed = [n for n, r in results.items() if r is False]
    log.info(f"完成：成功 {ok or '無'}，失敗 {failed or '無'}")
    # 有管道失敗就讓 job 變紅，GitHub 會寄失敗通知給 repo 擁有者；沒設定的管道不算失敗
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
