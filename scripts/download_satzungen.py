#!/usr/bin/env python3
"""Download all Darmstadt municipal statutes (Satzungen) structured by topic."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "https://www.darmstadt.de"
DEFAULT_HTML = REPO_ROOT / "data" / "snapshots" / "darmstadt_stadtrecht.html"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "Satzungen_Darmstadt"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) SatzungenDownloader/1.1"


@dataclass(frozen=True)
class StatuteEntry:
    section: str
    section_dir: str
    number: str
    title: str
    url: str
    filename: str
    target_path: Path


def sanitize_filename(name: str, max_len: int = 180) -> str:
    """Convert arbitrary text into a safe, readable filename/directory component."""
    cleaned = name.strip()
    # Remove quotation marks cleanly
    cleaned = re.sub(r'["„“”\'`]+', "", cleaned)
    # Replace slashes and path-unsafe chars with hyphen
    cleaned = re.sub(r"[\\/:*?<>|]+", "-", cleaned)
    # Collapse whitespace to underscores
    cleaned = re.sub(r"\s+", "_", cleaned)
    # Collapse multiple hyphens/underscores
    cleaned = re.sub(r"_+", "_", cleaned)
    cleaned = cleaned.strip("._-")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("._-")
    return cleaned or "unbenannt"


def sanitize_section_dir(section_title: str) -> str:
    """Normalize section heading like 'III. Öffentliche Sicherheit' -> 'III_Öffentliche_Sicherheit'."""
    normalized = re.sub(r"^([IVXLCDM]+)\.\s*", r"\1 ", section_title.strip())
    return sanitize_filename(normalized, max_len=80)


def extract_link_title(link) -> str:
    """Extract the descriptive title text following a statute number link up to the next <br> or <a>."""
    title_parts: list[str] = []
    cur = link.next_sibling
    while cur is not None:
        if getattr(cur, "name", None) in ("br", "a", "p", "div"):
            break
        txt = cur.get_text(" ", strip=True) if hasattr(cur, "get_text") else str(cur)
        if txt.strip():
            title_parts.append(txt.strip())
        cur = cur.next_sibling
    return " ".join(title_parts).strip()


def fetch_subpage_pdfs(subpage_url: str, timeout: int = 20) -> list[tuple[str, str, str]]:
    """Fetch a thematic subpage (e.g. 240 Beihilfemaßnahmen) and return (number, title, pdf_url) tuples."""
    req = urllib.request.Request(subpage_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    results: list[tuple[str, str, str]] = []
    for link in soup.find_all("a", href=lambda h: h and ".pdf" in h.lower()):
        num = link.get_text(" ", strip=True)
        title = extract_link_title(link)
        full_url = urllib.parse.urljoin(BASE_URL, link["href"].strip())
        if not title:
            # Fallback to PDF filename stem if no sibling text is present
            stem = Path(urllib.parse.unquote(urllib.parse.urlparse(full_url).path)).stem
            title = stem
        results.append((num, title, full_url))
    return results


def parse_statutes(html_path: Path, output_dir: Path, follow_subpages: bool = True) -> list[StatuteEntry]:
    """Extract all PDF statute entries grouped by their accordion section."""
    html_text = html_path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html_text, "html.parser")

    entries: list[StatuteEntry] = []
    used_paths: set[Path] = set()

    def add_entry(
        section_title: str,
        section_dir_name: str,
        number: str,
        title: str,
        url: str,
        subdir: str | None = None,
    ) -> None:
        base_name = sanitize_filename(f"{number}_{title}" if title else number)
        rel_dir = Path(section_dir_name) / subdir if subdir else Path(section_dir_name)
        target_path = output_dir / rel_dir / f"{base_name}.pdf"

        counter = 2
        while target_path in used_paths:
            target_path = output_dir / rel_dir / f"{base_name}_{counter}.pdf"
            counter += 1
        used_paths.add(target_path)

        entries.append(
            StatuteEntry(
                section=section_title,
                section_dir=str(rel_dir),
                number=number,
                title=title,
                url=url,
                filename=target_path.name,
                target_path=target_path,
            )
        )

    for acc in soup.find_all(attrs={"aria-labelledby": True}):
        heading = soup.find(id=acc["aria-labelledby"])
        section_title = heading.get_text(" ", strip=True) if heading else "Sonstiges"
        all_links = acc.find_all("a", href=True)
        if not any(".pdf" in a["href"].lower() for a in all_links):
            continue

        section_dir_name = sanitize_section_dir(section_title)
        for link in all_links:
            href = urllib.parse.urljoin(BASE_URL, link["href"].strip())
            number = link.get_text(" ", strip=True)
            title = extract_link_title(link)

            if ".pdf" in href.lower():
                add_entry(section_title, section_dir_name, number, title, href)
            elif follow_subpages and "/stadtrecht/" in href.lower():
                subdir_name = sanitize_filename(f"{number}_{title}" if title else number)
                try:
                    sub_pdfs = fetch_subpage_pdfs(href)
                    for sub_num, sub_title, sub_url in sub_pdfs:
                        combined_num = f"{number}_{sub_num}" if sub_num else number
                        add_entry(
                            section_title,
                            section_dir_name,
                            combined_num,
                            sub_title,
                            sub_url,
                            subdir=subdir_name,
                        )
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    print(f"Warnung: Unterseite {href} konnte nicht geladen werden: {exc}")

    return entries


def download_one(entry: StatuteEntry, retries: int = 3, timeout: int = 30) -> tuple[StatuteEntry, str, str]:
    """Download a single PDF if not already present. Returns (entry, status, message)."""
    if entry.target_path.exists() and entry.target_path.stat().st_size > 0:
        with entry.target_path.open("rb") as f:
            if f.read(4) == b"%PDF":
                return entry, "skipped", "bereits vorhanden"

    entry.target_path.parent.mkdir(parents=True, exist_ok=True)
    last_error = ""

    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(entry.url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not data.startswith(b"%PDF"):
                raise ValueError(f"Unerwarteter Inhalt (kein PDF-Header, {len(data)} Bytes)")
            tmp_path = entry.target_path.with_suffix(".pdf.part")
            tmp_path.write_bytes(data)
            tmp_path.replace(entry.target_path)
            return entry, "downloaded", f"{len(data)} Bytes"
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last_error = str(exc)
            if attempt < retries:
                time.sleep(1.0 * attempt)

    return entry, "failed", last_error


def write_index_files(entries: list[StatuteEntry], output_dir: Path, results: dict[Path, tuple[str, str]]) -> None:
    """Write CSV and JSON overview files into the output directory."""
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "uebersicht.csv"
    json_path = output_dir / "uebersicht.json"

    rows = []
    for e in entries:
        status, detail = results.get(e.target_path, ("unknown", ""))
        rel_path = str(e.target_path.relative_to(output_dir))
        rows.append(
            {
                "nummer": e.number,
                "kategorie": e.section,
                "titel": e.title,
                "datei": rel_path,
                "url": e.url,
                "status": status,
                "info": detail,
            }
        )

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["nummer", "kategorie", "titel", "datei", "url", "status", "info"],
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(rows)

    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Lädt alle Darmstädter Satzungen strukturiert herunter.")
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML, help="Pfad zur gespeicherten HTML-Datei")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR, help="Zielordner für die PDFs")
    parser.add_argument("--workers", type=int, default=6, help="Anzahl paralleler Downloads")
    parser.add_argument(
        "--no-subpages",
        action="store_true",
        help="Thematische Unterseiten (z. B. 240 Beihilfemaßnahmen) nicht abrufen",
    )
    args = parser.parse_args()

    if not args.html.exists():
        print(f"Fehler: HTML-Datei nicht gefunden: {args.html}")
        return 1

    entries = parse_statutes(args.html, args.out, follow_subpages=not args.no_subpages)
    print(f"Gefundene Satzungen/Dokumente: {len(entries)}")

    results: dict[Path, tuple[str, str]] = {}
    counts = {"downloaded": 0, "skipped": 0, "failed": 0}

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(download_one, entry) for entry in entries]
        for idx, fut in enumerate(as_completed(futures), start=1):
            entry, status, msg = fut.result()
            results[entry.target_path] = (status, msg)
            counts[status] += 1
            if status == "failed":
                print(f"[{idx}/{len(entries)}] FEHLER {entry.number} ({entry.url}): {msg}")
            elif idx % 20 == 0 or idx == len(entries):
                print(
                    f"Fortschritt: {idx}/{len(entries)} "
                    f"(neu: {counts['downloaded']}, übersprungen: {counts['skipped']}, Fehler: {counts['failed']})"
                )

    write_index_files(entries, args.out, results)
    print(
        f"\nFertig! Zielordner: {args.out}\n"
        f"  Heruntergeladen: {counts['downloaded']}\n"
        f"  Übersprungen:    {counts['skipped']}\n"
        f"  Fehler:          {counts['failed']}"
    )
    return 0 if counts["failed"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
