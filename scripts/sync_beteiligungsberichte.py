#!/usr/bin/env python3
"""Lädt alle Beteiligungsberichte der HEAG samt Beilagen (Zahlenspiegel, Poster, Geschäftsfelder).

Quelle: https://www.heag.de/mediathek/beteiligungsberichte/
Ziel:   data/beteiligungsberichte/pdf/<Jahr>_<art>.pdf   (nicht in Git, siehe .gitignore)
        data/beteiligungsberichte/manifest.json          (URL, SHA-256, Größe, Seitenzahl)

Aufruf:  python3 scripts/sync_beteiligungsberichte.py [--force] [--dry-run]
Vorhandene Dateien werden nur neu geladen, wenn sie fehlen, von der Prüfsumme im Manifest abweichen,
die HEAG eine andere Dateigröße anzeigt oder --force gesetzt ist.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
PAGE_URL = "https://www.heag.de/mediathek/beteiligungsberichte/"
HOST = "www.heag.de"
BASE = ROOT / "data/beteiligungsberichte"
PDF_DIR = BASE / "pdf"
MANIFEST = BASE / "manifest.json"
USER_AGENT = "Mozilla/5.0 (compatible; kommunaldaten-sync/1.0)"
KINDS = (  # Reihenfolge zählt: Beilagen tragen ebenfalls „Beteiligungsbericht" im Namen
    ("zahlenspiegel", r"zahlenspiegel"),
    ("geschaeftsfelder", r"gesch(?:ä|ae)ftsfeld"),
    ("poster", r"poster|plakat|übersicht beteiligungen"),
    ("bericht", r"beteiligungsbericht"),
)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=180) as response:
        if urllib.parse.urlsplit(response.geturl()).hostname != HOST:
            raise RuntimeError(f"Unerwartete Weiterleitung: {response.geturl()}")
        return response.read()


def parse_page(page: str) -> list[dict]:
    """Alle PDF-Links der Seite mit Jahr und Art. Unklare oder doppelte Einträge sind ein Fehler."""
    found: dict[tuple[int, str], dict] = {}
    for href, body in re.findall(r'<a[^>]*?href="([^"]*/download/[^"]*)"[^>]*>(.*?)</a>', page, re.S):
        parts = urllib.parse.urlsplit(html.unescape(href))
        if parts.hostname != HOST:
            raise RuntimeError(f"Fremder Host im Download-Link: {href}")
        label = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))).strip()
        title, _, size = label.partition(" PDF, ca. ")
        title = title.strip()
        year = re.search(r"20\d\d", parts.path) or re.search(r"20\d\d", title)
        kind = next((k for k, pattern in KINDS if re.search(pattern, title, re.I)), None)
        if not year or not kind:
            raise RuntimeError(f"Link nicht zuzuordnen: {title!r} {href}")
        # tmstv ist nur ein Cache-Brecher und wechselt bei jedem Aufruf.
        query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k != "tmstv"]
        url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
        key = (int(year[0]), kind)
        if key in found:
            raise RuntimeError(f"Doppelter Eintrag {key}: {title!r}")
        found[key] = {"year": key[0], "kind": kind, "title": title, "listed_size": size, "url": url}
    if not found:
        raise RuntimeError("Keine Download-Links gefunden; Seitenaufbau geändert?")
    return [found[k] for k in sorted(found)]


def page_count(path: Path) -> int:
    info = subprocess.run(["pdfinfo", str(path)], check=True, capture_output=True, text=True,
                          errors="replace").stdout
    return int(re.search(r"^Pages:\s+(\d+)", info, re.M)[1])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="alle Dateien neu laden")
    parser.add_argument("--dry-run", action="store_true", help="nur auflisten")
    args = parser.parse_args()

    entries = parse_page(fetch(PAGE_URL).decode("utf-8"))
    if args.dry_run:
        for e in entries:
            print(e["year"], e["kind"], e["listed_size"], e["url"], sep="\t")
        return 0
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    old = {}
    if MANIFEST.exists():
        old = {f["file"]: f for f in json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]}
    loaded = 0
    for entry in entries:
        name = f"{entry['year']}_{entry['kind']}.pdf"
        path, before = PDF_DIR / name, old.get(name)
        keep = (not args.force and before and path.exists() and before["url"] == entry["url"]
                and before["listed_size"] == entry["listed_size"]
                and hashlib.sha256(path.read_bytes()).hexdigest() == before["sha256"])
        if keep:
            entry.update({k: before[k] for k in ("file", "bytes", "sha256", "pages", "retrieved_at")})
            continue
        data = fetch(entry["url"])
        if not data.startswith(b"%PDF-"):
            raise RuntimeError(f"{entry['url']} liefert kein PDF")
        path.write_bytes(data)
        entry.update(file=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                     pages=page_count(path),
                     retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        loaded += 1
        print(f"geladen: {name} ({len(data) / 1e6:.1f} MB, {entry['pages']} S.)", flush=True)
        time.sleep(0.5)
    vanished = sorted(set(old) - {e["file"] for e in entries})
    if vanished:
        print(f"Hinweis: nicht mehr auf der HEAG-Seite, lokal behalten: {vanished}", file=sys.stderr)
        entries += [{**old[name], "vanished": True} for name in vanished]
    MANIFEST.write_text(json.dumps({"source_page": PAGE_URL, "files": entries}, ensure_ascii=False,
                                   indent=2) + "\n", encoding="utf-8")
    print(f"{len(entries)} Dateien im Manifest, {loaded} neu geladen")
    return 0


if __name__ == "__main__":
    sys.exit(main())
