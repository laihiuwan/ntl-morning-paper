---
trigger: always_on
---

# Workspace Instructions: NTL & Urban-RS Morning Paper

Whenever the user asks to run, sync, or view today's morning paper (e.g., "跑一下今天的早报", "生成今天的早报", "同步早报") in this workspace:

1. **Sync from Cloud First (Zero Duplicate Email)**:
   - GitHub Actions runs automatically every morning (`07:23` primary + `08:13` failover `Asia/Shanghai`), publishes GitHub Pages (`docs/`), and sends the email digest. Do NOT send a duplicate email locally unless explicitly asked.
   - Run `sync_from_cloud.py` using the active Python interpreter (`python sync_from_cloud.py` or your Conda/venv `python.exe`).
   - If `CLOUD_SYNC_OK` is printed, `latest.html` and `today_artifact.html` are updated with today's cloud-curated issue: write `today_artifact.html` to `<Artifact Directory Path>/morning_paper_YYYY_MM_DD.html` (`UserFacing: true`, `RequestFeedback: false`).
   - If `FALLBACK_FETCH_OK` is printed, curate `latest_candidates.json` with Chinese commentary (`中文导读` + `非硬核白话拆解`, zero fabrication) into `<Artifact Directory Path>/morning_paper_YYYY_MM_DD.html` and `latest.html`.

2. **Gmail & Traditional Chinese Windows Typography Rule**:
   - Never include `-apple-system` or `BlinkMacSystemFont` in inline email `font-family` rules (Gmail's CSS sanitizer drops the entire `font-family` declaration when vendor-prefixed tokens appear, causing mixed JhengHei/SimSun glyph fallback on `zh-HK`/`zh-TW` Windows). Keep `EMAIL_FONT` / `EMAIL_TITLE_FONT` in `cloud_morning_paper.py`.
