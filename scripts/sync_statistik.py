#!/usr/bin/env python3
"""Synchronize Darmstadt municipal statistics catalog, core PDFs, and Open Data metadata.

Reads the local snapshot HTML (`Statistik _ Wissenschaftsstadt Darmstadt.html`) as well as
live official subpages on darmstadt.de and opendata.darmstadt.de (with timeout=8 and
graceful error handling), downloads current core PDFs into `data/statistik/pdfs/`,
and writes:
  - `data/statistik/katalog.json`
  - `data/statistik/datasets_catalog.json` (ready for SQLite `datasets_fts`)
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup, Tag

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML = REPO_ROOT / "data" / "snapshots" / "darmstadt_statistik.html"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "statistik"
BASE_URL = "https://www.darmstadt.de"
OPENDATA_BASE_URL = "https://opendata.darmstadt.de"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) DarmstadtKommunaldatenSync/1.1"

FILE_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".xls", ".json", ".zip", ".xml", ".geojson"}
GENERIC_LINK_TEXTS = {
    "",
    "datei herunterladen",
    "herunterladen",
    "download",
    "mehr dazu",
    "mehr infos dazu",
    "zu den veröffentlichungen",
    "hier",
    "pdf-dokument",
    "pdf",
    "zum open data portal",
    "ältere umfragen finden sie hier.",
}

STATISTIK_SUBPAGES: list[tuple[str, str]] = [
    ("Statistik aktuell", "https://www.darmstadt.de/standort/statistik/statistik-aktuell"),
    ("Darmstadt im Fokus", "https://www.darmstadt.de/standort/statistik/darmstadt-im-fokus"),
    ("Faltblatt", "https://www.darmstadt.de/standort/statistik/faltblatt"),
    ("Statistisches Jahrbuch", "https://www.darmstadt.de/standort/statistik/statistisches-jahrbuch"),
    ("Open Data", "https://www.darmstadt.de/standort/statistik/open-data"),
    ("Umfragen", "https://www.darmstadt.de/standort/statistik/umfragen"),
    ("Bevölkerungsprognose", "https://www.darmstadt.de/standort/statistik/bevoelkerungsprognose"),
    ("Archiv", "https://www.darmstadt.de/standort/statistik/archiv"),
    ("Archiv / Datenreport", "https://www.darmstadt.de/standort/statistik/archiv/datenreport"),
    (
        "Archiv / Statistische Berichte",
        "https://www.darmstadt.de/standort/statistik/archiv/statistische-berichte",
    ),
    (
        "Archiv / Statistische Mitteilungen",
        "https://www.darmstadt.de/standort/statistik/archiv/statistische-mitteilungen",
    ),
    (
        "Sozialatlas",
        "https://www.darmstadt.de/leben/soziales/sozialatlas-der-wissenschaftsstadt-darmstadt",
    ),
    (
        "Bildungsbericht",
        "https://www.darmstadt.de/leben/bildung/bildungsmanagement/bildungsbericht-1",
    ),
]

MANDATORY_FILENAMES = {
    "Dadabla-10-2026.pdf",
    "Statistik_aktuell_6_2026_Bevölkerung.pdf",
    "Statistik_aktuell_05_2026_Verkehr.pdf",
}

CORE_DOWNLOAD_CATEGORIES = {
    "Hauptseite Statistik",
    "Statistik aktuell",
    "Darmstadt im Fokus",
    "Faltblatt",
    "Open Data",
    "Bevölkerungsprognose",
    "Sozialatlas",
}

# Fallback Open Data catalog entries (used if opendata.darmstadt.de is unreachable/times out)
OPEN_DATA_PORTAL_BASE: list[dict[str, str]] = [
    {
        "portal": "opendata_darmstadt",
        "dataset_id": "opendata-portal-darmstadt",
        "title": "Open-Data-Portal der Wissenschaftsstadt Darmstadt",
        "description": (
            "Zentrales Open-Data-Portal der Wissenschaftsstadt Darmstadt mit maschinenlesbaren "
            "Datensätzen aus Verwaltung, Statistik, Bevölkerung, Verkehr, Umwelt, Bauen und Haushalt "
            "zur freien Nutzung (verlinkt über darmstadt.de/standort/statistik/open-data)."
        ),
        "tags": "Open Data, Portal, maschinenlesbar, Darmstadt, Statistik, Verwaltung",
        "license": "Datenlizenz Deutschland (dl-by-de/2.0 & dl-zero-de/2.0)",
        "url": "https://opendata.darmstadt.de",
    },
    {
        "portal": "opendata_darmstadt",
        "dataset_id": "opendata-nutzungsbedingungen-lizenzen",
        "title": "Open Data Darmstadt – Nutzungsbedingungen, Kontakt und Lizenzen",
        "description": (
            "Informationen zu Lizenzen, Nutzungsbedingungen und Ansprechpartnern "
            "(offenedaten@darmstadt.de) für offene Datensätze der Wissenschaftsstadt Darmstadt."
        ),
        "tags": "Open Data, Lizenzen, Nutzungsbedingungen, Kontakt",
        "license": "Offene Daten / portalrechtliche Hinweise",
        "url": "https://opendata.darmstadt.de/page/nutzungsbedingungen-kontakt-lizenzen",
    },
]

# Documented fallback datasets from Statistik_aktuell_3_2026_Open_Data.pdf (used only if live portal times out)
OPEN_DATA_FALLBACK_DATASETS: list[tuple[str, str, str]] = [
    ("Bevölkerungsbestand", "Bevölkerung", "Personenzahlen nach statistischen Bezirken (seit 2019, quartalsweise)"),
    ("Bevölkerungsentwicklung", "Bevölkerung", "Quartalsweise Bevölkerungsentwicklung in Darmstadt"),
    ("Bevölkerungswanderung", "Bevölkerung", "Zu-, Fort- und Umzüge in Darmstadt"),
    ("Bevölkerung nach Geburtsjahr und Geschlecht", "Bevölkerung", "Einwohner nach Geburtsjahrgang und Geschlecht"),
    ("Altersstruktur der Bevölkerung", "Bevölkerung", "Bevölkerung nach Altersgruppen auf Bezirksebene"),
    ("Altersstruktur der ausländischen Bevölkerung", "Bevölkerung", "Ausländische Bevölkerung nach Altersgruppen"),
    ("Altersstruktur der Bevölkerung mit Einwanderungsgeschichte", "Bevölkerung", "Bevölkerung mit Einwanderungsgeschichte"),
    ("Altersstruktur der Bevölkerung mit Migrationshintergrund", "Bevölkerung", "Bevölkerung mit Migrationshintergrund"),
    ("Häufigste Nationalitäten der ausländischen Bevölkerung", "Bevölkerung", "Rangliste häufigster Staatsangehörigkeiten"),
    ("Nationalitätengruppen der ausländischen Bevölkerung", "Bevölkerung", "Ausländische Bevölkerung nach Nationalitätengruppen"),
    ("Haushalte in Darmstadt", "Bevölkerung", "Haushaltsstrukturen in Darmstadt"),
    ("Statistische Bezirke Darmstadt", "Geo", "Geodaten der 37 statistischen Bezirke Darmstadts (dl-zero-de/2.0)"),
    ("Statistische Stadtteile Darmstadt", "Geo", "Geodaten der 9 Darmstädter Stadtteile (dl-zero-de/2.0)"),
    ("Wohngebäudebestand", "Bauen und Wohnen", "Jährliche Anzahl der Wohngebäude"),
    ("Wohnungsbestand", "Bauen und Wohnen", "Jährlicher Wohnungsbestand nach Raumzahl"),
    ("Bundestagswahlen: Wahlbezirke", "Politik und Wahlen", "Wahlbezirke zu Bundestagswahlen"),
    ("Bundestagswahlen in Darmstadt", "Politik und Wahlen", "Zeitreihen der Bundestagswahlen in Darmstadt"),
    ("Europawahlen in Darmstadt", "Politik und Wahlen", "Zeitreihen der Europawahlen in Darmstadt"),
    ("Kommunalwahlen in Darmstadt", "Politik und Wahlen", "Zeitreihen der Kommunalwahlen in Darmstadt"),
    ("Landtagswahlen in Darmstadt", "Politik und Wahlen", "Zeitreihen der Landtagswahlen in Darmstadt"),
    ("Leistungen nach SGB II", "Soziales", "Quartalsdaten SGB II auf Bezirksebene seit 2019 (BA)"),
    ("Sozialatlas 2025", "Soziales", "Maschinenlesbare Tabellen des Sozialatlas Darmstadt 2025"),
    ("Kreuzungspläne Stadt Darmstadt", "Transport und Verkehr", "Übersichtspläne und Standorte der Ampelanlagen"),
    ("Verkehrsdaten im Rohformat 2022–2026", "Transport und Verkehr", "Sensordaten an Ampelanlagen in minütlicher Auflösung"),
    ("Monatliche Durchschnittstemperatur ab 1961", "Umwelt und Klima", "DWD-Monatswerte Temperatur Darmstadt ab 1961"),
    ("Monatliche Höchstwerte Lufttemperatur ab 1961", "Umwelt und Klima", "DWD-Monatshöchstwerte ab 1961"),
    ("Monatliche Tiefstwerte Lufttemperatur ab 1961", "Umwelt und Klima", "DWD-Monatstiefstwerte ab 1961"),
    ("Jährliche Extremwerte Lufttemperatur ab 1961", "Umwelt und Klima", "DWD-Jahresextremwerte ab 1961"),
    ("Monatliche Niederschlagsmengen ab 1961", "Umwelt und Klima", "DWD-Niederschlagsmengen ab 1961"),
    ("Beschäftigte", "Wirtschaft und Arbeit", "Sozialversicherungspflichtig Beschäftigte nach Bezirken (BA)"),
    ("Arbeitslosigkeit", "Wirtschaft und Arbeit", "Arbeitslose nach Bezirken (BA)"),
    ("Schüler und Schülerinnen", "Bildung und Wissenschaft", "Schülerzahlen seit Schuljahr 2004/2005"),
    ("Studierende", "Bildung und Wissenschaft", "Studierendenzahlen im Wintersemester seit 1980"),
]


@dataclass
class CatalogItem:
    """Normalized catalog entry for a publication, data download, or thematic subpage."""

    url: str
    title: str
    category: str
    source_page: str
    file_format: str
    year: int | None = None
    size_hint: str = ""
    description: str = ""
    local_path: str | None = None
    download_status: str = "not_selected"
    title_is_fallback: bool = False
    all_categories: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": make_slug_id(self.url, self.title),
            "title": self.title,
            "category": self.category,
            "all_categories": self.all_categories,
            "source_page": self.source_page,
            "year": self.year,
            "format": self.file_format,
            "url": self.url,
            "size_hint": self.size_hint,
            "description": self.description,
            "local_path": self.local_path,
            "download_status": self.download_status,
        }


def clean_ws(text: str) -> str:
    """Collapse internal whitespace to single spaces."""
    return " ".join(text.split()).strip()


def make_slug_id(url: str, title: str) -> str:
    """Create a deterministic, readable slug ID for a catalog or dataset entry."""
    parsed = urllib.parse.urlparse(url)
    stem = Path(urllib.parse.unquote(parsed.path)).stem or title
    base = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß]+", "-", stem.lower()).strip("-")
    base = (
        base.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    if not base:
        base = "eintrag"
    short_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return f"{base[:64]}-{short_hash}"


def detect_format(url: str) -> str:
    """Infer file format from URL path extension, defaulting to 'html'."""
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path).lower()
    suffix = Path(path).suffix
    if suffix in FILE_EXTENSIONS:
        return suffix.lstrip(".")
    return "html"


def sanitize_filename(url: str, fallback_title: str = "dokument") -> str:
    """Build a clean, safe local filename from the URL path while preserving UTF-8 umlauts."""
    parsed = urllib.parse.urlparse(url)
    raw_name = urllib.parse.unquote(Path(parsed.path).name)
    if not raw_name:
        raw_name = f"{fallback_title}.pdf"
    p = Path(raw_name)
    suffix = p.suffix.lower() or ".pdf"
    stem = p.stem
    stem = re.sub(r'["„“”\'`]+', "", stem)
    stem = re.sub(r"[\\/:*?<>|]+", "-", stem)
    stem = re.sub(r"\s+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("._-")
    if not stem:
        stem = "dokument"
    if len(stem) > 160:
        stem = stem[:160].rstrip("._-")
    return f"{stem}{suffix}"


def infer_year(title: str, url: str, context_text: str = "") -> int | None:
    """Extract plausible publication year (1995-2035), ignoring '/Dateistruktur2024/'."""
    cleaned_url = re.sub(r"Dateistruktur\d{4}", "", urllib.parse.unquote(url))
    m_path = re.search(r"/(20[0-3]\d)/", cleaned_url)
    if m_path:
        return int(m_path.group(1))

    for source in (title, Path(cleaned_url).name, context_text):
        years = [int(y) for y in re.findall(r"\b(199\d|20[0-3]\d)\b", source)]
        if years:
            pub_years = [y for y in years if y <= 2028]
            return max(pub_years) if pub_years else max(years)

    m_short = re.search(r"(?:_|/|-)(\d{2})(?:\.|_|$)", Path(cleaned_url).stem)
    if m_short:
        yy = int(m_short.group(1))
        if 10 <= yy <= 30:
            return 2000 + yy
    m_wahl = re.search(r"(?:BTW|LTW|KW|EW)(\d{2})", cleaned_url, re.IGNORECASE)
    if m_wahl:
        return 2000 + int(m_wahl.group(1))
    return None


def extract_size_hint(text: str) -> str:
    """Extract human-readable file size like '216 KB' or '1 MB' from container text."""
    m = re.search(r"\b(\d+(?:[.,]\d+)?\s*(?:KB|MB|GB))\b", text, re.IGNORECASE)
    return m.group(1).upper() if m else ""


def strip_navigation_chrome(root: Tag) -> Tag:
    """Remove breadcrumbs, sidebars, and nav menus inside <main> to prevent context pollution."""
    for sel in (
        "nav",
        "aside",
        ".breadcrumb",
        ".subnavigation",
        ".sidebar",
        ".menu",
        ".footer",
    ):
        for el in root.select(sel):
            el.decompose()
    return root


def extract_context_for_link(anchor: Tag) -> tuple[str, str, str, bool]:
    """Extract (candidate_title, size_hint, description, is_generic) from tight DOM context."""
    anchor_text = clean_ws(anchor.get_text(" ", strip=True))
    is_generic = anchor_text.lower() in GENERIC_LINK_TEXTS
    candidate_title = anchor_text
    size_hint = ""
    description = ""

    # 1. Media block: <div class="media"><div class="media-body"><p class="media-heading">...</p>...
    media_div = anchor.find_parent(class_="media")
    if media_div:
        heading = media_div.find(class_="media-heading")
        heading_text = clean_ws(heading.get_text(" ", strip=True)) if heading else ""
        full_text = clean_ws(media_div.get_text(" ", strip=True))
        size_hint = extract_size_hint(full_text)
        if is_generic and heading_text:
            candidate_title = heading_text
            is_generic = False
        cleaned_desc = re.sub(r"\bDatei Herunterladen\b", "", full_text, flags=re.IGNORECASE)
        description = clean_ws(cleaned_desc)[:350]
        return candidate_title, size_hint, description, is_generic

    # 2. Table row: <tr><td>Title</td><td>421 KB</td></tr>
    tr = anchor.find_parent("tr")
    if tr:
        cells = [clean_ws(td.get_text(" ", strip=True)) for td in tr.find_all(["td", "th"])]
        row_text = " | ".join(c for c in cells if c)
        size_hint = extract_size_hint(row_text)
        if is_generic and cells and cells[0]:
            candidate_title = cells[0]
            is_generic = False
        description = row_text[:350]
        return candidate_title, size_hint, description, is_generic

    # 3. Tight highlight/content frame (avoid outer page layout wrappers like 'card-content')
    frame = anchor.find_parent(class_=lambda c: c and ("frame-type-" in c or "teaser" in c))
    if frame:
        h = frame.find(["h1", "h2", "h3", "h4"])
        h_text = clean_ws(h.get_text(" ", strip=True)) if h else ""
        full_text = clean_ws(frame.get_text(" ", strip=True))
        size_hint = extract_size_hint(full_text)
        if is_generic and h_text:
            candidate_title = h_text
            is_generic = False
        description = full_text[:350]
        return candidate_title, size_hint, description, is_generic

    # 4. Paragraph or list item
    para = anchor.find_parent(["p", "li"])
    if para:
        para_text = clean_ws(para.get_text(" ", strip=True))
        size_hint = extract_size_hint(para_text)
        description = para_text[:350]

    return candidate_title, size_hint, description, is_generic


def find_accordion_year_heading(tag: Tag) -> str:
    """Find nearest parent accordion header text (e.g. '2024', 'Statistische Mitteilungen')."""
    card = tag.find_parent(class_="card")
    if card:
        header = card.find(class_="card-header")
        if header:
            return clean_ws(header.get_text(" ", strip=True))
    return ""


def parse_links_from_html(
    html: str,
    page_url: str,
    category: str,
    include_thematic_links: bool = False,
) -> list[CatalogItem]:
    """Parse all relevant file and optional thematic links from an HTML document's main content."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.find("main") or soup
    strip_navigation_chrome(main)

    items_by_url: dict[str, CatalogItem] = {}

    for a in main.find_all("a", href=True):
        raw_href = a["href"].strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        abs_url = urllib.parse.urljoin(page_url, raw_href)
        parsed = urllib.parse.urlparse(abs_url)
        norm_url = urllib.parse.urlunparse(parsed._replace(fragment=""))

        fmt = detect_format(norm_url)
        is_file = fmt != "html"
        is_stat_subpage = (
            include_thematic_links
            and parsed.netloc in ("www.darmstadt.de", "opendata.darmstadt.de")
            and (
                "/standort/statistik" in parsed.path
                or "sozialatlas" in parsed.path
                or "bildungsbericht" in parsed.path
                or "opendata.darmstadt.de" in parsed.netloc
            )
        )
        if not (is_file or is_stat_subpage):
            continue

        title, size_hint, description, is_generic = extract_context_for_link(a)
        acc_heading = find_accordion_year_heading(a)
        title_is_fallback = False

        if "Open_Data_Strategie" in norm_url and is_generic:
            title = "Open-Data-Strategie der Wissenschaftsstadt Darmstadt"
            is_generic = False
        elif is_generic:
            title = Path(urllib.parse.unquote(parsed.path)).stem or norm_url
            title_is_fallback = True

        year = infer_year(title, norm_url, f"{acc_heading} {description}")

        if norm_url not in items_by_url:
            items_by_url[norm_url] = CatalogItem(
                url=norm_url,
                title=title,
                category=category,
                source_page=page_url,
                file_format=fmt,
                year=year,
                size_hint=size_hint,
                description=description or title,
                title_is_fallback=title_is_fallback,
                all_categories=[category],
            )
        else:
            existing = items_by_url[norm_url]
            if existing.title_is_fallback and not title_is_fallback:
                existing.title = title
                existing.title_is_fallback = False
            elif not existing.title_is_fallback and not title_is_fallback and len(title) > len(existing.title):
                existing.title = title
            if not existing.size_hint and size_hint:
                existing.size_hint = size_hint
            if len(description) > len(existing.description):
                existing.description = description
            if existing.year is None and year is not None:
                existing.year = year

    return list(items_by_url.values())


def merge_catalog_items(all_lists: list[list[CatalogItem]]) -> list[CatalogItem]:
    """Deduplicate catalog items by URL while preserving categories and richest metadata."""
    merged: dict[str, CatalogItem] = {}
    for item_list in all_lists:
        for item in item_list:
            if item.url not in merged:
                merged[item.url] = item
                continue
            cur = merged[item.url]
            if item.category not in cur.all_categories:
                cur.all_categories.append(item.category)
            if cur.category in ("Hauptseite Statistik", "Archiv / Statistische Mitteilungen") and item.category not in (
                "Hauptseite Statistik",
                "Archiv / Statistische Mitteilungen",
            ):
                cur.category = item.category
                cur.source_page = item.source_page
            if cur.title_is_fallback and not item.title_is_fallback:
                cur.title = item.title
                cur.title_is_fallback = False
            elif not cur.title_is_fallback and not item.title_is_fallback and len(item.title) > len(cur.title):
                cur.title = item.title
            if not cur.size_hint and item.size_hint:
                cur.size_hint = item.size_hint
            if len(item.description) > len(cur.description):
                cur.description = item.description
            if cur.year is None and item.year is not None:
                cur.year = item.year

    items = list(merged.values())
    items.sort(
        key=lambda it: (
            0 if it.file_format != "html" else 1,
            -(it.year or 0),
            it.category,
            it.title.lower(),
        )
    )
    return items


def should_download_pdf(item: CatalogItem, include_all_years: bool = False) -> bool:
    """Select core Darmstadt statistics PDFs (mandatory + current publications)."""
    if item.file_format != "pdf":
        return False

    filename = sanitize_filename(item.url, item.title)
    if filename in MANDATORY_FILENAMES:
        return True

    if include_all_years:
        return True

    if item.category not in CORE_DOWNLOAD_CATEGORIES:
        return False

    if item.year in (date.today().year - 1, date.today().year):
        return True

    if item.category == "Bevölkerungsprognose" and "2035" in item.url:
        return True

    if item.category == "Open Data" and "Open_Data_Strategie" in item.url:
        return True

    return False


def download_pdf(
    session: requests.Session,
    item: CatalogItem,
    pdf_dir: Path,
    timeout: int = 15,
    max_size_mb: float = 8.0,
    retries: int = 2,
) -> tuple[str, str | None]:
    """Download a PDF idempotently if missing or invalid; respect max_size_mb limit."""
    pdf_dir.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(item.url, item.title)
    target = pdf_dir / filename
    rel_path = str(target.relative_to(REPO_ROOT))

    enforce_cap = filename not in MANDATORY_FILENAMES
    max_bytes = int(max_size_mb * 1024 * 1024)

    if target.exists() and target.stat().st_size > 0:
        with target.open("rb") as fh:
            if fh.read(4) == b"%PDF":
                return "skipped_existing", rel_path

    if enforce_cap:
        try:
            head = session.head(item.url, timeout=timeout, allow_redirects=True)
            content_len = int(head.headers.get("Content-Length", "0") or "0")
            if content_len > max_bytes:
                return f"skipped_too_large ({content_len / (1024 * 1024):.1f} MB)", None
        except requests.RequestException:
            pass

    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(item.url, timeout=timeout, stream=True)
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if enforce_cap and total > max_bytes:
                    resp.close()
                    return f"skipped_too_large (>{max_size_mb:.1f} MB)", None
                chunks.append(chunk)
            data = b"".join(chunks)
            if not data.startswith(b"%PDF"):
                raise ValueError(f"Kein PDF-Header ({len(data)} Bytes)")
            tmp = target.with_suffix(".pdf.part")
            tmp.write_bytes(data)
            tmp.replace(target)
            return "downloaded", rel_path
        except (requests.RequestException, ValueError, OSError) as exc:
            last_err = str(exc)
            if attempt < retries:
                time.sleep(0.8 * attempt)

    return f"error: {last_err}", None


def infer_topic_tags(title: str, url: str = "", base_tags: list[str] | None = None) -> str:
    """Derive clean comma-separated tags for FTS5 indexing."""
    tags: list[str] = list(base_tags or [])
    haystack = f"{title} {url}".lower()
    topic_keywords = [
        ("bevölkerung", "Bevölkerung"),
        ("altersstruktur", "Bevölkerung"),
        ("nationalität", "Bevölkerung"),
        ("haushalt", "Bevölkerung"),
        ("einwanderung", "Bevölkerung"),
        ("migrationshintergrund", "Bevölkerung"),
        ("verkehr", "Verkehr"),
        ("mobilität", "Mobilität"),
        ("kreuzung", "Verkehr"),
        ("klima", "Klima"),
        ("temperatur", "Klima"),
        ("niederschlag", "Klima"),
        ("bildung", "Bildung"),
        ("schüler", "Bildung"),
        ("studierende", "Bildung"),
        ("open data", "Open Data"),
        ("open-data", "Open Data"),
        ("open_data", "Open Data"),
        ("datenblatt", "Datenblatt"),
        ("dadabla", "Datenblatt"),
        ("sozial", "Soziales"),
        ("sgb ii", "Soziales"),
        ("wahl", "Wahlen"),
        ("prognose", "Prognose"),
        ("pendler", "Pendler"),
        ("fahrzeug", "Fahrzeugbestand"),
        ("jahrbuch", "Jahrbuch"),
        ("wohn", "Wohnen"),
        ("beschäftigt", "Arbeitsmarkt"),
        ("arbeitslos", "Arbeitsmarkt"),
        ("statistische bezirke", "Geodaten"),
        ("stadtteile", "Geodaten"),
    ]
    for kw, label in topic_keywords:
        if kw in haystack and label not in tags:
            tags.append(label)
    return ", ".join(tags)


def fetch_opendata_dkan_catalog(
    session: requests.Session,
    timeout: int = 8,
) -> tuple[list[dict[str, str]], str]:
    """Scrape live DKAN dataset listing on opendata.darmstadt.de with clean timeout handling."""
    datasets: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    try:
        dl_zero_paths: set[str] = set()
        try:
            r_lic = session.get(
                f"{OPENDATA_BASE_URL}/search/type/dataset/license/dl-zero-de%252F2%252E0",
                timeout=timeout,
            )
            if r_lic.ok:
                sp_lic = BeautifulSoup(r_lic.text, "lxml")
                for a in sp_lic.select(".views-row h2.node-title a"):
                    dl_zero_paths.add(a.get("href", "").strip())
        except requests.RequestException:
            pass

        for page in range(12):
            page_url = f"{OPENDATA_BASE_URL}/search/type/dataset?sort_by=changed&page=0%2C{page}"
            resp = session.get(page_url, timeout=timeout)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            rows = soup.select(".views-row")
            if not rows:
                break

            for row in rows:
                title_a = row.select_one("h2.node-title a")
                if not title_a:
                    continue
                rel_href = title_a.get("href", "").strip()
                abs_url = urllib.parse.urljoin(OPENDATA_BASE_URL, rel_href)
                if abs_url in seen_urls:
                    continue
                seen_urls.add(abs_url)

                title = clean_ws(title_a.get_text(" ", strip=True))
                desc_el = row.select_one(".node-description")
                desc = clean_ws(desc_el.get_text(" ", strip=True)) if desc_el else title
                formats = []
                for fmt_a in row.select(".resource-list a"):
                    fmt_txt = clean_ws(fmt_a.get_text()).upper()
                    if fmt_txt and fmt_txt not in formats:
                        formats.append(fmt_txt)

                lic = (
                    "Datenlizenz Deutschland – Zero – Version 2.0 (dl-zero-de/2.0)"
                    if rel_href in dl_zero_paths
                    else "Datenlizenz Deutschland – Namensnennung – Version 2.0 (dl-by-de/2.0)"
                )
                tags = infer_topic_tags(
                    title,
                    abs_url,
                    base_tags=["Open Data", "Darmstadt"] + formats,
                )
                slug = urllib.parse.unquote(Path(urllib.parse.urlparse(abs_url).path).name)
                datasets.append(
                    {
                        "portal": "opendata_darmstadt",
                        "dataset_id": slug or make_slug_id(abs_url, title),
                        "title": title,
                        "description": desc or title,
                        "tags": tags,
                        "license": lic,
                        "url": abs_url,
                    }
                )

            if not soup.select_one("li.pager-next a"):
                break

        return datasets, "ok"
    except (requests.RequestException, ValueError) as exc:
        return [], str(exc)


def build_datasets_catalog(
    items: list[CatalogItem],
    live_opendata: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Build unified `datasets_catalog.json` entries for SQLite `datasets_fts`."""
    entries: list[dict[str, str]] = []
    seen_ids: set[tuple[str, str]] = set()

    def add_entry(row: dict[str, str]) -> None:
        key = (row["portal"], row["dataset_id"])
        if key in seen_ids:
            return
        seen_ids.add(key)
        entries.append(
            {
                "portal": str(row["portal"]),
                "dataset_id": str(row["dataset_id"]),
                "title": str(row["title"]),
                "description": str(row["description"]),
                "tags": str(row["tags"]),
                "license": str(row["license"]),
                "url": str(row["url"]),
            }
        )

    # 1. Open-Data-Portal sources from darmstadt.de/standort/statistik/open-data + live or fallback datasets
    for row in OPEN_DATA_PORTAL_BASE:
        add_entry(row)

    if live_opendata:
        for row in live_opendata:
            add_entry(row)
    else:
        for ds_title, ds_topic, ds_desc in OPEN_DATA_FALLBACK_DATASETS:
            slug = re.sub(r"[^a-z0-9]+", "-", ds_title.lower()).strip("-")
            add_entry(
                {
                    "portal": "opendata_darmstadt",
                    "dataset_id": f"opendata-{slug}",
                    "title": ds_title,
                    "description": f"{ds_desc} (Open-Data-Portal Darmstadt, Rubrik: {ds_topic})",
                    "tags": f"Open Data, Darmstadt, {ds_topic}",
                    "license": "Datenlizenz Deutschland (siehe opendata.darmstadt.de)",
                    "url": OPENDATA_BASE_URL,
                }
            )

    # 2. All statistical publications & thematic portal subpages from darmstadt.de
    for item in items:
        portal = "opendata_darmstadt" if "opendata.darmstadt.de" in item.url else "statistik_darmstadt"
        desc_parts = [item.description or item.title]
        if item.category and item.category not in desc_parts[0]:
            desc_parts.append(f"Rubrik: {item.category}")
        if item.year:
            desc_parts.append(f"Jahr: {item.year}")
        if item.local_path:
            desc_parts.append(f"Lokal: {item.local_path}")

        base_tags = [item.category, item.file_format.upper()]
        if item.year:
            base_tags.append(str(item.year))

        add_entry(
            {
                "portal": portal,
                "dataset_id": make_slug_id(item.url, item.title),
                "title": item.title,
                "description": " | ".join(desc_parts),
                "tags": infer_topic_tags(item.title, item.url, base_tags=base_tags),
                "license": (
                    "Amtliche Statistik / Wissenschaftsstadt Darmstadt"
                    if portal == "statistik_darmstadt"
                    else "Datenlizenz Deutschland (siehe opendata.darmstadt.de)"
                ),
                "url": item.url,
            }
        )

    return entries


def run_sync(
    html_path: Path,
    out_dir: Path,
    timeout: int = 8,
    max_pdf_mb: float = 8.0,
    include_all_years: bool = False,
    skip_download: bool = False,
    strict: bool = False,
) -> int:
    """Execute full catalog scraping, PDF downloads, and JSON exports."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir = out_dir / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)

    collected_lists: list[list[CatalogItem]] = []
    subpage_statuses: list[dict[str, Any]] = []

    if html_path.exists():
        local_html = html_path.read_text(encoding="utf-8", errors="replace")
        local_items = parse_links_from_html(
            local_html,
            "https://www.darmstadt.de/standort/statistik",
            "Hauptseite Statistik",
            include_thematic_links=True,
        )
        collected_lists.append(local_items)
        print(f"[lokal] {html_path.name}: {len(local_items)} Links gefunden")
    else:
        print(f"[warnung] Lokale HTML-Datei nicht gefunden: {html_path}")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    for category, subpage_url in STATISTIK_SUBPAGES:
        try:
            resp = session.get(subpage_url, timeout=timeout)
            resp.raise_for_status()
            items = parse_links_from_html(
                resp.text,
                subpage_url,
                category,
                include_thematic_links=False,
            )
            collected_lists.append(items)
            subpage_statuses.append(
                {
                    "category": category,
                    "url": subpage_url,
                    "status": "ok",
                    "http_status": resp.status_code,
                    "items_found": len(items),
                    "error": None,
                }
            )
            print(f"[ok] {category}: {len(items)} Links ({subpage_url})")
        except requests.RequestException as exc:
            subpage_statuses.append(
                {
                    "category": category,
                    "url": subpage_url,
                    "status": "error",
                    "http_status": None,
                    "items_found": 0,
                    "error": str(exc),
                }
            )
            print(f"[warnung] Timeout/Fehler bei {subpage_url}: {exc}")

    live_opendata, opendata_status = fetch_opendata_dkan_catalog(session, timeout=timeout)
    if live_opendata:
        print(f"[ok] Open Data Portal: {len(live_opendata)} Datensätze abgerufen")
    else:
        print(f"[hinweis] Open Data Portal nicht erreichbar ({opendata_status}); nutze Fallback-Katalog")

    subpage_statuses.append(
        {
            "category": "Open Data Portal (Datensatzsuche)",
            "url": f"{OPENDATA_BASE_URL}/search/type/dataset",
            "status": "ok" if live_opendata else "unavailable",
            "http_status": 200 if live_opendata else None,
            "items_found": len(live_opendata),
            "error": None if live_opendata else opendata_status,
        }
    )

    merged_items = merge_catalog_items(collected_lists)

    counts = {"downloaded": 0, "skipped_existing": 0, "skipped_other": 0, "error": 0}
    if not skip_download:
        for item in merged_items:
            if not should_download_pdf(item, include_all_years=include_all_years):
                continue
            status, rel_path = download_pdf(
                session,
                item,
                pdf_dir=pdf_dir,
                timeout=max(timeout, 15),
                max_size_mb=max_pdf_mb,
            )
            item.download_status = status
            item.local_path = rel_path
            if status == "downloaded":
                counts["downloaded"] += 1
                print(f"  [download] {rel_path}")
            elif status == "skipped_existing":
                counts["skipped_existing"] += 1
            elif status.startswith("error"):
                counts["error"] += 1
                print(f"  [fehler] {item.url}: {status}")
            else:
                counts["skipped_other"] += 1
                print(f"  [übersprungen] {item.title}: {status}")

    if strict and (not live_opendata or counts["error"] or any(
        page["status"] != "ok" for page in subpage_statuses
    )):
        raise RuntimeError("Quellenabruf unvollständig. Kataloge wurden nicht ersetzt.")

    katalog_payload = {
        "source_html": html_path.name,
        "subpages": subpage_statuses,
        "entries": [item.to_dict() for item in merged_items],
    }
    katalog_path = out_dir / "katalog.json"
    katalog_path.write_text(json.dumps(katalog_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    datasets_payload = build_datasets_catalog(merged_items, live_opendata)
    datasets_path = out_dir / "datasets_catalog.json"
    datasets_path.write_text(json.dumps(datasets_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"\nZusammenfassung:\n"
        f"  Katalog-Einträge: {len(merged_items)} ({katalog_path.relative_to(REPO_ROOT)})\n"
        f"  Datasets-Einträge: {len(datasets_payload)} ({datasets_path.relative_to(REPO_ROOT)})\n"
        f"  PDFs heruntergeladen: {counts['downloaded']}, vorhanden: {counts['skipped_existing']}, "
        f"übersprungen: {counts['skipped_other']}, Fehler: {counts['error']}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronisiert Statistik-Katalog und Kern-PDFs der Stadt Darmstadt.")
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML, help="Pfad zur lokalen Statistik-HTML-Datei")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="Zielverzeichnis (Standard: data/statistik)")
    parser.add_argument("--timeout", type=int, default=8, help="HTTP-Timeout je Unterseite in Sekunden (Standard: 8)")
    parser.add_argument("--max-pdf-mb", type=float, default=8.0, help="Maximale PDF-Größe für automatischen Download in MB")
    parser.add_argument("--all-years", action="store_true", help="Auch PDFs früherer Jahre herunterladen")
    parser.add_argument("--skip-download", action="store_true", help="Nur Kataloge erzeugen, keine PDFs laden")
    parser.add_argument("--strict", action="store_true", help="Bei Abruffehlern mit Fehlerstatus abbrechen")
    args = parser.parse_args()

    return run_sync(
        html_path=args.html,
        out_dir=args.out,
        timeout=args.timeout,
        max_pdf_mb=args.max_pdf_mb,
        include_all_years=args.all_years,
        skip_download=args.skip_download,
        strict=args.strict,
    )


if __name__ == "__main__":
    raise SystemExit(main())
