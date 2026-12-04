"""Cloud & interactive builder for NTL & Urban-RS Morning Paper.

Generates:
1. Inline-CSS email newspaper HTML (archive/YYYY-MM-DD.html) + Markdown (archive/YYYY-MM-DD.md)
2. Interactive newspaper web app (archive/YYYY-MM-DD-interactive.html & docs/index.html) with
   track filter tabs, instant search, expandable plain-language breakdowns, and reading-list export
3. Structured daily JSON snapshot (archive/YYYY-MM-DD.json) so local Antigravity Artifacts stay 100% synced
4. Sends Gmail with both inline static body AND attached interactive HTML file.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html
import json
import os
from pathlib import Path
import re
import smtplib

import requests

try:
    from google import genai
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]

try:
    import dotenv
except ImportError:  # pragma: no cover
    dotenv = None  # type: ignore[assignment]

BASE_DIR = Path(__file__).resolve().parent
CANDIDATES_PATH = BASE_DIR / "latest_candidates.json"
SEEN_PATH = BASE_DIR / "seen_papers.json"
ARCHIVE_DIR = BASE_DIR / "archive"
DOCS_DIR = BASE_DIR / "docs"
CST = timezone(timedelta(hours=int(os.environ.get("PAPER_TZ_OFFSET", "8"))))


def resolve_pages_url() -> str:
    explicit = os.environ.get("PAPER_PAGES_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}"
    return ""

TRACK_META = {
    "ntl": ("🌙 夜光遥感全领域", "#1e3a8a", "#dbeafe"),
    "nature": ("🌿 Nature / Science / Cell 精选", "#065f46", "#d1fae5"),
    "urban_social": ("🏙️ 城市 · GIScience · 社科交叉", "#7c2d12", "#ffedd5"),
    "top_rs": ("🛰️ 遥感顶刊与新技术白话栏", "#4c1d95", "#ede9fe"),
}

# Gmail CSS sanitizer strips entire font-family rules if vendor tokens like -apple-system appear.
EMAIL_FONT = (
    "'Segoe UI',Roboto,'PingFang SC','Hiragino Sans GB','Microsoft YaHei UI',"
    "'Microsoft YaHei','Noto Sans SC',SimHei,Arial,sans-serif"
)
EMAIL_TITLE_FONT = (
    "Georgia,'Noto Serif SC','PingFang SC','Hiragino Sans GB','Microsoft YaHei UI',"
    "'Microsoft YaHei','Noto Sans SC',serif"
)

PRIORITY_RS_RE = re.compile(
    r"\b(urban|city|cities|night[-\s]?time|population|building|street|mobility|foundation\s+model|"
    r"multimodal|vision[-\s]language|socioeconomic|poverty|health|heat|climate|land\s+use|review|tutorial)\b",
    re.IGNORECASE,
)

DIGEST_SCHEMA = {
    "type": "object",
    "properties": {
        "headline_summary": {"type": "string"},
        "lead_index": {"type": "integer"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "zh_takeaway": {"type": "string"},
                    "plain_tech": {"type": "string"},
                },
                "required": ["index", "zh_takeaway", "plain_tech"],
            },
        },
    },
    "required": ["headline_summary", "lead_index", "items"],
}


def select_candidates(tracks: dict[str, list[dict]]) -> list[dict]:
    quotas = {"ntl": 6, "nature": 4, "urban_social": 5, "top_rs": 5}
    selected: list[dict] = []
    for track, limit in quotas.items():
        items = list(tracks.get(track) or [])
        if track == "top_rs":
            items.sort(
                key=lambda x: (
                    1 if PRIORITY_RS_RE.search(f"{x.get('title', '')} {x.get('abstract', '')}") else 0,
                    1 if "Magazine" in x.get("journal", "") or "Environment" in x.get("journal", "") else 0,
                    x.get("created_date") or "",
                ),
                reverse=True,
            )
        selected.extend(items[:limit])
    return selected


def call_gemini(papers: list[dict], api_key: str) -> dict | None:
    if not api_key or not papers or genai is None:
        return None
    compact_items = [
        {
            "index": i,
            "track": p["track"],
            "journal": p["journal"],
            "title": p["title"],
            "published_date": p.get("published_date", ""),
            "abstract": (p.get("abstract") or "")[:900],
        }
        for i, p in enumerate(papers)
    ]
    prompt = (
        "你是《夜光与城市遥感学术早报》的主编，读者是一位关注 Nighttime Light (NTL) 遥感、"
        "城市与社会科学交叉遥感、环境健康及可持续发展的学者（非纯硬核算法派，希望用通俗白话跟上新技术）。\n"
        "请严格基于以下真实候选论文列表为每一篇论文（index 0 到 N-1）生成导读，严禁编造原文未提及的数据或结论；"
        "若某篇 abstract 为空，请仅基于标题与期刊定位客观说明研究切入点并注明摘要待出版商同步。\n"
        "字段要求：\n"
        "- headline_summary: 2-3句中文今日主编导语，点出今天最值得关注的2个亮点趋势\n"
        "- lead_index: 最贴合夜光或城市遥感交叉突破的头版论文序号\n"
        "- items[].zh_takeaway: 2-3句流畅中文核心导读（保留关键英文术语，把研究问题、数据与发现讲清楚）\n"
        "- items[].plain_tech: 1-2句【非硬核白话拆解】（不用公式，大白话讲清它解决了什么痛点、做城市/社科/健康的学者能怎么借用这套数据或思路）\n\n"
        f"候选论文 JSON:\n{json.dumps(compact_items, ensure_ascii=False)}"
    )
    client = genai.Client(api_key=api_key)
    for model in ("gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.1-flash-lite"):
        try:
            interaction = client.interactions.create(
                model=model,
                input=prompt,
                response_format={"type": "text", "mime_type": "application/json", "schema": DIGEST_SCHEMA},
            )
            raw_text = (interaction.output_text or "").strip()
            if raw_text:
                parsed = json.loads(raw_text)
                print(f"GEMINI_OK model={model} items={len(parsed.get('items') or [])}")
                return parsed
        except Exception as exc:
            err_msg = re.sub(r"key=[^&\s]+", "key=REDACTED", str(exc))[:180]
            print(f"GEMINI_WARN model={model} err={type(exc).__name__}: {err_msg}")
            continue
    return None


def fallback_synthesis(papers: list[dict]) -> dict:
    items = []
    for i, p in enumerate(papers):
        abst = (p.get("abstract") or "").strip()
        snippet = (abst[:220] + "…") if len(abst) > 220 else (abst or "出版商刚分配 DOI 上线，详细摘要待同步，可点击原文链接查看。")
        items.append(
            {
                "index": i,
                "zh_takeaway": f"发表于《{p['journal']}》的最新研究，原文摘要速览：{snippet}",
                "plain_tech": "可通过标题与原文方法节快速核对研究区、遥感数据源及指标构建口径。",
            }
        )
    return {
        "headline_summary": f"今日共检索到 {len(papers)} 篇夜光遥感、Nature 子刊、GIScience 城市交叉与遥感顶刊新上线论文。",
        "lead_index": 0,
        "items": items,
    }


def build_interactive_html(date_str: str, papers: list[dict], synth: dict, standalone_theme: bool = False) -> str:
    """Render interactive HTML newspaper.

    When standalone_theme=False, strictly follows Antigravity generative_ui semantic-token rules
    (no :root color overrides). When standalone_theme=True, injects warm newspaper :root defaults
    for direct opening in Chrome/Edge.
    """
    by_idx = {int(it["index"]): it for it in (synth.get("items") or []) if "index" in it}
    lead_idx = int(synth.get("lead_index") or 0)
    if lead_idx < 0 or lead_idx >= len(papers):
        lead_idx = 0

    enriched = []
    for i, p in enumerate(papers):
        info = by_idx.get(i, {})
        plain_clean = re.sub(r"^\s*【[^】]{2,12}】\s*", "", info.get("plain_tech") or "")
        enriched.append(
            {
                "idx": i,
                "id": p["id"],
                "track": p["track"],
                "trackLabel": TRACK_META.get(p["track"], ("其他",))[0],
                "journal": p["journal"],
                "date": p.get("published_date") or p.get("created_date") or "",
                "title": p["title"],
                "authors": ", ".join(p.get("authors") or []) or "See DOI",
                "url": p["url"],
                "takeaway": info.get("zh_takeaway") or "",
                "plainTech": plain_clean,
                "isLead": i == lead_idx,
            }
        )

    theme_block = (
        "<style>:root{--background:#faf8f5;--foreground:#18181b;--card:#ffffff;--card-border:#e4e4e7;"
        "--border:#e4e4e7;--primary:#1e3a8a;--primary-foreground:#ffffff;--secondary:#f4f4f5;"
        "--muted-foreground:#52525b;}</style>"
        if standalone_theme
        else ""
    )
    body_bg = "bg-[var(--background)] p-3 sm:p-6" if standalone_theme else "bg-transparent p-2 sm:p-4"
    data_json = json.dumps(
        {"date": date_str, "headline": synth.get("headline_summary") or "", "leadIdx": lead_idx, "papers": enriched},
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>NTL &amp; Urban-RS Morning Paper · {html.escape(date_str)}</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  {theme_block}
</head>
<body class="{body_bg} text-[var(--foreground)] antialiased m-0" style="font-family:{EMAIL_FONT};">
  <div class="max-w-5xl mx-auto space-y-4 min-w-0">
    <header class="border-b-2 border-[var(--foreground)] pb-3 space-y-2">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted-foreground)] border-b border-[var(--border)] pb-1.5">
        <span class="font-mono uppercase tracking-wider">DAILY 08:00 ASIA/SHANGHAI · 38 FLAGSHIP JOURNALS + FULL-DB NTL</span>
        <span>{html.escape(date_str)} · OpenAlex · CrossRef · PubMed · arXiv</span>
      </div>
      <div class="text-center py-1">
        <h1 class="text-2xl sm:text-3xl font-bold tracking-tight" style="font-family:{EMAIL_TITLE_FONT};">THE NTL &amp; URBAN-RS MORNING PAPER</h1>
        <p class="text-xs text-[var(--muted-foreground)] mt-1">夜光遥感全领域 · Nature/Science/Cell 精选 · 城市/GIScience/社科交叉 · 遥感顶刊白话新知</p>
      </div>
      <div id="headline-box" class="bg-[var(--card)] border border-[var(--border)] rounded-md p-3 text-xs sm:text-sm leading-relaxed"></div>
    </header>

    <section id="lead-card" class="bg-[var(--card)] border-2 border-[var(--primary)] rounded-lg p-4 space-y-2"></section>

    <div class="flex flex-wrap items-center justify-between gap-2 bg-[var(--card)] border border-[var(--border)] rounded-lg p-2.5">
      <div id="tabs" class="flex items-center gap-1.5 overflow-x-auto text-xs"></div>
      <div class="flex items-center gap-2 w-full sm:w-auto">
        <input id="q" type="search" placeholder="搜索标题 / 期刊 / 关键词…" class="flex-1 sm:w-52 px-2.5 py-1.5 text-xs rounded border border-[var(--border)] bg-transparent text-[var(--foreground)]" />
        <button id="copy-btn" class="px-2.5 py-1.5 text-xs rounded border border-[var(--border)] hover:bg-[var(--secondary)] whitespace-nowrap">★ 导出收藏 (<span id="saved-count">0</span>)</button>
      </div>
    </div>

    <main id="list" class="space-y-3"></main>

    <footer class="pt-3 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)]">
      数据来源：CrossRef、OpenAlex (CC0, https://help.openalex.org/)、PubMed 与 arXiv (https://info.arxiv.org/help/api/index.html)。所有标题与 DOI 均严格对应原始检索记录。
    </footer>
  </div>

  <script>
    const DATA = {data_json};
    const TABS = [
      ["all", "全部 (" + DATA.papers.length + ")"],
      ["ntl", "🌙 夜光全领域"],
      ["nature", "🌿 Nature/子刊"],
      ["urban_social", "🏙️ 城市·GIS·社科"],
      ["top_rs", "🛰️ 遥感顶刊白话"],
      ["saved", "★ 待读收藏"]
    ];
    let activeTab = "all";
    let query = "";
    const saved = new Set();

    function esc(s) {{
      const d = document.createElement("div");
      d.textContent = s || "";
      return d.innerHTML;
    }}

    document.getElementById("headline-box").innerHTML = "<strong>📌 今日主编导语：</strong>" + esc(DATA.headline);

    const lead = DATA.papers.find(p => p.isLead) || DATA.papers[0];
    if (lead) {{
      document.getElementById("lead-card").innerHTML = `
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="px-2 py-0.5 rounded text-xs font-semibold bg-[var(--primary)] text-[var(--primary-foreground)]">📰 今日头版 LEAD STORY</span>
          <span class="text-xs font-mono text-[var(--muted-foreground)]">${{esc(lead.journal)}} · ${{esc(lead.date)}}</span>
        </div>
        <h2 class="text-base sm:text-lg font-bold leading-snug"><a href="${{esc(lead.url)}}" target="_blank" rel="noopener" class="hover:underline">${{esc(lead.title)}}</a></h2>
        <div class="text-xs text-[var(--muted-foreground)]">${{esc(lead.authors)}}</div>
        <p class="text-xs sm:text-sm leading-relaxed"><strong>中文导读：</strong>${{esc(lead.takeaway)}}</p>
        <div class="bg-[var(--secondary)] border border-[var(--border)] rounded p-2.5 text-xs leading-relaxed">
          <strong>💡 非硬核白话拆解：</strong>${{esc(lead.plainTech)}}
        </div>
        <div><a href="${{esc(lead.url)}}" target="_blank" rel="noopener" class="text-xs font-semibold underline">阅读原文 DOI / Link →</a></div>
      `;
    }}

    function renderTabs() {{
      document.getElementById("tabs").innerHTML = TABS.map(([k, label]) => `
        <button data-tab="${{k}}" class="px-2.5 py-1 rounded whitespace-nowrap transition ${{activeTab === k ? 'bg-[var(--primary)] text-[var(--primary-foreground)] font-semibold' : 'hover:bg-[var(--secondary)] text-[var(--muted-foreground)]'}}">${{esc(label)}}</button>
      `).join("");
      document.querySelectorAll("#tabs button").forEach(btn => {{
        btn.onclick = () => {{ activeTab = btn.dataset.tab; renderTabs(); renderList(); }};
      }});
    }}

    function renderList() {{
      const q = query.trim().toLowerCase();
      const rows = DATA.papers.filter(p => {{
        if (activeTab === "saved" && !saved.has(p.id)) return false;
        if (activeTab !== "all" && activeTab !== "saved" && p.track !== activeTab) return false;
        if (!q) return true;
        return (p.title + " " + p.journal + " " + p.takeaway + " " + p.plainTech + " " + p.authors).toLowerCase().includes(q);
      }});
      const el = document.getElementById("list");
      if (!rows.length) {{
        el.innerHTML = '<div class="bg-[var(--card)] border border-[var(--border)] rounded-lg p-6 text-center text-xs text-[var(--muted-foreground)]">当前筛选条件下暂无匹配论文。</div>';
        return;
      }}
      el.innerHTML = rows.map(p => `
        <article class="bg-[var(--card)] border border-[var(--border)] rounded-lg p-4 space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="px-2 py-0.5 rounded bg-[var(--secondary)] font-medium">${{esc(p.trackLabel)}}</span>
              <span class="font-semibold">${{esc(p.journal)}}</span>
              <span class="text-[var(--muted-foreground)]">${{esc(p.date)}}</span>
            </div>
            <button data-save="${{esc(p.id)}}" class="px-2 py-0.5 rounded border border-[var(--border)] hover:bg-[var(--secondary)] text-xs">
              ${{saved.has(p.id) ? "★ 已收藏" : "☆ 收藏"}}
            </button>
          </div>
          <h3 class="text-sm sm:text-base font-bold leading-snug">
            <a href="${{esc(p.url)}}" target="_blank" rel="noopener" class="hover:underline">${{esc(p.title)}}</a>
          </h3>
          <div class="text-xs text-[var(--muted-foreground)]">${{esc(p.authors)}}</div>
          <p class="text-xs sm:text-sm leading-relaxed"><strong>中文导读：</strong>${{esc(p.takeaway)}}</p>
          <details class="bg-[var(--secondary)] border border-[var(--border)] rounded p-2.5 text-xs" open>
            <summary class="font-semibold cursor-pointer">💡 非硬核白话拆解（方法痛点与可借鉴性）</summary>
            <p class="mt-1.5 leading-relaxed">${{esc(p.plainTech)}}</p>
          </details>
          <div><a href="${{esc(p.url)}}" target="_blank" rel="noopener" class="text-xs font-semibold underline">直达原文 DOI / Link →</a></div>
        </article>
      `).join("");
      document.querySelectorAll("[data-save]").forEach(btn => {{
        btn.onclick = () => {{
          const id = btn.dataset.save;
          if (saved.has(id)) saved.delete(id); else saved.add(id);
          document.getElementById("saved-count").textContent = saved.size;
          renderList();
        }};
      }});
    }}

    document.getElementById("q").oninput = e => {{ query = e.target.value; renderList(); }};
    document.getElementById("copy-btn").onclick = async () => {{
      const picked = DATA.papers.filter(p => saved.has(p.id));
      if (!picked.length) return;
      const md = picked.map(p => `- **${{p.title}}** (*${{p.journal}}*, ${{p.date}}) — ${{p.url}}`).join("\\n");
      try {{ await navigator.clipboard.writeText(md); document.getElementById("copy-btn").textContent = "✓ 已复制 Markdown"; setTimeout(() => {{ document.getElementById("copy-btn").innerHTML = '★ 导出收藏 (<span id="saved-count">' + saved.size + '</span>)'; }}, 1600); }} catch (_) {{}}
    }};

    renderTabs();
    renderList();
  </script>
</body>
</html>"""


def render_issue(date_str: str, papers: list[dict], synth: dict, pages_url: str = "") -> tuple[str, str]:
    by_idx = {int(it["index"]): it for it in (synth.get("items") or []) if "index" in it}
    lead_idx = int(synth.get("lead_index") or 0)
    if lead_idx < 0 or lead_idx >= len(papers):
        lead_idx = 0
    headline = html.escape(synth.get("headline_summary") or "")
    paper_title = os.environ.get("PAPER_TITLE", "夜光与城市遥感新论文早报").strip()

    md_lines = [
        f"# 🗞️ {paper_title} ({date_str})",
        "",
        f"> **主编导语**：{synth.get('headline_summary', '')}",
        "",
    ]
    if pages_url:
        md_lines.extend([f"🌐 **在线交互筛选版**：{pages_url}/{date_str}.html （固定主页：{pages_url}/）", ""])

    sections_html: list[str] = []
    for track_key, (label, fg, bg) in TRACK_META.items():
        track_pairs = [(i, p) for i, p in enumerate(papers) if p["track"] == track_key]
        if not track_pairs:
            continue
        md_lines.append(f"## {label}")
        md_lines.append("")
        cards: list[str] = []
        for i, p in track_pairs:
            info = by_idx.get(i, {})
            takeaway = info.get("zh_takeaway") or ""
            plain_tech = re.sub(r"^\s*【[^】]{2,12}】\s*", "", info.get("plain_tech") or "")
            authors_str = ", ".join(p.get("authors") or []) or "Authors see DOI"
            is_lead = i == lead_idx
            lead_badge = (
                f'<span style="display:inline-block;background:#b91c1c;color:#fff;font-size:11px;'
                f'font-weight:700;padding:2px 7px;border-radius:3px;margin-right:6px;font-family:{EMAIL_FONT};">今日头版 LEAD</span>'
                if is_lead
                else ""
            )
            md_lines.extend(
                [
                    f"### {'[头版] ' if is_lead else ''}{p['title']}",
                    f"- **期刊**：*{p['journal']}* ({p.get('published_date', '')}) | **作者**：{authors_str}",
                    f"- **中文导读**：{takeaway}",
                    f"- **💡 非硬核白话拆解**：{plain_tech}",
                    f"- **原文链接**：{p['url']}",
                    "",
                ]
            )
            cards.append(
                f'<div lang="zh-CN" style="background:#ffffff;border:1px solid {"#fca5a5" if is_lead else "#e5e7eb"};'
                f'border-left:4px solid {fg};border-radius:6px;padding:16px;margin-bottom:14px;font-family:{EMAIL_FONT};">'
                f'<div style="margin-bottom:6px;font-family:{EMAIL_FONT};">{lead_badge}'
                f'<span style="display:inline-block;background:{bg};color:{fg};font-size:12px;font-weight:600;'
                f'padding:2px 8px;border-radius:4px;font-family:{EMAIL_FONT};">{html.escape(p["journal"])}</span>'
                f'<span style="color:#6b7280;font-size:12px;margin-left:8px;font-family:{EMAIL_FONT};">{html.escape(p.get("published_date", ""))}</span></div>'
                f'<div style="font-size:16px;font-weight:700;color:#111827;line-height:1.45;margin-bottom:6px;font-family:{EMAIL_FONT};">'
                f'<a href="{html.escape(p["url"])}" style="color:#111827;text-decoration:none;font-family:{EMAIL_FONT};">{html.escape(p["title"])}</a></div>'
                f'<div style="font-size:12px;color:#6b7280;margin-bottom:10px;font-family:{EMAIL_FONT};">{html.escape(authors_str)}</div>'
                f'<div style="font-size:14px;color:#1f2937;line-height:1.7;margin-bottom:10px;font-family:{EMAIL_FONT};">'
                f'<strong>中文导读：</strong>{html.escape(takeaway)}</div>'
                f'<div style="background:#fffbeb;border:1px solid #fde68a;border-radius:5px;padding:10px 12px;'
                f'font-size:13px;color:#78350f;line-height:1.65;margin-bottom:10px;font-family:{EMAIL_FONT};">'
                f'<strong>💡 非硬核白话拆解：</strong>{html.escape(plain_tech)}</div>'
                f'<a href="{html.escape(p["url"])}" style="font-size:12px;font-weight:600;color:{fg};text-decoration:none;font-family:{EMAIL_FONT};">'
                f'阅读原文 DOI / Link →</a></div>'
            )
        sections_html.append(
            f'<div lang="zh-CN" style="margin-top:24px;font-family:{EMAIL_FONT};">'
            f'<h2 style="font-size:17px;font-weight:700;color:{fg};border-bottom:2px solid {fg};'
            f'padding-bottom:6px;margin-bottom:14px;font-family:{EMAIL_FONT};">'
            f'{html.escape(label)} ({len(track_pairs)})</h2>'
            + "".join(cards)
            + "</div>"
        )

    footer_note = (
        "Data sources: CrossRef, OpenAlex (https://help.openalex.org/ — CC0), PubMed, and arXiv "
        "(https://info.arxiv.org/help/api/index.html). Automated cloud issue via GitHub Actions."
    )
    md_lines.extend(["---", f"*{footer_note}*"])

    if pages_url:
        issue_url = html.escape(f"{pages_url}/{date_str}.html")
        home_url = html.escape(f"{pages_url}/")
        interactive_tip = (
            f'<div lang="zh-CN" style="background:#ecfdf5;border:1px solid #a7f3d0;border-radius:6px;padding:12px 14px;'
            f'margin-bottom:14px;font-size:13px;color:#065f46;line-height:1.65;text-align:center;font-family:{EMAIL_FONT};">'
            f'<div style="margin-bottom:8px;"><strong>✨ 在线交互网页版已同步更新（免下载，手机/电脑一键即开）</strong></div>'
            f'<a href="{issue_url}" target="_blank" rel="noopener" style="display:inline-block;background:#059669;'
            f'color:#ffffff;font-size:13px;font-weight:700;padding:8px 18px;border-radius:6px;text-decoration:none;'
            f'font-family:{EMAIL_FONT};">🌐 一键打开今日交互版（筛选 / 搜索 / 收藏） →</a>'
            f'<div style="margin-top:6px;font-size:11px;color:#047857;font-family:{EMAIL_FONT};">'
            f'永久书签主页：<a href="{home_url}" style="color:#047857;text-decoration:underline;font-family:{EMAIL_FONT};">{home_url}</a></div>'
            "</div>"
        )
    else:
        interactive_tip = (
            f'<div lang="zh-CN" style="background:#ecfdf5;border:1px solid #a7f3d0;border-radius:6px;padding:10px 14px;'
            f'margin-bottom:14px;font-size:12px;color:#065f46;line-height:1.65;font-family:{EMAIL_FONT};">'
            "<strong>✨ 交互筛选 / 搜索 / 收藏网页版已随信附上：</strong>滑到邮件最底部下载附件 "
            f"<code>Morning-Paper-{date_str}-Interactive.html</code> 后在浏览器打开即可（或在仓库 Settings → Pages 开启在线直链）。"
            "</div>"
        )

    html_doc = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        f"<title>NTL & Urban-RS Morning Paper {date_str}</title>"
        f"<style>.mp-root,.mp-root div,.mp-root span,.mp-root a,.mp-root h2,.mp-root strong{{font-family:{EMAIL_FONT};}}"
        f".mp-root h1{{font-family:{EMAIL_TITLE_FONT};}}</style></head>"
        f'<body style="margin:0;padding:16px;background:#f4f1ea;font-family:{EMAIL_FONT};">'
        f'<div class="mp-root" lang="zh-CN" style="max-width:700px;margin:0 auto;background:#faf8f5;border:1px solid #d6d3cd;border-radius:8px;padding:24px;font-family:{EMAIL_FONT};">'
        f'<div style="text-align:center;border-bottom:3px double #1f2937;padding-bottom:14px;margin-bottom:16px;font-family:{EMAIL_FONT};">'
        f'<div style="font-size:11px;letter-spacing:2px;color:#6b7280;text-transform:uppercase;font-family:{EMAIL_FONT};">'
        "THE NTL & URBAN-RS MORNING PAPER · 每日学术早报</div>"
        f'<h1 style="font-family:{EMAIL_TITLE_FONT};font-size:26px;font-weight:700;color:#111827;margin:8px 0;">{html.escape(paper_title)}</h1>'
        f'<div style="font-size:12px;color:#4b5563;font-family:{EMAIL_FONT};">{date_str} (Asia/Shanghai) · 共精选 {len(papers)} 篇新入库论文 · 38 本核心刊 + 全库夜光</div>'
        "</div>"
        + interactive_tip
        + f'<div lang="zh-CN" style="background:#eef2ff;border-left:4px solid #3730a3;padding:12px 14px;border-radius:4px;'
        f'font-size:14px;color:#1e1b4b;line-height:1.7;font-family:{EMAIL_FONT};"><strong>📌 今日主编导语：</strong>{headline}</div>'
        + "".join(sections_html)
        + f'<div style="margin-top:26px;padding-top:14px;border-top:1px solid #d6d3cd;font-size:11px;color:#6b7280;line-height:1.5;font-family:{EMAIL_FONT};">'
        f"{html.escape(footer_note)}</div></div></body></html>"
    )
    return "\n".join(md_lines), html_doc


def send_gmail_smtp(
    subject: str,
    md_body: str,
    html_body: str,
    interactive_html: str,
    date_str: str,
    user: str,
    app_pw: str,
    recipients: list[str],
) -> None:
    sender_name = os.environ.get("PAPER_SENDER_NAME", "NTL Morning Paper").strip()
    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{user}>"
    msg["To"] = ", ".join(recipients)

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(md_body, "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)

    att = MIMEText(interactive_html, "html", "utf-8")
    att.add_header("Content-Disposition", "attachment", filename=f"Morning-Paper-{date_str}-Interactive.html")
    msg.attach(att)

    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as smtp:
        smtp.login(user, app_pw)
        smtp.sendmail(user, recipients, msg.as_string())


def update_seen_ids(new_ids: list[str]) -> None:
    existing: list[str] = []
    if SEEN_PATH.exists():
        try:
            raw = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
            existing = raw.get("seen_ids", []) if isinstance(raw, dict) else list(raw)
        except Exception:
            existing = []
    merged = list(dict.fromkeys([*existing, *new_ids]))
    SEEN_PATH.write_text(
        json.dumps({"updated_at": datetime.now(CST).isoformat(timespec="seconds"), "seen_ids": merged}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthesize and email the NTL Morning Paper")
    parser.add_argument("--dry-run", action="store_true", help="Render preview without sending email or updating seen_papers.json")
    args = parser.parse_args()

    if dotenv is not None:
        dotenv.load_dotenv(Path.home() / ".env")
        dotenv.load_dotenv(BASE_DIR / ".env")

    today_str = datetime.now(CST).strftime("%Y-%m-%d")
    snap_path = ARCHIVE_DIR / f"{today_str}.json"
    if snap_path.exists() and not args.dry_run:
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        papers, synth = snap["papers"], snap["synth"]
    else:
        if not CANDIDATES_PATH.exists():
            raise SystemExit("latest_candidates.json not found; run fetch_papers.py first.")
        data = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8"))
        papers = select_candidates(data.get("tracks") or {})
        if not papers:
            print("NO_NEW_PAPERS")
            return
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        synth = call_gemini(papers, gemini_key) or fallback_synthesis(papers)

    pages_url = resolve_pages_url()
    md_doc, html_doc = render_issue(today_str, papers, synth, pages_url=pages_url)
    interactive_standalone = build_interactive_html(today_str, papers, synth, standalone_theme=True)
    assert "-apple-system" not in html_doc and "Microsoft YaHei" in html_doc and "Microsoft YaHei" in interactive_standalone

    if args.dry_run:
        (BASE_DIR / "dry_run_preview.html").write_text(interactive_standalone, encoding="utf-8")
        print(f"DRY_RUN_OK papers={len(papers)} interactive_bytes={len(interactive_standalone.encode('utf-8'))}")
        return

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (ARCHIVE_DIR / f"{today_str}.md").write_text(md_doc, encoding="utf-8")
    (ARCHIVE_DIR / f"{today_str}.html").write_text(html_doc, encoding="utf-8")
    (ARCHIVE_DIR / f"{today_str}-interactive.html").write_text(interactive_standalone, encoding="utf-8")
    (ARCHIVE_DIR / f"{today_str}.json").write_text(
        json.dumps({"date": today_str, "papers": papers, "synth": synth}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    (DOCS_DIR / "index.html").write_text(interactive_standalone, encoding="utf-8")
    (DOCS_DIR / f"{today_str}.html").write_text(interactive_standalone, encoding="utf-8")

    gmail_user = os.environ.get("GMAIL_USER", "").strip()
    raw_to = os.environ.get("GMAIL_TO", "").strip() or gmail_user
    recipients = [addr.strip() for addr in raw_to.split(",") if addr.strip()]
    gmail_pw = re.sub(r"\s+", "", os.environ.get("GMAIL_APP_PASSWORD", ""))
    if not gmail_user or not gmail_pw or not recipients:
        raise SystemExit("GMAIL_USER and GMAIL_APP_PASSWORD are required in non-dry-run mode (set in GitHub Secrets or .env).")

    paper_title = os.environ.get("PAPER_TITLE", "夜光与城市遥感新论文早报").strip()
    send_gmail_smtp(
        f"[Morning Paper] {today_str} {paper_title}",
        md_doc,
        html_doc,
        interactive_standalone,
        today_str,
        gmail_user,
        gmail_pw,
        recipients,
    )
    update_seen_ids([p["id"] for p in papers])
    print(f"SENT_OK date={today_str} papers={len(papers)} recipients={len(recipients)} pages={bool(pages_url)}")


if __name__ == "__main__":
    main()
