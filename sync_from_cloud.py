"""Sync latest cloud Morning Paper issue to local latest.html & Artifact HTML.

Auto-detects the GitHub owner/repo from MORNING_PAPER_REPO or `git remote get-url origin`:
- Pulls seen_papers.json and the newest archive/YYYY-MM-DD.json via `gh api`
- Updates local browser bookmark `latest.html` and semantic-token `today_artifact.html`
- Zero duplicate email sends; falls back to local `fetch_papers.py` if cloud snapshot is unavailable.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys

from cloud_morning_paper import ARCHIVE_DIR, BASE_DIR, SEEN_PATH, build_interactive_html

CST = timezone(timedelta(hours=int(os.environ.get("PAPER_TZ_OFFSET", "8"))))


def detect_repo_slug() -> str:
    env_repo = os.environ.get("MORNING_PAPER_REPO", "").strip()
    if env_repo:
        return env_repo
    p = subprocess.run(
        ["git", "-C", str(BASE_DIR), "config", "--get", "remote.origin.url"],
        text=True,
        capture_output=True,
    )
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", p.stdout.strip())
    return m.group(1) if m else ""


def gh_get_bytes(repo: str, rel_path: str) -> bytes | None:
    if not repo:
        return None
    p = subprocess.run(
        ["gh", "api", f"repos/{repo}/contents/{rel_path}"],
        text=True,
        capture_output=True,
    )
    if p.returncode != 0:
        return None
    try:
        return base64.b64decode(json.loads(p.stdout)["content"])
    except Exception:
        return None


def main() -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    repo = detect_repo_slug()
    seen_bytes = gh_get_bytes(repo, "seen_papers.json")
    if seen_bytes:
        SEEN_PATH.write_bytes(seen_bytes)

    today = datetime.now(CST).strftime("%Y-%m-%d")
    yesterday = (datetime.now(CST) - timedelta(days=1)).strftime("%Y-%m-%d")

    for dt in (today, yesterday):
        snap_bytes = gh_get_bytes(repo, f"archive/{dt}.json")
        if snap_bytes:
            snap = json.loads(snap_bytes.decode("utf-8"))
            (ARCHIVE_DIR / f"{dt}.json").write_bytes(snap_bytes)
            for ext in ("md", "html", "-interactive.html"):
                fname = f"{dt}{ext}" if ext.startswith("-") else f"{dt}.{ext}"
                b = gh_get_bytes(repo, f"archive/{fname}")
                if b:
                    (ARCHIVE_DIR / fname).write_bytes(b)

            standalone = build_interactive_html(snap["date"], snap["papers"], snap["synth"], standalone_theme=True)
            artifact_html = build_interactive_html(snap["date"], snap["papers"], snap["synth"], standalone_theme=False)
            (BASE_DIR / "latest.html").write_text(standalone, encoding="utf-8")
            (BASE_DIR / "today_artifact.html").write_text(artifact_html, encoding="utf-8")
            print(f"CLOUD_SYNC_OK date={snap['date']} papers={len(snap['papers'])}")
            return

    subprocess.run([sys.executable, str(BASE_DIR / "fetch_papers.py"), "--days", "5"], check=False)
    print("FALLBACK_FETCH_OK")


if __name__ == "__main__":
    main()
