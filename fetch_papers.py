"""Fetch recent Nighttime Light (NTL), Urban/Social-RS, Nature-series, and Top-RS papers.

Queries CrossRef (newly deposited DOIs), OpenAlex (abstract & metadata enrichment + NTL search),
PubMed (NTL & health/epidemiology), and arXiv (latest RS/NTL preprints), deduplicating against
seen_papers.json. Standard library only. OPENALEX_API_KEY may be set in the environment or .env.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE_DIR = Path(__file__).resolve().parent
SEEN_PATH = BASE_DIR / "seen_papers.json"
OUT_PATH = BASE_DIR / "latest_candidates.json"

# Deliberately carries no personal address: these headers go to four outside services.
USER_AGENT = os.environ.get("MORNING_PAPER_UA", "NTLMorningPaper/2.0 (academic literature digest)")

# One entry per request that still failed after retries, so a thin issue can be told from a broken fetch.
FAILURES: list[str] = []


def load_env() -> None:
    """Read KEY=value lines from the repo's .env without overriding the real environment."""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


NTL_REGEX = re.compile(
    r"\b(night[-\s]?time\s+lights?|artificial\s+light\s+at\s+night|"
    r"light\s+at\s+night|outdoor\s+lan\b|viirs[-\s]?(dnb|day[/\-\s]night|night\w*)|"
    r"dmsp[-\s]?ols|sdgsat[-\s]?1|luojia[-\s]?[13]|black\s+marble|vnp46\w*|ntl\s+data|"
    r"night[-\s]?time\s+satellite|night[-\s]?time\s+brightness|night[-\s]?time\s+radiance)\b",
    re.IGNORECASE,
)

RS_URBAN_REGEX = re.compile(
    r"\b(remote\s+sensing|satellite|earth\s+observation|sentinel[-\s]?[1235p]?|landsat|"
    r"modis|viirs|night[-\s]?time\s+lights?|lidar|sar\b|synthetic\s+aperture\s+radar|"
    r"hyperspectral|multispectral|geospatial|geoai|google\s+earth\s+engine|gee\b|"
    r"aerial\s+imag\w*|uav\b|drone\s+imag\w*|orthophoto|airborne\s+point\s+clouds?|"
    r"urban\s+heat|land\s+surface\s+temperature|\blst\b|local\s+climate\s+zones?|\blcz\b|"
    r"impervious\s+surface|land\s+use|land\s+cover|lulc|\bndvi\b|urban\s+green\w*|urban\s+canopy|"
    r"building\s+footprint|3d\s+building|building\s+height|building\s+stock|"
    r"street\s+view|street[-\s]level\s+imag\w*|urban\s+expansion|urban\s+morphology|"
    r"urban\s+vitality|human\s+mobility|gridded\s+population|slum|informal\s+settlement|"
    r"solar\s+rooftop|light\s+pollution|"
    r"(geospatial|earth|remote\s+sensing|urban|spatial|vision[-\s]language)\s+(?:\w+\s+){0,2}foundation\s+models?)\b",
    re.IGNORECASE,
)

NOT_A_PAPER_RE = re.compile(
    r"\W*((retraction|withdrawal|removal|correction)( (notice|note))?( to\b|:|$)|(retraction|withdrawal) (notice|note)\b|"
    r"(expression of concern|corrigendum|erratum|addendum)\b|(publisher|author)s? correction|temporary removal|"
    r"(retracted|withdrawn)( article)?[:\]]|editorial board|issue information)",
    re.IGNORECASE,
)

JOURNAL_TRACK_BY_ISSN = {
    # Track B: Nature / Science / Cell Sustainability & Earth Series (13 journals)
    "0028-0836": ("nature", "Nature"),
    "1476-4687": ("nature", "Nature"),
    "2731-9997": ("nature", "Nature Cities"),
    "2041-1723": ("nature", "Nature Communications"),
    "2398-9629": ("nature", "Nature Sustainability"),
    "2661-8001": ("nature", "npj Urban Sustainability"),
    "1758-678X": ("nature", "Nature Climate Change"),
    "1758-6798": ("nature", "Nature Climate Change"),
    "2058-7546": ("nature", "Nature Energy"),
    "2397-3374": ("nature", "Nature Human Behaviour"),
    "2662-4435": ("nature", "Communications Earth & Environment"),
    "2052-4463": ("nature", "Scientific Data"),
    "2590-3322": ("nature", "One Earth"),
    "2590-3330": ("nature", "One Earth"),
    "2375-2548": ("nature", "Science Advances"),
    "0027-8424": ("nature", "PNAS"),
    "1091-6490": ("nature", "PNAS"),
    # Track C: GIScience, Urban Analytics, Planning & Social/Health-RS (15 journals)
    "0198-9715": ("urban_social", "Computers, Environment and Urban Systems (CEUS)"),
    "1873-7587": ("urban_social", "Computers, Environment and Urban Systems (CEUS)"),
    "1365-8816": ("urban_social", "International Journal of Geographical Information Science (IJGIS)"),
    "0269-3798": ("urban_social", "International Journal of Geographical Information Science (IJGIS)"),
    "1362-3087": ("urban_social", "International Journal of Geographical Information Science (IJGIS)"),
    "1365-8824": ("urban_social", "International Journal of Geographical Information Science (IJGIS)"),
    "2399-8083": ("urban_social", "Environment and Planning B: Urban Analytics and City Science (EPB)"),
    "2399-8091": ("urban_social", "Environment and Planning B: Urban Analytics and City Science (EPB)"),
    "0143-6228": ("urban_social", "Applied Geography"),
    "1873-7730": ("urban_social", "Applied Geography"),
    "2210-6707": ("urban_social", "Sustainable Cities and Society"),
    "2210-6715": ("urban_social", "Sustainable Cities and Society"),
    "0264-2751": ("urban_social", "Cities"),
    "1873-6084": ("urban_social", "Cities"),
    "0264-8377": ("urban_social", "Land Use Policy"),
    "1873-5754": ("urban_social", "Land Use Policy"),
    "0169-2046": ("urban_social", "Landscape and Urban Planning"),
    "1872-6062": ("urban_social", "Landscape and Urban Planning"),
    "0197-3975": ("urban_social", "Habitat International"),
    "1873-5428": ("urban_social", "Habitat International"),
    "0959-3780": ("urban_social", "Global Environmental Change"),
    "1872-9495": ("urban_social", "Global Environmental Change"),
    "2212-0955": ("urban_social", "Urban Climate"),
    "1610-8167": ("urban_social", "Urban Forestry & Urban Greening"),
    "1618-8667": ("urban_social", "Urban Forestry & Urban Greening"),
    "0360-1323": ("urban_social", "Building and Environment"),
    "1873-684X": ("urban_social", "Building and Environment"),
    "0921-3449": ("urban_social", "Resources, Conservation and Recycling"),
    "1879-0658": ("urban_social", "Resources, Conservation and Recycling"),
    "0160-4120": ("urban_social", "Environment International"),
    "1873-6750": ("urban_social", "Environment International"),
    # Track D: Top Remote Sensing, Digital Earth & Accessible RS Tech Reviews (10 journals)
    "0034-4257": ("top_rs", "Remote Sensing of Environment"),
    "1879-0704": ("top_rs", "Remote Sensing of Environment"),
    "0924-2716": ("top_rs", "ISPRS Journal of Photogrammetry and Remote Sensing"),
    "1872-8235": ("top_rs", "ISPRS Journal of Photogrammetry and Remote Sensing"),
    "0303-2434": ("top_rs", "Int. J. Applied Earth Observation and Geoinformation (JAG)"),
    "1569-8432": ("top_rs", "Int. J. Applied Earth Observation and Geoinformation (JAG)"),
    "1872-826X": ("top_rs", "Int. J. Applied Earth Observation and Geoinformation (JAG)"),
    "2666-0172": ("top_rs", "Science of Remote Sensing"),
    "1548-1603": ("top_rs", "GIScience & Remote Sensing"),
    "1943-7226": ("top_rs", "GIScience & Remote Sensing"),
    "1753-8947": ("top_rs", "International Journal of Digital Earth"),
    "1753-8955": ("top_rs", "International Journal of Digital Earth"),
    "1009-5020": ("top_rs", "Geo-spatial Information Science"),
    "1993-5153": ("top_rs", "Geo-spatial Information Science"),
    "2168-6831": ("top_rs", "IEEE Geoscience and Remote Sensing Magazine"),
    "2373-7468": ("top_rs", "IEEE Geoscience and Remote Sensing Magazine"),
    "2473-2397": ("top_rs", "IEEE Geoscience and Remote Sensing Magazine"),
    "0196-2892": ("top_rs", "IEEE Transactions on Geoscience and Remote Sensing"),
    "1558-0644": ("top_rs", "IEEE Transactions on Geoscience and Remote Sensing"),
    "1939-1404": ("top_rs", "IEEE JSTARS"),
    "2151-1535": ("top_rs", "IEEE JSTARS"),
}


def norm_id(raw: str) -> str:
    s = raw.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s


def strip_xml_tags(text: str | None) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", text)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def reconstruct_abstract(inv_idx: dict[str, list[int]] | None) -> str:
    if not inv_idx:
        return ""
    words: list[tuple[int, str]] = []
    for word, positions in inv_idx.items():
        for pos in positions:
            words.append((pos, word))
    words.sort(key=lambda x: x[0])
    return " ".join(w for _, w in words)


def http_get(url: str, params: dict | None = None, pause: float = 0.25, body: dict | None = None) -> bytes:
    """GET (or POST JSON when body is given) with retries; returns b"" and records the host on failure."""
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"User-Agent": USER_AGENT}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    err = ""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(full, data=data, headers=headers), timeout=25) as resp:
                raw = resp.read()
            time.sleep(pause)
            return raw
        except urllib.error.HTTPError as exc:
            err = f"HTTP {exc.code}"
            if exc.code not in (429, 500, 502, 503, 504):
                break
        except Exception as exc:  # timeouts, DNS, resets
            err = type(exc).__name__
        if attempt < 2:
            time.sleep(2.0 * (attempt + 1))
    FAILURES.append(f"{urllib.parse.urlsplit(url).netloc}: {err}")
    return b""


def get_json(url: str, params: dict | None = None, pause: float = 0.25, body: dict | None = None):
    raw = http_get(url, params, pause, body)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        FAILURES.append(f"{urllib.parse.urlsplit(url).netloc}: invalid JSON")
        return {}


def parse_crossref_item(item: dict, default_track: str) -> dict | None:
    doi = item.get("DOI")
    titles = item.get("title") or []
    if not doi or not titles:
        return None
    title = strip_xml_tags(titles[0])
    if not title:
        return None
    issns = item.get("ISSN") or []
    track = default_track
    journal = (item.get("container-title") or ["Unknown Journal"])[0]
    for issn in issns:
        if issn in JOURNAL_TRACK_BY_ISSN:
            mapped_track, mapped_journal = JOURNAL_TRACK_BY_ISSN[issn]
            journal = mapped_journal
            if default_track != "ntl":
                track = mapped_track
            break

    abstract = strip_xml_tags(item.get("abstract"))
    if NTL_REGEX.search(f"{title} {abstract}"):
        track = "ntl"

    created = ((item.get("created") or {}).get("date-time") or "")[:10]
    pub_parts = (
        (item.get("published-online") or {}).get("date-parts")
        or (item.get("published-print") or {}).get("date-parts")
        or (item.get("issued") or {}).get("date-parts")
        or [[]]
    )[0]
    pub_date = "-".join(f"{p:02d}" if i > 0 else f"{p}" for i, p in enumerate(pub_parts)) if pub_parts else created

    authors = []
    for a in (item.get("author") or [])[:5]:
        name = f"{a.get('given', '')} {a.get('family', '')}".strip() or a.get("name", "")
        if name:
            authors.append(name)

    return {
        "id": norm_id(doi),
        "doi": norm_id(doi),
        "url": f"https://doi.org/{norm_id(doi)}",
        "title": title,
        "journal": html.unescape(journal),
        "track": track,
        "created_date": created,
        "published_date": pub_date,
        "authors": authors,
        "abstract": abstract,
        "source_db": "CrossRef",
    }


def parse_openalex_work(w: dict, default_track: str) -> dict | None:
    doi_raw = w.get("doi") or w.get("id") or ""
    title = (w.get("display_name") or "").strip()
    if not doi_raw or not title:
        return None
    cid = norm_id(doi_raw)
    src_obj = (w.get("primary_location") or {}).get("source") or {}
    src = src_obj.get("display_name") or "OpenAlex Indexed"
    for issn in src_obj.get("issn") or []:
        if issn in JOURNAL_TRACK_BY_ISSN:
            mapped_track, src = JOURNAL_TRACK_BY_ISSN[issn]
            if default_track != "ntl":
                default_track = mapped_track
            break
    authors = [
        ((a.get("author") or {}).get("display_name") or "")
        for a in (w.get("authorships") or [])[:5]
        if (a.get("author") or {}).get("display_name")
    ]
    pub_date = w.get("publication_date") or ""
    return {
        "id": cid,
        "doi": cid if w.get("doi") else "",
        "url": w.get("doi") or w.get("id"),
        "title": title,
        "journal": src,
        "track": default_track,
        "created_date": pub_date,
        "published_date": pub_date,
        "authors": authors,
        "abstract": reconstruct_abstract(w.get("abstract_inverted_index")),
        "source_db": "OpenAlex",
    }


def load_seen() -> set[str]:
    if not SEEN_PATH.exists():
        return set()
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {norm_id(x) for x in data.get("seen_ids", [])}
        if isinstance(data, list):
            return {norm_id(x) for x in data}
    except Exception:
        pass
    return set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch latest NTL & Urban/RS papers")
    parser.add_argument("--days", type=int, default=5, help="Lookback window in days for newly indexed works")
    args = parser.parse_args()

    load_env()
    openalex_key = os.environ.get("OPENALEX_API_KEY", "").strip()

    now = datetime.now(timezone.utc)
    since_recent = (now - timedelta(days=args.days)).strftime("%Y-%m-%d")
    since_ntl = (now - timedelta(days=max(args.days, 10))).strftime("%Y-%m-%d")

    seen = load_seen()

    candidates: dict[str, dict] = {}

    def add_candidate(rec: dict | None, require_rs: bool = False, require_ntl: bool = False) -> None:
        if not rec or NOT_A_PAPER_RE.match(rec["title"]):
            return
        cid = rec["id"]
        if cid in seen:
            return
        text_blob = f"{rec['title']} {rec.get('abstract', '')}"
        if require_ntl and not NTL_REGEX.search(text_blob):
            return
        if require_rs and not (RS_URBAN_REGEX.search(text_blob) or NTL_REGEX.search(text_blob)):
            return
        if NTL_REGEX.search(text_blob):
            rec["track"] = "ntl"
        existing = candidates.get(cid)
        if not existing:
            candidates[cid] = rec
        else:
            if not existing.get("abstract") and rec.get("abstract"):
                existing["abstract"] = rec["abstract"]
            if rec["track"] == "ntl":
                existing["track"] = "ntl"

    # 1. CrossRef: NTL across ALL journals (including health, economics, ecology, humanities)
    for q in [
        "nighttime light",
        "night-time light",
        "artificial light at night VIIRS satellite",
        "SDGSAT-1 Luojia-1 Black Marble DMSP-OLS",
    ]:
        data = get_json(
            "https://api.crossref.org/works",
            {
                "query": q,
                "filter": f"from-created-date:{since_ntl},type:journal-article",
                "sort": "created",
                "order": "desc",
                "rows": 25,
            },
        )
        for item in (data.get("message") or {}).get("items") or []:
            add_candidate(parse_crossref_item(item, "ntl"), require_ntl=True)

    # 2a. CrossRef: 100% Urban Nature Subjournals (Nature Cities, npj Urban Sustainability)
    data = get_json(
        "https://api.crossref.org/works",
        {
            "filter": f"issn:2731-9997,issn:2661-8001,from-created-date:{since_ntl},type:journal-article",
            "sort": "created",
            "order": "desc",
            "rows": 25,
        },
    )
    for item in (data.get("message") or {}).get("items") or []:
        add_candidate(parse_crossref_item(item, "nature"), require_rs=False)

    # 2b. CrossRef: Sustainability / Climate / Energy / Human Behaviour Flagships (Nature Sust, One Earth, NCC, NE, NHB)
    data = get_json(
        "https://api.crossref.org/works",
        {
            "filter": (
                "issn:2398-9629,issn:2590-3322,issn:2590-3330,issn:1758-678X,issn:1758-6798,"
                f"issn:2058-7546,issn:2397-3374,from-created-date:{since_ntl},type:journal-article"
            ),
            "sort": "created",
            "order": "desc",
            "rows": 35,
        },
    )
    for item in (data.get("message") or {}).get("items") or []:
        rec = parse_crossref_item(item, "nature")
        if rec:
            if rec["journal"] not in {"Nature Sustainability", "One Earth"}:
                rec["_needs_rs_check"] = True
            add_candidate(rec, require_rs=False)

    # 3. CrossRef: Multidisciplinary & Earth Data Mega/Flagships (Nature, Nat Comm, Comm Earth Env, Sci Data, Sci Adv, PNAS)
    data = get_json(
        "https://api.crossref.org/works",
        {
            "query": "remote sensing satellite urban nighttime geospatial street view earth observation",
            "filter": (
                "issn:0028-0836,issn:1476-4687,issn:2041-1723,issn:2662-4435,"
                f"issn:2052-4463,issn:2375-2548,issn:0027-8424,issn:1091-6490,from-created-date:{since_recent},type:journal-article"
            ),
            "sort": "created",
            "order": "desc",
            "rows": 35,
        },
    )
    for item in (data.get("message") or {}).get("items") or []:
        add_candidate(parse_crossref_item(item, "nature"), require_rs=True)

    # 4. CrossRef: Tiered Urban / GIScience / Social-RS buckets (split by volume to prevent crowding-out)
    urban_ISSN_tiers = [
        # C1: GIScience & Urban Analytics Core (CEUS, IJGIS, EPB, Applied Geography) - 10-day window so boutique issues aren't missed
        (
            "issn:0198-9715,issn:1873-7587,issn:1365-8816,issn:1365-8824,"
            "issn:2399-8083,issn:2399-8091,issn:0143-6228,issn:1873-7730",
            since_ntl,
            35,
        ),
        # C2: Urban Studies, Planning & Global Change (Cities, Landscape & Urban Planning, LUP, Habitat Int, GEC, Urban Climate, UFUG)
        (
            "issn:0264-2751,issn:0169-2046,issn:0264-8377,issn:0197-3975,"
            "issn:0959-3780,issn:2212-0955,issn:1610-8167",
            since_recent,
            40,
        ),
        # C3: High-Volume Built Env & Health-RS (SCS, Building & Environment, RCR, Environment International)
        (
            "issn:2210-6707,issn:0360-1323,issn:0921-3449,issn:0160-4120",
            since_recent,
            45,
        ),
    ]
    for issn_filter, since_dt, rows in urban_ISSN_tiers:
        data = get_json(
            "https://api.crossref.org/works",
            {
                "filter": f"{issn_filter},from-created-date:{since_dt},type:journal-article",
                "sort": "created",
                "order": "desc",
                "rows": rows,
            },
        )
        for item in (data.get("message") or {}).get("items") or []:
            rec = parse_crossref_item(item, "urban_social")
            if rec:
                rec["_needs_rs_check"] = True
                add_candidate(rec, require_rs=False)

    # 4b. OpenAlex: Direct full-text/abstract search across all 15 Track-C Urban/GIScience journals + Sci Data / Comm Earth Env
    oa_urban_sources = (
        "S60115552|S111872859|S4210191690|S115443327|S163634330|S137445289|S80485027|"
        "S104597489|S4210229294|S130750583|S2764899123|S99909709|S56464651|S18051569|S143381477|"
        "S2607323502|S4210221880"
    )
    oa_urban_params = {
        "search": (
            '"remote sensing" OR satellite OR "nighttime light" OR "night-time light" OR Sentinel '
            'OR Landsat OR VIIRS OR "street view" OR GeoAI OR geospatial OR "urban heat" OR "foundation model"'
        ),
        "filter": f"primary_location.source.id:{oa_urban_sources},from_publication_date:{since_ntl}",
        "sort": "publication_date:desc",
        "per-page": 35,
    }
    if openalex_key:
        oa_urban_params["api_key"] = openalex_key
    oa_urban = get_json("https://api.openalex.org/works", oa_urban_params)
    for w in oa_urban.get("results") or []:
        add_candidate(parse_openalex_work(w, "urban_social"), require_rs=True)

    # 5a. CrossRef: Core Flagship RS, Digital Earth & Review Journals (RSE, ISPRS, JAG, Sci RS, GIScience & RS, IJDE, GSIS, IEEE GRSM)
    data = get_json(
        "https://api.crossref.org/works",
        {
            "filter": (
                "issn:0034-4257,issn:0924-2716,issn:1569-8432,issn:0303-2434,issn:2666-0172,"
                "issn:1548-1603,issn:1943-7226,issn:1753-8947,issn:1753-8955,issn:1009-5020,"
                f"issn:1993-5153,issn:2168-6831,issn:2473-2397,from-created-date:{since_recent},type:journal-article"
            ),
            "sort": "created",
            "order": "desc",
            "rows": 40,
        },
    )
    for item in (data.get("message") or {}).get("items") or []:
        add_candidate(parse_crossref_item(item, "top_rs"), require_rs=False)

    # 5b. CrossRef: High-volume IEEE TGRS & IEEE JSTARS (filtered for urban / NTL / foundation-model / multimodal topics)
    data = get_json(
        "https://api.crossref.org/works",
        {
            "query": "urban nighttime foundation model multimodal building land use socioeconomic street",
            "filter": (
                "issn:0196-2892,issn:1558-0644,issn:1939-1404,issn:2151-1535,"
                f"from-created-date:{since_recent},type:journal-article"
            ),
            "sort": "created",
            "order": "desc",
            "rows": 25,
        },
    )
    for item in (data.get("message") or {}).get("items") or []:
        add_candidate(parse_crossref_item(item, "top_rs"), require_rs=False)

    # 6. OpenAlex NTL search (catches OA & global journals + full abstracts)
    oa_params = {
        "search": (
            '"nighttime light" OR "night-time light" OR "artificial light at night" '
            'OR "SDGSAT-1" OR "Black Marble" OR "Luojia-1" OR "VNP46"'
        ),
        "filter": f"from_publication_date:{since_ntl},type:article",
        "sort": "publication_date:desc",
        "per-page": 25,
    }
    if openalex_key:
        oa_params["api_key"] = openalex_key
    oa_ntl = get_json("https://api.openalex.org/works", oa_params)
    for w in oa_ntl.get("results") or []:
        add_candidate(parse_openalex_work(w, "ntl"), require_ntl=True)

    # 7. PubMed: NTL & Public Health / Epidemiology
    pm_search = get_json(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        {
            "db": "pubmed",
            "term": '("nighttime light"[Title/Abstract] OR "night-time light"[Title/Abstract] OR ("artificial light at night"[Title/Abstract] AND (satellite[Title/Abstract] OR outdoor[Title/Abstract] OR VIIRS[Title/Abstract])))',
            "reldate": max(args.days * 2, 14),
            "datetype": "edat",
            "retmax": 10,
            "retmode": "json",
        },
        pause=0.35,
    )
    pm_ids = ((pm_search.get("esearchresult") or {}).get("idlist") or [])
    if pm_ids:
        pm_sum = get_json(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
            {"db": "pubmed", "id": ",".join(pm_ids), "retmode": "json"},
            pause=0.35,
        ).get("result") or {}
        for pid in pm_ids:
            doc = pm_sum.get(pid)
            if not isinstance(doc, dict):
                continue
            doi = ""
            for aid in doc.get("articleids") or []:
                if aid.get("idtype") == "doi":
                    doi = norm_id(aid.get("value", ""))
            cid = doi or f"pmid:{pid}"
            url = f"https://doi.org/{doi}" if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pid}/"
            add_candidate(
                {
                    "id": cid,
                    "doi": doi,
                    "url": url,
                    "title": strip_xml_tags(doc.get("title", "")).rstrip("."),
                    "journal": doc.get("fulljournalname") or doc.get("source") or "PubMed",
                    "track": "ntl",
                    "created_date": doc.get("epubdate") or doc.get("pubdate") or "",
                    "published_date": doc.get("epubdate") or doc.get("pubdate") or "",
                    "authors": [a.get("name", "") for a in (doc.get("authors") or [])[:5] if a.get("name")],
                    "abstract": "",
                    "source_db": "PubMed",
                },
                require_ntl=False,
            )

    # 8. arXiv: Latest NTL & Remote Sensing Foundation Model / Urban RS preprints
    try:
        arxiv_raw = http_get(
            "https://export.arxiv.org/api/query",
            {
                "search_query": 'ti:"nighttime light" OR abs:"nighttime light" OR (ti:"remote sensing" AND (ti:"foundation model" OR ti:"urban" OR ti:"multimodal"))',
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": 12,
            },
        )
        if arxiv_raw:
            root = ET.fromstring(arxiv_raw)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            cutoff_str = (now - timedelta(days=max(args.days * 2, 10))).strftime("%Y-%m-%d")
            for entry in root.findall("a:entry", ns):
                aid_url = (entry.findtext("a:id", "", ns) or "").strip()
                published = (entry.findtext("a:published", "", ns) or "")[:10]
                if published and published < cutoff_str:
                    continue
                title = re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "")).strip()
                summary = re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "")).strip()
                short_id = aid_url.rsplit("/", 1)[-1]
                cid = f"arxiv:{short_id.split('v')[0]}"
                authors = [
                    (au.findtext("a:name", "", ns) or "").strip()
                    for au in entry.findall("a:author", ns)[:5]
                ]
                track = "ntl" if NTL_REGEX.search(f"{title} {summary}") else "top_rs"
                add_candidate(
                    {
                        "id": cid,
                        "doi": "",
                        "url": aid_url,
                        "title": title,
                        "journal": "arXiv Preprint",
                        "track": track,
                        "created_date": published,
                        "published_date": published,
                        "authors": authors,
                        "abstract": summary,
                        "source_db": "arXiv",
                    }
                )
    except ET.ParseError:
        FAILURES.append("export.arxiv.org: invalid XML")

    # 9. Enrich missing abstracts (after every source has reported, so PubMed records are covered too)
    missing_dois = [
        c["doi"] for c in candidates.values() if c.get("doi") and len(c.get("abstract", "")) < 60
    ]
    for i in range(0, len(missing_dois), 40):
        batch = missing_dois[i : i + 40]
        p = {
            "filter": "doi:" + "|".join(batch),
            "per-page": 50,
            "select": "doi,abstract_inverted_index,open_access,primary_topic",
        }
        if openalex_key:
            p["api_key"] = openalex_key
        enriched = get_json("https://api.openalex.org/works", p)
        for w in enriched.get("results") or []:
            d = norm_id(w.get("doi") or "")
            if d in candidates:
                abst = reconstruct_abstract(w.get("abstract_inverted_index"))
                if abst and len(abst) > len(candidates[d].get("abstract", "")):
                    candidates[d]["abstract"] = abst
                topic = ((w.get("primary_topic") or {}).get("display_name") or "")
                if topic:
                    candidates[d]["topic"] = topic
                oa_url = ((w.get("open_access") or {}).get("oa_url") or "")
                if oa_url:
                    candidates[d]["oa_url"] = oa_url

    # 9b. Semantic Scholar often has abstracts that publishers withhold from CrossRef/OpenAlex (best effort)
    still = [c["doi"] for c in candidates.values() if c.get("doi") and len(c.get("abstract", "")) < 60]
    if still:
        before = len(FAILURES)
        rows = get_json(
            "https://api.semanticscholar.org/graph/v1/paper/batch",
            {"fields": "abstract"},
            body={"ids": [f"DOI:{d}" for d in still[:400]]},
        )
        del FAILURES[before:]  # optional source: never worth a warning
        for doi, row in zip(still, rows if isinstance(rows, list) else []):
            if row and row.get("abstract"):
                candidates[doi]["abstract"] = re.sub(r"\s+", " ", row["abstract"]).strip()

    # Group and sort by created_date descending
    grouped: dict[str, list[dict]] = {"ntl": [], "nature": [], "urban_social": [], "top_rs": []}
    for c in candidates.values():
        needs_rs = c.pop("_needs_rs_check", False)
        blob = f"{c.get('title', '')} {c.get('abstract', '')} {c.get('topic', '')}"
        if NTL_REGEX.search(blob):
            c["track"] = "ntl"
        elif needs_rs and not RS_URBAN_REGEX.search(blob):
            continue
        grouped.setdefault(c["track"], []).append(c)
    for k in grouped:
        grouped[k].sort(key=lambda x: (x.get("created_date") or x.get("published_date") or ""), reverse=True)

    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "lookback_days": args.days,
        "watched_explicit_journals": len({v[1] for v in JOURNAL_TRACK_BY_ISSN.values()}),
        "failures": FAILURES,
        "counts": {k: len(v) for k, v in grouped.items()},
        "tracks": grouped,
    }
    assert payload["watched_explicit_journals"] >= 35, "Expected >=35 explicit journals mapped"
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("FETCH_OK", json.dumps({"journals": payload["watched_explicit_journals"], **payload["counts"]}, ensure_ascii=False))
    for failure in FAILURES:
        print("FETCH_WARN", failure)


if __name__ == "__main__":
    main()
