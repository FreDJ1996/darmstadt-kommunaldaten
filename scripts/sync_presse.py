#!/usr/bin/env python3
"""Synchronisiert Pressemitteilungen der Wissenschaftsstadt Darmstadt lokal nach data/presse/.

Standardmäßig werden die neuesten 20 Übersichtsseiten (~100 Meldungen) geladen.
Mit ``--all`` kann bei Bedarf das gesamte Archiv (800+ Seiten) heruntergeladen werden.
Bereits vorhandene Dateien werden inkrementell übersprungen (sofern nicht ``--force``).
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.darmstadt.de"
LIST_URL = f"{BASE_URL}/presseportal/pressemitteilungen"
REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "data" / "presse"

HEADERS = {
    "User-Agent": "darmstadt-kommunaldaten/1.0 (+https://github.com/FreDJ1996/darmstadt-kommunaldaten)"
}


def parse_german_date(text: str) -> str:
    """Extrahiert TT.MM.JJJJ aus einem Datumstext und gibt YYYY-MM-DD zurück."""
    match = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", text or "")
    if not match:
        return "unbekannt"
    day, month, year = match.groups()
    try:
        return datetime(int(year), int(month), int(day)).strftime("%Y-%m-%d")
    except ValueError:
        return "unbekannt"


def extract_links_from_list(html: str) -> tuple[list[str], int]:
    """Extrahiert Einzelansicht-URLs und die maximale Seitenzahl aus einer Übersichtsseite."""
    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].split("#")[0].split("?")[0]
        if "/presseportal/pressemitteilungen/einzelansicht/" in href:
            full = urljoin(BASE_URL, href)
            if full not in seen:
                seen.add(full)
                links.append(full)

    max_page = 1
    for m in re.findall(r"/presseportal/pressemitteilungen/seite-(\d+)", html):
        max_page = max(max_page, int(m))
    return links, max_page


def parse_article(url: str, html: str) -> tuple[str, str, str, str]:
    """Parst Titel, Datum (YYYY-MM-DD), Teaser und Volltext aus einer Einzelansicht."""
    soup = BeautifulSoup(html, "lxml")
    container = soup.find("div", class_="news-single") or soup.find("main") or soup

    h1 = container.find("h1") or soup.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else url.rsplit("/", 1)[-1]

    time_el = container.find("time") or soup.find("time")
    date_str = parse_german_date(time_el.get_text(" ", strip=True) if time_el else "")

    teaser_el = container.find(class_="teaser-text")
    teaser = teaser_el.get_text(" ", strip=True) if teaser_el else ""

    body_el = container.find(class_="news-text-wrap") or container
    paragraphs: list[str] = []
    for p in body_el.find_all(["p", "li", "h2", "h3"]):
        txt = p.get_text(" ", strip=True)
        if not txt or txt in {"Als PDF speichern", title}:
            continue
        if txt not in paragraphs:
            paragraphs.append(txt)

    body = "\n\n".join(paragraphs) if paragraphs else body_el.get_text("\n", strip=True)
    return title, date_str, teaser, body


def find_existing_slugs(out_dir: Path) -> set[str]:
    """Sammelt bereits gespeicherte Slugs aus den Dateinamen."""
    slugs: set[str] = set()
    if not out_dir.exists():
        return slugs
    for md in out_dir.rglob("*.md"):
        stem = md.stem
        if re.match(r"^\d{4}-\d{2}-\d{2}_", stem):
            slugs.add(stem[11:])
        elif stem.startswith("unbekannt_"):
            slugs.add(stem[10:])
    return slugs


def main() -> int:
    parser = argparse.ArgumentParser(description="Pressemitteilungen der Stadt Darmstadt synchronisieren.")
    parser.add_argument("--pages", type=int, default=20, help="Anzahl Übersichtsseiten ab Seite 1 (Standard: 20).")
    parser.add_argument("--all", action="store_true", help="Alle verfügbaren Seiten im Archiv herunterladen.")
    parser.add_argument("--force", action="store_true", help="Bereits vorhandene Meldungen überschreiben.")
    parser.add_argument("--delay", type=float, default=0.15, help="Pause zwischen Requests in Sekunden.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing_slugs = set() if args.force else find_existing_slugs(OUT_DIR)

    session = requests.Session()
    session.headers.update(HEADERS)

    resp = session.get(LIST_URL, timeout=20)
    resp.raise_for_status()
    page1_links, max_page = extract_links_from_list(resp.text)
    target_pages = max_page if args.all else min(args.pages, max_page)

    all_urls: list[str] = list(page1_links)
    seen_urls = set(all_urls)

    for page in range(2, target_pages + 1):
        page_url = f"{LIST_URL}/seite-{page}"
        r = session.get(page_url, timeout=20)
        r.raise_for_status()
        links, _ = extract_links_from_list(r.text)
        for u in links:
            if u not in seen_urls:
                seen_urls.add(u)
                all_urls.append(u)
        if args.delay > 0:
            time.sleep(args.delay)

    downloaded = 0
    skipped = 0
    errors = 0

    for url in all_urls:
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        if slug in existing_slugs:
            skipped += 1
            continue
        try:
            r = session.get(url, timeout=20)
            r.raise_for_status()
            title, date_str, teaser, body = parse_article(url, r.text)
            year = date_str[:4] if re.match(r"^\d{4}-", date_str) else "unbekannt"
            target_dir = OUT_DIR / year
            target_dir.mkdir(parents=True, exist_ok=True)
            out_path = target_dir / f"{date_str}_{slug}.md"

            lines = [
                f"# {title}",
                "",
                f"- **Datum:** {date_str}",
                f"- **Quelle:** {url}",
                "",
            ]
            if teaser:
                lines.extend([f"*{teaser}*", ""])
            lines.append(body)
            out_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            downloaded += 1
        except Exception as exc:
            errors += 1
            print(f"Fehler bei {url}: {exc}", file=sys.stderr)
        if args.delay > 0:
            time.sleep(args.delay)

    print(
        f"Presse-Sync fertig: {downloaded} neu, {skipped} übersprungen, "
        f"{errors} Fehler (Seiten: {target_pages}/{max_page}, Ziel: {OUT_DIR})."
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
