#!/usr/bin/env python3
"""CLI-Suchwerkzeug für die lokale darmstadt-kommunaldaten-Wissensbasis (data/darmstadt.db).

Nutzt dieselben Suchfunktionen wie der MCP-Server 'darmstadt-data' (mcp_server/server.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mcp_server.server import (  # noqa: E402
    BETEILIGUNG_ARTEN,
    get_beteiligung_data,
    get_document_section,
    get_stat_summary,
    list_sources,
    resolve_db_path,
    search_datasets,
    search_knowledge,
    search_program,
)


def _format_knowledge(data: dict[str, Any]) -> str:
    lines = [
        f"Suche: {data['query']!r}"
        + (f" | Kategorie: {data['category']}" if data.get("category") else "")
        + f" | Treffer: {data['count']} ({data.get('match_mode', '')})"
    ]
    if not data["results"]:
        lines.append("Keine Treffer gefunden.")
        return "\n".join(lines)

    for i, item in enumerate(data["results"], start=1):
        lines.append("")
        lines.append(
            f"[{i}] {item['title']} ({item['category']}) | {item['section_or_page']} "
            f"[doc_id={item['doc_id']}, chunk={item['chunk_index']}, score={item['score']}]"
        )
        if item.get("source_path"):
            lines.append(f"    Quelle: {item['source_path']}")
        lines.append(f"    {item['snippet']}")
    return "\n".join(lines)


def _format_program(data: dict[str, Any]) -> str:
    filters = []
    if data.get("chapter"):
        filters.append(f"Kapitel={data['chapter']}")
    if data.get("section_type"):
        filters.append(f"Typ={data['section_type']}")
    filter_str = (" | " + ", ".join(filters)) if filters else ""
    lines = [
        f"Wahlprogramm 2026: {data['query']!r}{filter_str} "
        f"| Treffer: {data['count']} ({data.get('match_mode', '')})"
    ]
    if not data["results"]:
        lines.append("Keine Treffer im Kommunalwahlprogramm gefunden.")
        return "\n".join(lines)

    for i, item in enumerate(data["results"], start=1):
        lines.append("")
        lines.append(
            f"[{i}] {item['subchapter'] or item['chapter']} | {item['section_type']} | "
            f"{item['title']} ({item['line_range']}, score={item['score']})"
        )
        lines.append(f"    {item['content']}")
    return "\n".join(lines)


def _format_section(data: dict[str, Any]) -> str:
    lines = [
        f"Dokument: {data.get('title') or data['doc_id']} (doc_id={data['doc_id']})",
        f"Kategorie: {data.get('category') or '-'} | Quelle: {data.get('source_path') or '-'}",
        f"Ziel-Chunk: {data['target_chunk_index']} ({data['target_section_or_page']}) | Fenster: ±{data['window']}",
    ]
    for ch in data["chunks"]:
        marker = " <<< ZIEL" if ch["is_target"] else ""
        lines.append("")
        lines.append(f"--- Chunk {ch['chunk_index']} | {ch['section_or_page']}{marker} ---")
        lines.append(ch["content"])
    return "\n".join(lines)


def _format_stats(data: dict[str, Any]) -> str:
    lines = [
        "Statistik-Übersicht"
        + (f" | Suche: {data['query']!r}" if data.get("query") else "")
        + (f" | Thema: {data['topic']!r}" if data.get("topic") else "")
    ]
    if data.get("available_topics"):
        topic_list = ", ".join(f"{t['topic']} ({t['count']})" for t in data["available_topics"])
        lines.append(f"Themen in stat_metrics: {topic_list}")

    lines.append(f"\nStrukturierte Kennzahlen ({data['metrics_count']}):")
    if not data["metrics"]:
        lines.append("  (Keine strukturierten Kennzahlen gefunden.)")
    else:
        for m in data["metrics"]:
            unit = f" {m['unit']}" if m.get("unit") else ""
            area = f" [{m['area']}]" if m.get("area") else ""
            src = f" (Quelle: {m['source_doc']})" if m.get("source_doc") else ""
            lines.append(
                f"  - [{m['topic']}] {m['label']}{area} ({m['period']}): {m['value']}{unit}{src}"
            )
            if m.get("notes"):
                lines.append(f"      Hinweis: {m['notes']}")

    if data.get("document_hits"):
        lines.append(f"\nErgänzende Statistik-Dokumenttreffer ({data['document_hits_count']}):")
        for i, item in enumerate(data["document_hits"], start=1):
            lines.append(
                f"  [{i}] {item['title']} | {item['section_or_page']} "
                f"[doc_id={item['doc_id']}, chunk={item['chunk_index']}]"
            )
            lines.append(f"      {item['snippet']}")
    return "\n".join(lines)


def _format_beteiligung(data: dict[str, Any]) -> str:
    lines = [f"Beteiligungsberichte: {data['company'] or 'alle'} | {data['art']} | Zeilen: {data['count']}",
             f"Hinweis: {data['hinweis']}"]
    for e in data["gesellschaften"]:
        former = f" | früher: {'; '.join(e['fruehere_namen'])}" if e["fruehere_namen"] else ""
        lines.append(f"  * {e['name']} [{e['einheit_id']}] Berichte {e['berichte']}{former}")
    heading = None
    for r in data["results"]:
        if data["art"] != "finanzen":
            lines.append("  - " + " | ".join(f"{k}={v}" for k, v in r.items() if v not in ("", None) and k != "einheit_id"))
            continue
        current = f"{r['name']}: {r['bezeichnung']} [{r['bereich']}, {r['einheit']}]"
        if (r["einheit_id"], r["bereich"], r["kennzahl"]) != heading:
            heading = (r["einheit_id"], r["bereich"], r["kennzahl"])
            lines += ["", current]
        status = f" ({r['status']})" if r.get("status") else ""
        older = "; ".join(f"{o['wert']} im Bericht {o['bericht']}, S. {o['seite_pdf']}"
                          for o in r.get("frueher_berichtet", []))
        lines.append(f"  {r['geschaeftsjahr']}: {r['wert']}{status}  <- Bericht {r['bericht']}, PDF-S. {r['seite_pdf']}"
                     + (f" | früher: {older}" if older else ""))
    if data.get("gekuerzt"):
        lines.append("\n(gekürzt, --limit erhöhen)")
    if data.get("verfuegbare_kennzahlen"):
        lines.append("Verfügbare Kennzahlen: " + ", ".join(data["verfuegbare_kennzahlen"]))
    return "\n".join(lines)


def _format_datasets(data: dict[str, Any]) -> str:
    lines = [
        f"Datensätze: {data['query']!r}"
        + (f" | Portal: {data['portal']}" if data.get("portal") else "")
        + f" | Treffer: {data['count']} ({data.get('match_mode', '')})"
    ]
    if not data["results"]:
        lines.append("Keine passenden Datensätze gefunden.")
        return "\n".join(lines)

    for i, item in enumerate(data["results"], start=1):
        lines.append("")
        lines.append(f"[{i}] {item['title']} [{item['portal']}] (id={item['dataset_id']})")
        if item.get("description"):
            lines.append(f"    Beschreibung: {item['description']}")
        if item.get("tags"):
            lines.append(f"    Tags: {item['tags']}")
        lines.append(f"    Lizenz: {item.get('license') or '-'} | URL: {item.get('url') or '-'}")
    return "\n".join(lines)


def _format_sources(data: dict[str, Any]) -> str:
    t = data["totals"]
    lines = [
        f"Datenbank: {data['db_path']}",
        f"Gesamt: {t['documents']} Dokumente, {t['chunks']} Chunks, "
        f"{t['program_items']} Programm-Abschnitte, {t['stat_metrics']} Statistik-Kennzahlen, "
        f"{t['datasets']} Datensätze",
        "\nKategorien:",
    ]
    for cat in data["categories"]:
        lines.append(
            f"  - {cat['category']}: {cat['document_count']} Dokumente, {cat['chunk_count']} Chunks"
        )

    if data["sync_state"]:
        lines.append("\nSync-Status:")
        for s in data["sync_state"]:
            notes = f" ({s['notes']})" if s.get("notes") else ""
            lines.append(
                f"  - {s['source']}: {s['last_sync_iso']} | items={s['item_count']}{notes}"
            )

    lines.append(
        f"\nDokumente ({data['documents_count']}"
        + (f", Filter: {data['category_filter']}" if data.get("category_filter") else "")
        + "):"
    )
    for doc in data["documents"]:
        pub = f" | Stand: {doc['published_date']}" if doc.get("published_date") else ""
        lines.append(
            f"  - [{doc['category']}] {doc['doc_id']}: {doc['title']} "
            f"({doc['chunk_count']} Chunks{pub}) -> {doc['source_path']}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="CLI-Suche auf der lokalen darmstadt-kommunaldaten-Wissensbasis (data/darmstadt.db)"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--program",
        action="store_true",
        help="Durchsucht das Kommunalwahlprogramm 2026 (program_items)",
    )
    mode.add_argument(
        "--stats",
        action="store_true",
        help="Zeigt strukturierte Kennzahlen (stat_metrics) und Statistik-Dokumente",
    )
    mode.add_argument(
        "--beteiligung",
        action="store_true",
        help="Zeitreihen aus den Beteiligungsberichten ab 2008; QUERY = Gesellschaft (leer: Liste)",
    )
    mode.add_argument(
        "--datasets",
        action="store_true",
        help="Durchsucht Open-Data- und Geodatenkatalog-Metadaten (datasets_fts)",
    )
    mode.add_argument(
        "--sources",
        action="store_true",
        help="Listet Kategorien, Sync-Status und indexierte Dokumente auf",
    )
    mode.add_argument(
        "--section",
        nargs="+",
        metavar="ARG",
        help="Lädt einen Dokumentabschnitt: --section <doc_id> [section_or_page]",
    )

    parser.add_argument(
        "query_parts",
        nargs="*",
        metavar="QUERY",
        help="Suchbegriff(e)",
    )
    parser.add_argument("--category", default=None, help="Kategorie-Filter (Suche / --sources)")
    parser.add_argument("--chapter", default=None, help="Kapitel-Filter für --program")
    parser.add_argument("--section-type", default=None, help="Abschnittstyp-Filter für --program")
    parser.add_argument("--topic", default=None, help="Themen-Filter für --stats")
    parser.add_argument("--kennzahl", default=None, help="Kennzahl für --beteiligung (z. B. Jahresergebnis)")
    parser.add_argument("--art", default="finanzen", choices=BETEILIGUNG_ARTEN, help="Tabelle für --beteiligung")
    parser.add_argument("--von", type=int, default=None, help="Erstes Jahr für --beteiligung")
    parser.add_argument("--bis", type=int, default=None, help="Letztes Jahr für --beteiligung")
    parser.add_argument("--portal", default=None, help="Portal-Filter für --datasets")
    parser.add_argument("--chunk-index", type=int, default=None, help="Direkter Chunk-Index für --section")
    parser.add_argument("--window", type=int, default=1, help="Nachbar-Chunks für --section (Standard: 1)")
    parser.add_argument("--limit", type=int, default=None, help="Maximale Trefferanzahl")
    parser.add_argument("--db", default=None, help="Pfad zur SQLite-Datenbank")
    parser.add_argument("--json", action="store_true", help="Ausgabe als JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = resolve_db_path(args.db)
    query = " ".join(args.query_parts).strip()

    try:
        use_program = args.program or (
            not (args.stats or args.datasets or args.sources or args.section)
            and bool(args.chapter or args.section_type)
        )
        use_stats = args.stats or (
            not (use_program or args.datasets or args.sources or args.section)
            and bool(args.topic)
        )
        use_datasets = args.datasets or (
            not (use_program or use_stats or args.sources or args.section)
            and bool(args.portal)
        )

        if args.beteiligung:
            data = get_beteiligung_data(
                db_path,
                company=query or None,
                metric=args.kennzahl,
                art=args.art,
                year_from=args.von,
                year_to=args.bis,
                limit=args.limit if args.limit is not None else 100,
            )
            text = _format_beteiligung(data)
        elif args.sources:
            data = list_sources(db_path, category=args.category)
            text = _format_sources(data)
        elif args.section:
            doc_id = args.section[0]
            sop = " ".join(args.section[1:]).strip() if len(args.section) > 1 else None
            if not sop and query:
                sop = query
            data = get_document_section(
                db_path,
                doc_id=doc_id,
                section_or_page=sop,
                chunk_index=args.chunk_index,
                window=args.window,
            )
            text = _format_section(data)
        elif use_program:
            effective_q = query if query else ("*" if (args.chapter or args.section_type) else "")
            if not effective_q:
                parser.error("Bitte Suchbegriff oder --chapter/--section-type für --program angeben.")
            data = search_program(
                db_path,
                query=effective_q,
                chapter=args.chapter,
                section_type=args.section_type,
                limit=args.limit if args.limit is not None else 10,
            )
            text = _format_program(data)
        elif use_stats:
            data = get_stat_summary(
                db_path,
                query=query or None,
                topic=args.topic,
                limit=args.limit if args.limit is not None else 25,
            )
            text = _format_stats(data)
        elif use_datasets:
            effective_q = query if query else ("*" if args.portal else "")
            if not effective_q:
                parser.error("Bitte Suchbegriff oder --portal für --datasets angeben.")
            data = search_datasets(
                db_path,
                query=effective_q,
                portal=args.portal,
                limit=args.limit if args.limit is not None else 15,
            )
            text = _format_datasets(data)
        else:
            if not query:
                parser.print_help(sys.stderr)
                return 2
            data = search_knowledge(
                db_path,
                query=query,
                category=args.category,
                limit=args.limit if args.limit is not None else 10,
            )
            text = _format_knowledge(data)
    except Exception as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
