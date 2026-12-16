"""NTL & Urban-RS Morning Paper pipeline. Claude is the editor; this script does everything mechanical.

    python paper.py prepare            fetch, rank, write work/brief.json for the editor
    python paper.py publish            validate work/notes.json, archive it, rebuild the site
    python paper.py rebuild            re-render every page in docs/ from archive/*.json
    python paper.py mail [--date D]    send an issue by email (needs GMAIL_* in .env)

Standard library only.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import fetch_papers
import site_render

BASE_DIR = Path(__file__).resolve().parent
ARCHIVE_DIR = BASE_DIR / "archive"
WORK_DIR = BASE_DIR / "work"
BRIEF_PATH = WORK_DIR / "brief.json"
NOTES_PATH = WORK_DIR / "notes.json"
TZ = timezone(timedelta(hours=8))

# How many candidates of each track the editor gets to choose from, and how many may run.
SHORTLIST = {"ntl": 12, "nature": 7, "urban_social": 9, "top_rs": 9}
MAX_ITEMS = 18

PRIORITY_RE = re.compile(
    r"\b(urban|city|cities|night[-\s]?time|population|building|street|mobility|foundation\s+model|"
    r"multimodal|vision[-\s]language|socioeconomic|poverty|health|heat|climate|land\s+use|review|tutorial)\b",
    re.IGNORECASE,
)


def today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def issue_dates() -> list[str]:
    return sorted(p.stem for p in ARCHIVE_DIR.glob("*.json"))


def has_abstract(p: dict) -> bool:
    return len(p.get("abstract") or "") >= 60


def rank(p: dict) -> tuple:
    """Papers with a readable abstract first, then topical fit, then recency (never a future date)."""
    text = f"{p.get('title', '')} {p.get('abstract', '')}"
    return (has_abstract(p), bool(PRIORITY_RE.search(text)), site_render.online_date(p, today()) or "")


def cmd_prepare(args: argparse.Namespace) -> None:
    day = today()
    if (ARCHIVE_DIR / f"{day}.json").exists() and not args.force:
        print(f"ALREADY_PUBLISHED {day}")
        return

    # Look back far enough to cover any mornings that were missed.
    past = [d for d in issue_dates() if d < day]
    gap = (date.fromisoformat(day) - date.fromisoformat(past[-1])).days if past else 7
    days = args.days or min(max(gap + 3, 5), 21)
    subprocess.run([sys.executable, str(BASE_DIR / "fetch_papers.py"), "--days", str(days)], check=True)

    data = read_json(fetch_papers.OUT_PATH)
    if not sum(data["counts"].values()):
        raise SystemExit("FETCH_FAILED " + "; ".join(data["failures"]) if data["failures"] else "NO_NEW_PAPERS")

    papers = []
    for track, limit in SHORTLIST.items():
        papers += sorted(data["tracks"].get(track) or [], key=rank, reverse=True)[:limit]
    for p in papers:
        p["has_abstract"] = has_abstract(p)
    write_json(BRIEF_PATH, {"date": day, "failures": data["failures"], "papers": papers})
    NOTES_PATH.unlink(missing_ok=True)
    print(f"BRIEF_OK {day} lookback={days}d papers={len(papers)} with_abstract={sum(map(has_abstract, papers))}")


def check_notes(brief: dict, notes: dict) -> list[str]:
    """Everything that can be checked about the editor's copy without judgement."""
    by_id = {p["id"]: p for p in brief["papers"]}
    errors: list[str] = []
    items = notes.get("items") or []
    ids = [it.get("id") for it in items]
    if not items:
        errors.append("items is empty")
    if len(items) > MAX_ITEMS:
        errors.append(f"{len(items)} items, at most {MAX_ITEMS}")
    if len(set(ids)) != len(ids):
        errors.append("an id appears twice in items")
    if notes.get("lead_id") not in ids:
        errors.append("lead_id must be the id of one of the items")
    if not (notes.get("headline") or "").strip():
        errors.append("headline is empty")
    for pid in [*ids, *(notes.get("skip") or [])]:
        if pid not in by_id:
            errors.append(f"{pid}: not in work/brief.json")
    for pid in set(ids) & set(notes.get("skip") or []):
        errors.append(f"{pid}: both in items and skip")
    bare = sum(1 for i in ids if i in by_id and not has_abstract(by_id[i]))
    if bare * 3 > len(items):
        errors.append(f"{bare} of {len(items)} items have no abstract, at most a third may")
    lead = by_id.get(notes.get("lead_id"))
    if lead and not has_abstract(lead):
        errors.append("the lead must have an abstract")
    for it in items:
        p = by_id.get(it.get("id"))
        if not p:
            continue
        errors += check_places(p, it)
        if len(it.get("title_zh") or "") > 40:
            errors.append(f"{it['id']}: title_zh is longer than 40 characters")
        for field in ("title_zh", "takeaway", "plain"):
            text = (it.get(field) or "").strip()
            if not text:
                if field != "title_zh" and not has_abstract(p):
                    continue  # shown as a one-line brief
                errors.append(f"{it['id']}: {field} is empty")
                continue
            # A figure in the Chinese copy has to exist in the record it describes.
            source = f"{p['title']} {p.get('abstract', '')}".replace(",", "")
            known = set(re.findall(r"\d+(?:\.\d+)?", source))
            for num in re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")):
                if num not in known:
                    errors.append(f"{it['id']}: {field} says {num}, which is not in the title or abstract")
    return errors


def check_places(p: dict, item: dict) -> list[str]:
    """A light on the map needs its place name in the record itself."""
    errors = []
    source = f"{p['title']} {p.get('abstract', '')}"
    for pl in item.get("places") or []:
        where = f"{item['id']}: place {pl.get('name') or pl}"
        if not pl.get("name") or not pl.get("evidence") or pl["evidence"] not in source:
            errors.append(f"{where}: evidence must be copied exactly from the title or abstract")
        if pl.get("scope") not in ("point", "country"):
            errors.append(f"{where}: scope must be point or country")
        lat, lon = pl.get("lat"), pl.get("lon")
        if not (isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and -57 <= lat <= 78 and -180 <= lon <= 180):
            errors.append(f"{where}: lat must be -57..78 and lon -180..180")
    return errors


def cmd_publish(_: argparse.Namespace) -> None:
    brief, notes = read_json(BRIEF_PATH), read_json(NOTES_PATH)
    errors = check_notes(brief, notes)
    if errors:
        raise SystemExit("NOTES_INVALID\n- " + "\n- ".join(errors))

    by_id = {p["id"]: p for p in brief["papers"]}
    order = {t: i for i, t in enumerate(site_render.TRACKS)}
    items = sorted(notes["items"], key=lambda it: order[by_id[it["id"]]["track"]])
    papers = [by_id[it["id"]] for it in items]
    issue = {
        "date": brief["date"],
        "editor": "Claude",
        "papers": papers,
        "synth": {
            "headline_summary": notes["headline"].strip(),
            "lead_index": [it["id"] for it in items].index(notes["lead_id"]),
            "items": [
                {
                    "index": i,
                    "title_zh": it["title_zh"].strip(),
                    "zh_takeaway": (it.get("takeaway") or "").strip(),
                    "plain_tech": (it.get("plain") or "").strip(),
                    "places": it.get("places") or [],
                }
                for i, it in enumerate(items)
            ],
        },
    }
    write_json(ARCHIVE_DIR / f"{brief['date']}.json", issue)
    (ARCHIVE_DIR / f"{brief['date']}.md").write_text(
        site_render.issue_markdown(issue), encoding="utf-8", newline="\n"
    )

    seen = read_json(fetch_papers.SEEN_PATH).get("seen_ids", []) if fetch_papers.SEEN_PATH.exists() else []
    merged = list(dict.fromkeys([*seen, *(p["id"] for p in papers), *(notes.get("skip") or [])]))
    write_json(
        fetch_papers.SEEN_PATH,
        {"updated_at": datetime.now(TZ).isoformat(timespec="seconds"), "seen_ids": merged},
    )
    rebuild()
    print(f"PUBLISH_OK {brief['date']} papers={len(papers)} skipped={len(notes.get('skip') or [])}")


def rebuild() -> None:
    issues = [read_json(ARCHIVE_DIR / f"{d}.json") for d in issue_dates()]
    count = site_render.build_site(issues, BASE_DIR / "docs")
    print(f"SITE_OK issues={len(issues)} pages={count}")


def cmd_mail(args: argparse.Namespace) -> None:
    import smtplib
    from email.message import EmailMessage

    fetch_papers.load_env()
    user = os.environ.get("GMAIL_USER", "").strip()
    password = re.sub(r"\s+", "", os.environ.get("GMAIL_APP_PASSWORD", ""))
    to = [a.strip() for a in (os.environ.get("GMAIL_TO") or user).split(",") if a.strip()]
    if not (user and password):
        print("MAIL_SKIPPED no GMAIL_USER / GMAIL_APP_PASSWORD in .env")
        return
    day = args.date or today()
    marker = WORK_DIR / f"mailed-{day}"
    if marker.exists() and not args.force:
        print(f"MAIL_SKIPPED {day} was already sent")
        return
    issue = read_json(ARCHIVE_DIR / f"{day}.json")
    msg = EmailMessage()
    msg["Subject"] = f"Morning Paper {day}｜{issue['papers'][site_render.lead_index(issue)]['title'][:80]}"
    msg["From"] = f"NTL & Urban-RS Morning Paper <{user}>"
    msg["To"] = ", ".join(to)
    msg.set_content(site_render.issue_markdown(issue))
    msg.add_alternative(site_render.issue_email(issue), subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)
    WORK_DIR.mkdir(exist_ok=True)
    marker.touch()
    print(f"MAIL_OK {day} recipients={len(to)}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--days", type=int, help="lookback window; default covers the gap since the last issue")
    p.add_argument("--force", action="store_true", help="prepare again even if today's issue exists")
    p.set_defaults(run=cmd_prepare)
    sub.add_parser("publish").set_defaults(run=cmd_publish)
    sub.add_parser("rebuild").set_defaults(run=lambda _: rebuild())
    p = sub.add_parser("mail")
    p.add_argument("--date")
    p.add_argument("--force", action="store_true")
    p.set_defaults(run=cmd_mail)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
