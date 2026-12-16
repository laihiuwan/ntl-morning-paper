"""Render the NTL & Urban-RS Morning Paper site, Markdown and email from archive/*.json. Pure functions plus build_site()."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import hashlib
from html import escape
import json
import math
from pathlib import Path
import re

NAME = "NTL & Urban-RS Morning Paper"
SCOPE = "夜光遥感、城市与 GIScience、遥感新方法，每天早上一期"

TRACKS = {
    "ntl": "夜光遥感",
    "nature": "Nature · Science · Cell 系列",
    "urban_social": "城市 · GIScience · 社科",
    "top_rs": "遥感顶刊与新技术",
}
TRACKS_SHORT = {"ntl": "夜光", "nature": "综合刊", "urban_social": "城市社科", "top_rs": "遥感"}
WEEKDAYS = "一二三四五六日"
# World map canvas. docs/assets/world.svg is drawn on exactly this grid; change both or neither.
MAP_W, MAP_H, MAP_LON0 = 1080, 442, 11.0
RASTER_DAYS = 45
RASTER_JOURNALS = 16

FONTS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@600;900'
    '&amp;family=Newsreader:opsz,wght@6..72,800&amp;family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&amp;display=swap">'
)


# Applied before first paint so a saved theme never flashes the other one.
THEME_BOOT = (
    '<script>try{const t=localStorage.getItem("ntl-morning-paper:theme");'
    'if(t==="dark"||t==="light")document.documentElement.dataset.theme=t}catch{}</script>'
)
THEME_BUTTON = (
    '<button class="theme" type="button" data-theme-toggle hidden>'
    '<svg class="i-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/></svg>'
    '<svg class="i-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/>'
    '<path d="M12 2.5v2.6M12 18.9v2.6M2.5 12h2.6M18.9 12h2.6M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/></svg>'
    "<span></span></button>"
)


# ---------- data helpers ----------

def norm_date(raw: str) -> str:
    """'2026 Dec 3' / '2026-12-03' -> '2026-12-03'; anything less precise than a day -> ''."""
    raw = (raw or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    for fmt in ("%Y %b %d", "%Y %B %d"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def online_date(p: dict, issue_day: str) -> str:
    """The day the paper went online. Publishers also deposit future cover dates; those are never shown."""
    for raw in (p.get("published_date"), p.get("created_date")):
        d = norm_date(raw or "")
        if d and d <= issue_day:
            return d
    return ""


def title_only(p: dict) -> bool:
    return len(p.get("abstract") or "") < 60


def lead_index(issue: dict) -> int:
    i = int(issue["synth"].get("lead_index") or 0)
    return i if 0 <= i < len(issue["papers"]) else 0


def rows_of(issue: dict) -> list[dict]:
    notes = {int(it["index"]): it for it in issue["synth"].get("items") or [] if "index" in it}
    lead = lead_index(issue)
    rows = []
    for i, p in enumerate(issue["papers"]):
        note = notes.get(i, {})
        # A note written from the title alone only restates it, so those papers run as one-line briefs.
        brief = title_only(p) and i != lead
        rows.append(
            {
                "n": i + 1,
                "id": p["id"],
                "doi": p.get("doi") or "",
                "track": p["track"],
                "title": p["title"],
                "url": p["url"],
                "journal": p["journal"],
                "authors": [a for a in p.get("authors") or [] if a],
                "online": online_date(p, issue["date"]),
                "title_only": title_only(p),
                "brief": brief,
                "title_zh": (note.get("title_zh") or "").strip(),
                "places": note.get("places") or [],
                "takeaway": "" if brief else (note.get("zh_takeaway") or "").strip(),
                "plain": "" if brief else re.sub(r"^\s*【[^】]{2,12}】\s*", "", note.get("plain_tech") or "").strip(),
                "lead": i == lead,
            }
        )
    return rows


def long_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.year} 年 {d.month} 月 {d.day} 日　星期{WEEKDAYS[d.weekday()]}"


def author_line(authors: list[str], limit: int = 4) -> str:
    if not authors:
        return ""
    return ", ".join(authors[:limit]) + (" 等" if len(authors) > limit else "")


def journal_short(name: str) -> str:
    m = re.search(r"\(([A-Z]{2,6})\)\s*$", name)
    return m.group(1) if m else name


# ---------- page shell ----------

def page(title: str, desc: str, body: str, ver: str, script_data: str = "") -> str:
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)}</title>\n"
        f'<meta name="description" content="{escape(desc)}">\n'
        '<meta name="theme-color" content="#0a0f20">\n'
        '<link rel="icon" href="assets/icon.svg" type="image/svg+xml">\n'
        f'{THEME_BOOT}\n{FONTS}\n<link rel="stylesheet" href="assets/paper.css?v={ver}">\n</head>\n<body>\n'
        f'{body}\n{script_data}<script src="assets/paper.js?v={ver}" defer></script>\n</body>\n</html>\n'
    )


def nav(current: str) -> str:
    def link(href: str, label: str, key: str) -> str:
        cur = ' aria-current="page"' if key == current else ""
        return f'<a href="{href}"{cur}>{label}</a>'

    return (
        '<nav class="topnav" aria-label="主导航">'
        + link("index.html", "今日", "today")
        + link("archive.html", "往期与检索", "archive")
        + '<a href="archive.html#saved">收藏 <span data-saved-count></span></a>' + THEME_BUTTON + "</nav>"
    )


FOOTER = (
    '<footer class="foot"><p>题名、作者与 DOI 取自 CrossRef、OpenAlex、PubMed 与 arXiv 的原始记录；'
    "导读由 AI 依据摘要撰写，引用前请核对原文。标注“仅据标题”的论文尚无公开摘要。</p></footer>"
)


# ---------- issue page ----------

def lights(rows: list[dict]) -> str:
    """One light per paper, grouped by track: filled = abstract read, ring = title only, large = lead."""
    out = []
    for key, label in TRACKS.items():
        group = [r for r in rows if r["track"] == key]
        if not group:
            continue
        dots = "".join(
            f'<a class="light{" is-lead" if r["lead"] else ""}{" is-ring" if r["title_only"] else ""}" '
            f'href="#p{r["n"]}" data-tip="{escape(r["title_zh"] or r["title"])}" data-sub="{escape(r["journal"])}" '
            f'aria-label="{escape(r["title_zh"] or r["title"])}"><i></i></a>'
            for r in group
        )
        out.append(
            f'<div class="lights-row"><a class="lights-label" href="#{key}">{escape(label)}</a>'
            f'<div class="lights-dots">{dots}</div><span class="lights-n">{len(group)}</span></div>'
        )
    legend = ['<span><i class="k is-lead"></i>头版</span>', '<span><i class="k"></i>已读摘要</span>']
    if any(r["title_only"] for r in rows):
        legend.append('<span><i class="k is-ring"></i>仅据标题</span>')
    return (
        f'<div class="lights" role="group" aria-label="本期 {len(rows)} 篇论文，每盏灯一篇">'
        + "".join(out)
        + f'<div class="lights-key">{"".join(legend)}</div></div>'
    )


def save_button(r: dict) -> str:
    return (
        f'<button class="save" type="button" data-save="{escape(r["id"])}" aria-pressed="false" '
        f'aria-label="收藏：{escape(r["title"])}">收藏</button>'
    )


def titles(r: dict, tag: str = "h3") -> str:
    """Chinese line first with the original title under it; the original alone where no Chinese line exists."""
    link = f'<a href="{escape(r["url"])}" target="_blank" rel="noopener">'
    if not r["title_zh"]:
        return f'<{tag} lang="en">{link}{escape(r["title"])}</a></{tag}>'
    return f'<{tag}>{link}{escape(r["title_zh"])}</a></{tag}><p class="orig" lang="en">{escape(r["title"])}</p>'


def article(r: dict) -> str:
    when = f'<time datetime="{r["online"]}">{r["online"]}</time>' if r["online"] else "<span>待刊</span>"
    if r["brief"]:
        return (
            f'<article class="paper is-brief" id="p{r["n"]}"><div class="meta"><span class="journal">'
            f'{escape(r["journal"])}</span>{when}</div><div class="copy">{titles(r, "h4")}</div>{save_button(r)}</article>'
        )
    badge = '<span class="badge">仅据标题</span>' if r["title_only"] else ""
    lead_tag = '<p class="lead-tag">头版</p>' if r["lead"] else ""
    plain = (
        f'<div class="plain"><span class="plain-label">白话</span><p>{escape(r["plain"])}</p></div>' if r["plain"] else ""
    )
    return (
        f'<article class="paper{" is-lead" if r["lead"] else ""}" id="p{r["n"]}">'
        f'<div class="meta"><span class="journal">{escape(r["journal"])}</span>{when}{badge}{save_button(r)}</div>'
        f'<div class="copy">{lead_tag}{titles(r)}'
        f'<p class="authors" lang="en">{escape(author_line(r["authors"]))}</p>'
        f'<p class="takeaway">{escape(r["takeaway"])}</p>{plain}</div></article>'
    )


def section_body(group: list[dict]) -> str:
    full = "".join(article(r) for r in group if not r["brief"])
    briefs = "".join(article(r) for r in group if r["brief"])
    return full + (f'<h3 class="briefs-head">暂时没有摘要，先列在这里</h3>{briefs}' if briefs else "")


# ---------- study-area map ----------

def project(lat: float, lon: float) -> tuple[float, float]:
    """Equal Earth (Savric et al. 2018), fitted to the MAP_W x MAP_H canvas and cropped to 78N-57S."""
    a1, a2, a3, a4 = 1.340264, -0.081106, 0.000893, 0.003796

    def raw_y(phi: float) -> tuple[float, float]:
        t = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(phi)))
        return t, a4 * t**9 + a3 * t**7 + a2 * t**3 + a1 * t

    t, y = raw_y(lat)
    lam = math.radians((lon - MAP_LON0 + 180) % 360 - 180)
    x = 2 * math.sqrt(3) * lam * math.cos(t) / (3 * (9 * a4 * t**8 + 7 * a3 * t**6 + 3 * a2 * t**2 + a1))
    top, bottom = raw_y(78)[1], raw_y(-57)[1]
    scale = MAP_H / (top - bottom)
    return MAP_W / 2 + x * scale, (top - y) * scale


def world_map(rows: list[dict], searchable: bool) -> str:
    """Study areas as lights: a point for a city or region, a wide glow for a whole country or continent."""
    spots: dict[str, dict] = {}
    for r in rows:
        for pl in r["places"]:
            spot = spots.setdefault(pl["name"], {**pl, "rows": []})
            spot["rows"].append(r)
    marks = ""
    # Glows first so that points stay on top and clickable.
    for name, sp in sorted(spots.items(), key=lambda kv: (kv[1]["scope"] != "country", -len(kv[1]["rows"]))):
        x, y = project(sp["lat"], sp["lon"])
        n = len(sp["rows"])
        cls = f'spot {"is-wide" if sp["scope"] == "country" else "is-point"} s{1 if n == 1 else 2 if n < 4 else 3}'
        pos = f'style="left:{x / MAP_W:.2%};top:{y / MAP_H:.2%}"'
        first = sp["rows"][0]
        sub = f"{n} 篇，点击查看" if searchable else (first["title_zh"] or first["title"] if n == 1 else f"{n} 篇")
        info = f'data-tip="{escape(name)}" data-sub="{escape(sub)}" aria-label="{escape(name)}：{escape(sub)}"'
        if searchable:
            marks += f'<button type="button" class="{cls}" {pos} {info} data-search="地点：{escape(name)}"><i></i></button>'
        else:
            marks += f'<a class="{cls}" {pos} {info} href="#p{first["n"]}"><i></i></a>'
    return f'<div class="world"><img src="assets/world.svg" alt="" width="{MAP_W}" height="{MAP_H}">{marks}</div>'


MAP_KEY = (
    '<span><i class="k-point"></i>城市或区域</span><span><i class="k-wide"></i>全国或大洲</span>'
)


def today_map(rows: list[dict]) -> str:
    placed = sum(1 for r in rows if r["places"])
    if not placed:
        return ""
    rest = f"另有 {len(rows) - placed} 篇没有具体研究区" if placed < len(rows) else ""
    return (
        f'<figure class="today-map"><figcaption>今日研究区</figcaption>{world_map(rows, False)}'
        f'<div class="map-key">{MAP_KEY}<span>{rest}</span></div></figure>'
    )


def archive_map(issues: list[dict]) -> str:
    rows = [r for i in issues for r in rows_of(i)]
    count: Counter = Counter(pl["name"] for r in rows for pl in r["places"])
    table = "".join(f"<tr><td>{escape(k)}</td><td>{v}</td></tr>" for k, v in count.most_common())
    placed = sum(1 for r in rows if r["places"])
    return (
        f'<figure class="raster" id="view-map"><figcaption><h2>研究区夜光图</h2><p>{placed} 篇写明了研究地点的论文，'
        f"分布在 {len(count)} 个地方。越大越亮，研究越多；点一下查看论文。</p></figcaption>{world_map(rows, True)}"
        f'<div class="map-key">{MAP_KEY}</div>'
        f'<details><summary>以表格查看全部 {len(count)} 个地点</summary><div class="rs-table"><table><thead><tr>'
        f"<th>地点</th><th>篇数</th></tr></thead><tbody>{table}</tbody></table></div></details></figure>"
    )


def issue_page(issue: dict, number: int, prev: str, nxt: str, ver: str, latest: bool) -> str:
    rows = rows_of(issue)
    lead = next(r for r in rows if r["lead"])
    sections = []
    for key, label in TRACKS.items():
        group = [r for r in rows if r["track"] == key and not r["lead"]]
        # The lead sits above the sections, but its track label in the masthead must still land somewhere.
        if group:
            sections.append(
                f'<section id="{key}"><h2>{escape(label)}</h2>' + section_body(group) + "</section>"
            )
    anchor = "" if any(r["track"] == lead["track"] and not r["lead"] for r in rows) else f' id="{lead["track"]}"'
    pager = '<nav class="pager" aria-label="相邻各期">'
    pager += f'<a href="{prev}.html" rel="prev">← {prev}</a>' if prev else "<span></span>"
    pager += f'<a href="{nxt}.html" rel="next">{nxt} →</a>' if nxt else "<span></span>"
    pager += "</nav>"
    headline = issue["synth"].get("headline_summary") or ""
    body = (
        f'<header class="night">{nav("today" if latest else "")}<div class="mast"><div class="mast-copy">'
        f'<h1 lang="en">NTL &amp; Urban-RS<br>Morning Paper</h1><p class="scope">{SCOPE}</p><p class="dateline">{long_date(issue["date"])}　第 {number} 期</p>'
        f'<p class="headline">{escape(headline)}</p></div><div class="mast-side">{today_map(rows)}{lights(rows)}</div></div></header>'
        f'<main class="sheet"><div{anchor}>{article(lead)}</div>{"".join(sections)}{pager}</main>{FOOTER}'
    )
    return page(f"{NAME} · {issue['date']}", headline, body, ver)


# ---------- archive page ----------

def raster(issues: list[dict]) -> str:
    """Journal x day grid read like a night-light image: brighter = more papers picked that day."""
    last = date.fromisoformat(issues[-1]["date"])
    first = max(date.fromisoformat(issues[0]["date"]), last - timedelta(days=RASTER_DAYS - 1))
    days = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    published = {i["date"] for i in issues}
    cells: dict[str, Counter] = defaultdict(Counter)
    for issue in issues:
        if issue["date"] in days:
            for p in issue["papers"]:
                cells[p["journal"]][issue["date"]] += 1
    ranked = sorted(cells, key=lambda j: (-sum(cells[j].values()), j))
    shown = ranked[:RASTER_JOURNALS]

    head = '<span class="rs-corner"></span>'
    for i, d in enumerate(days):
        y, m, dd = d.split("-")
        month = f"<b>{int(m)}月</b>" if i == 0 or dd == "01" else ""
        head += f'<span class="rs-day">{month}{int(dd)}</span>'
    body = ""
    for j in shown:
        body += (
            f'<button type="button" class="rs-label" data-search="{escape(j)}" title="{escape(j)}">'
            f"{escape(journal_short(j))}</button>"
        )
        for d in days:
            n = cells[j][d]
            if n:
                body += (
                    f'<a class="rs-cell l{min(n, 4)}" href="{d}.html" data-tip="{n} 篇" '
                    f'data-sub="{escape(journal_short(j))} · {d}" aria-label="{escape(j)}，{d}，{n} 篇"></a>'
                )
            else:
                body += f'<span class="rs-cell{"" if d in published else " is-gap"}"></span>'
    table = "".join(
        f"<tr><td>{escape(j)}</td><td>{sum(cells[j].values())}</td><td>{max(cells[j])}</td></tr>" for j in ranked
    )
    key = "".join(f'<span><i class="rs-cell l{n}"></i>{n if n < 4 else "4+"}</span>' for n in range(1, 5))
    return (
        '<figure class="raster" id="view-journals"><figcaption><h2>期刊夜光影像</h2>'
        f"<p>一行一种期刊，一列一天，越亮表示当天入选越多。显示最活跃的 {len(shown)} 种。</p></figcaption>"
        f'<div class="rs-scroll" tabindex="0" role="group" aria-label="期刊与日期栅格，可横向滚动">'
        f'<div class="rs-grid" style="--days:{len(days)}">{head}{body}</div></div>'
        f'<div class="rs-key"><span>篇数</span>{key}<span><i class="rs-cell is-gap"></i>当天未出刊</span></div>'
        f"<details><summary>以表格查看全部 {len(ranked)} 种期刊</summary><div class=\"rs-table\"><table><thead><tr>"
        f"<th>期刊</th><th>篇数</th><th>最近入选</th></tr></thead><tbody>{table}</tbody></table></div></details></figure>"
    )


def archive_page(issues: list[dict], ver: str) -> str:
    total = sum(len(i["papers"]) for i in issues)
    entries = []
    for issue in reversed(issues):
        rows = rows_of(issue)
        lead = next(r for r in rows if r["lead"])
        d = date.fromisoformat(issue["date"])
        counts = Counter(r["track"] for r in rows)
        mix = "　".join(f"{TRACKS_SHORT[k]} {counts[k]}" for k in TRACKS if counts[k])
        entries.append(
            f'<li><a href="{issue["date"]}.html"><span class="ar-date">{d.month} 月 {d.day} 日'
            f"<small>星期{WEEKDAYS[d.weekday()]}</small></span>"
            f'<span class="ar-lead"><span>{escape(lead["title_zh"] or lead["title"])}</span>'
            f"<small>{mix}</small></span></a></li>"
        )
    options = "".join(f'<option value="{k}">{escape(v)}</option>' for k, v in TRACKS.items())
    body = (
        f'<header class="night">{nav("archive")}<div class="mast is-archive"><h1>往期与检索</h1>'
        f'<p class="dateline">{issues[0]["date"]} 起，共 {len(issues)} 期、{total} 篇论文</p></div>'
        '<div class="views" role="group" aria-label="切换图表" hidden><button type="button" data-view="view-map" '
        'aria-pressed="true">研究区</button><button type="button" data-view="view-journals" aria-pressed="false">期刊</button></div>'
        f"{archive_map(issues)}{raster(issues)}</header>"
        '<main class="sheet"><form class="tools" role="search">'
        '<input type="search" id="q" placeholder="搜索标题、期刊、作者或导读" aria-label="搜索全部论文" autocomplete="off">'
        f'<select id="track" aria-label="板块"><option value="">全部板块</option>{options}</select>'
        '<label class="check"><input type="checkbox" id="only-saved">只看收藏</label></form>'
        '<div id="results" hidden><div class="res-bar"><p id="res-count" aria-live="polite"></p>'
        '<div><button type="button" class="btn" data-export="md">复制 Markdown</button>'
        '<button type="button" class="btn" data-export="bib">复制 BibTeX</button></div></div>'
        '<div id="res-list"></div></div>'
        f'<ol class="issues" id="issues">{"".join(entries)}</ol></main>{FOOTER}'
    )
    return page(f"往期与检索 · {NAME}", f"{NAME} 全部 {len(issues)} 期", body, ver)


# ---------- markdown & email ----------

def issue_markdown(issue: dict) -> str:
    rows = rows_of(issue)
    out = [f"# {NAME} {issue['date']}", "", f"> {issue['synth'].get('headline_summary', '')}", ""]
    for key, label in TRACKS.items():
        group = [r for r in rows if r["track"] == key]
        if not group:
            continue
        out += [f"## {label}", ""]
        for r in group:
            meta = " · ".join(x for x in (f"*{r['journal']}*", r["online"] or "待刊", author_line(r["authors"])) if x)
            out += [f"### {'[头版] ' if r['lead'] else ''}{r['title_zh'] or r['title']}", ""]
            out += [r["title"], ""] if r["title_zh"] else []
            out += [meta, ""]
            out += [r["takeaway"], ""] if r["takeaway"] else []
            if r["plain"]:
                out += [f"**白话**：{r['plain']}", ""]
            if r["title_only"]:
                out += ["（暂时没有摘要）", ""]
            out += [r["url"], ""]
    return "\n".join(out)


# Gmail drops the whole font-family rule if it contains -apple-system / BlinkMacSystemFont.
MAIL_SANS = "'Segoe UI','PingFang SC','Microsoft YaHei UI','Microsoft YaHei','Noto Sans SC',Arial,sans-serif"
MAIL_SERIF = "Georgia,'Noto Serif SC','Microsoft YaHei UI','Microsoft YaHei',serif"


def issue_email(issue: dict, site: str = "https://laihiuwan.github.io/ntl-morning-paper") -> str:
    rows = rows_of(issue)
    link = f"{site}/{issue['date']}.html"
    blocks = []
    ordered = [r for r in rows if r["lead"]] + [
        r for k in TRACKS for b in (False, True) for r in rows if r["track"] == k and r["brief"] == b and not r["lead"]
    ]
    section = None
    for r in ordered:
        name = "头版" if r["lead"] else TRACKS[r["track"]]
        if name != section:
            section = name
            blocks.append(
                f'<div style="margin:30px 0 0;padding-bottom:7px;border-bottom:1px solid #c9ced9;font:700 14px {MAIL_SANS};'
                f'color:#8a5200;">{escape(name)}</div>'
            )
        note = "　仅据标题" if r["title_only"] else ""
        size = "22px" if r["lead"] else "16px" if r["brief"] else "18px"
        orig = (
            f'<div style="margin-top:3px;font:{"15px" if r["lead"] else "13px"}/1.45 {MAIL_SERIF};color:#5c6579;">{escape(r["title"])}</div>'
            if r["title_zh"]
            else ""
        )
        block = (
            f'<div style="padding:{"12px" if r["brief"] else "18px"} 0;border-bottom:1px solid #e6e9ef;font-family:{MAIL_SANS};">'
            f'<div style="font-size:12px;color:#5c6579;">{escape(r["journal"])}　{r["online"] or "待刊"}{note}</div>'
            f'<a href="{escape(r["url"])}" style="display:block;margin-top:4px;font:700 {size}/1.4 {MAIL_SANS};'
            f'color:#141a2b;text-decoration:none;">{escape(r["title_zh"] or r["title"])}</a>{orig}'
        )
        if r["takeaway"]:
            block += f'<div style="margin-top:9px;font-size:15px;line-height:1.75;color:#2a3246;">{escape(r["takeaway"])}</div>'
        if r["plain"]:
            box = "padding:10px 13px;background:#fdf3e1;border-radius:6px;" if r["lead"] else ""
            block += (
                f'<div style="margin-top:9px;{box}font-size:14px;line-height:1.7;color:#4a3410;">'
                f'<b style="color:#8a5200;">白话</b>　{escape(r["plain"])}</div>'
            )
        blocks.append(block + "</div>")
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"></head>'
        f'<body style="margin:0;background:#eef0f4;font-family:{MAIL_SANS};"><div style="max-width:660px;margin:0 auto;background:#fff;">'
        f'<div style="background:#0a0f20;padding:30px 28px 26px;color:#e9ecf5;">'
        f'<div style="font:700 28px/1.2 {MAIL_SERIF};color:#ffd98a;">{escape(NAME)}</div>'
        f'<div style="margin-top:6px;font-size:13px;color:#e9ecf5;">{SCOPE}</div>'
        f'<div style="margin-top:6px;font-size:13px;color:#a3adc6;">{long_date(issue["date"])}　{len(rows)} 篇</div>'
        f'<div style="margin-top:16px;font-size:15px;line-height:1.8;">{escape(issue["synth"].get("headline_summary") or "")}</div>'
        f'<a href="{link}" style="display:inline-block;margin-top:18px;padding:9px 18px;background:#f0a93c;border-radius:6px;'
        f'color:#1a1204;font-size:14px;font-weight:700;text-decoration:none;">打开网页版</a></div>'
        f'<div style="padding:0 28px 28px;">{"".join(blocks)}'
        '<div style="margin-top:20px;font-size:12px;line-height:1.6;color:#5c6579;">题名与 DOI 取自 CrossRef、OpenAlex、'
        "PubMed 与 arXiv；导读由 AI 依据摘要撰写，引用前请核对原文。</div></div></div></body></html>"
    )


# ---------- build ----------

def build_site(issues: list[dict], docs: Path) -> int:
    assets = docs / "assets"
    ver = hashlib.sha256(b"".join((assets / f).read_bytes() for f in ("paper.css", "paper.js", "world.svg"))).hexdigest()[:8]

    def put(name: str, text: str) -> None:
        (docs / name).write_text(text, encoding="utf-8", newline="\n")

    days = [i["date"] for i in issues]
    for n, issue in enumerate(issues):
        latest = n == len(issues) - 1
        html = issue_page(issue, n + 1, days[n - 1] if n else "", "" if latest else days[n + 1], ver, latest)
        put(f"{issue['date']}.html", html)
        if latest:
            put("index.html", html)
    put("archive.html", archive_page(issues, ver))
    index = [
        {**{k: r[k] for k in ("id", "doi", "n", "track", "title", "url", "journal", "authors", "online", "title_only",
                              "takeaway", "plain", "title_zh", "brief")},
         "places": [pl["name"] for pl in r["places"]], "issue": issue["date"]}
        for issue in reversed(issues)
        for r in rows_of(issue)
    ]
    put("papers.json", json.dumps(index, ensure_ascii=False, separators=(",", ":")))
    (docs / ".nojekyll").touch()
    return len(issues) + 2
