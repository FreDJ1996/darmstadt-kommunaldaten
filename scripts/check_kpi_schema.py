#!/usr/bin/env python3
"""Schema-Check der KPI-Dateien, die das Dashboard (`site/app.js`) liest.

Das Frontend greift fast überall mit `?.` zu: fehlende Felder erscheinen dann
stillschweigend als „–“. Dieser Check macht daraus einen harten Fehler vor dem
Pages-Deploy. Die Pflichtfelder sind die, die `renderExecutiveOverview`
(Ebene 1) und die Kartenköpfe der Ebene 2 tatsächlich lesen.

Pfad-Syntax: `a.b.c`. Ein Suffix steuert die Prüfung:
  `?`  Schlüssel muss existieren, der Wert darf null sein (z. B. Median ohne Daten)
  ``   Schlüssel muss existieren und darf nicht null sein
Typ je Pfad: number | str | dict | list.

Aufruf: python scripts/check_kpi_schema.py [--root <Verzeichnis mit data/>]
Exit-Code 1 bei Verstößen.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

NUM, STR, DICT, LIST = "number", "str", "dict", "list"

# Datei -> [(Pfad, Typ)]; Pfad mit `?` am Ende darf null sein.
SCHEMA: dict[str, list[tuple[str, str]]] = {
    "termine/kpi_summary.json": [
        ("generated_at_local", STR),
        ("run_count", NUM),
        ("date_range", DICT),
        ("overview", DICT),
        ("overview.latest_run_has_valid_data", "bool"),
        ("overview.latest_median_days_until_next?", NUM),
        ("overview.latest_p90_days_until_next?", NUM),
        ("overview.last_valid_median_days_until_next?", NUM),
        ("overview.all_ok_median_days_until_next?", NUM),
        ("overview.maintenance_count", NUM),
        ("by_office", DICT),
        ("by_service", DICT),
    ],
    "maengelmelder/kpi_summary.json": [
        ("generated_at_local", STR),
        ("report_count", NUM),
        ("run_count", NUM),
        ("date_range", DICT),
        ("overview.open_count", NUM),
        ("overview.in_progress_count", NUM),
        ("overview.resolved_count", NUM),
        ("overview.resolution_rate", NUM),
        ("overview.open_gt_90d", NUM),
        ("overview.resolution_sample_count", NUM),
        ("overview.median_resolution_days?", NUM),
        ("overview.district_geo_resolved_count", NUM),
        ("by_month", DICT),
        ("by_district", DICT),
        ("by_dezernat", DICT),
        ("by_amt", DICT),
    ],
    "ris/kpi_summary.json": [
        ("generated_at_local", STR),
        ("paper_count", NUM),
        ("motions_overview.total", NUM),
        ("motions_overview.open_motions_total", NUM),
        ("motions_overview.open_or_referred_gt_90d", NUM),
        ("motions_overview.open_or_referred_gt_365d", NUM),
        ("motions_overview.by_motion_status", DICT),
        ("inquiries_overview.kleine_anfragen", DICT),
        ("inquiries_overview.grosse_anfragen", DICT),
        ("inquiries_overview.by_year", DICT),
    ],
    "haushalt/kpi_summary.json": [
        ("generated_at_local", STR),
        ("overview.latest_ist_year", NUM),
        ("overview.latest_ist_ordentliches_ergebnis", NUM),
        ("overview.latest_ansatz_year", NUM),
        ("overview.ansatz_ordentliches_ergebnis", NUM),
        ("overview.investitionsauszahlungen_2026_ansatz", NUM),
        ("series", "any"),
    ],
    "sdg/kpi_summary.json": [
        ("generated_at_local", STR),
        ("overview.improved_5y_count", NUM),
        ("overview.worsened_5y_count", NUM),
        ("overview.stable_5y_count", NUM),
        ("overview.better_than_hessen_count", NUM),
        ("overview.worse_than_hessen_count", NUM),
        ("overview.hessian_cities_ranked_count", NUM),
        ("overview.hessian_cities_top2_count", NUM),
        ("overview.catalog_type_i_live", NUM),
        ("overview.catalog_type_i_total", NUM),
        ("indicators", LIST),
    ],
    "stadtwirtschaft/kpi_summary.json": [
        ("generated_at_utc", STR),
        ("fiscal_year_latest", NUM),
        ("entities", LIST),
        ("consolidation.disjoint_sums.bankverbindlichkeiten.series", LIST),
        ("consolidation.disjoint_sums.investitionen.series", LIST),
        ("comparison_kernhaushalt.investitionen.kernhaushalt_2023.value_eur", NUM),
        ("comparison_kernhaushalt.schulden", DICT),
        ("stadt_beziehungen.buergschaften.value", NUM),
        ("stadt_beziehungen.zuschuesse_verlustausgleiche.summe", LIST),
        ("vorlage_reported.bilanzsumme.value", NUM),
        ("data_quality_notes", LIST),
    ],
    "stadtwirtschaft/zeitreihen.json": [
        ("series.klinikum_ergebnis", LIST),
        ("series.klinikum_eigenkapital", LIST),
        ("series.klinikum_eigenkapitalquote", LIST),
        ("series.mobilo_verlustuebernahme", LIST),
        ("series.heag_bankverbindlichkeiten", LIST),
        ("series.heag_eigenkapital", LIST),
        ("klinikum_bruecke.summe_sonstige", NUM),
        ("klinikum_bruecke.sonstige_veraenderung", LIST),
        ("mobilo_zuschuss_stadt.value", NUM),
        ("kontext", DICT),
    ],
    "klima/kpi_summary.json": [
        ("timestamp_utc", STR),
        ("temperature_kpis.warming_delta_c", NUM),
        ("air_latest.NO2.latest_year", NUM),
        ("air_latest.NO2.stations.668.value", NUM),
        ("air_latest.O3.stations.629", DICT),
        ("air_latest.PM10", DICT),
        ("air_latest.PM2.5", DICT),
    ],
}

# Optionale Dateien: nur prüfen, wenn vorhanden (der Pages-Build kopiert sie bedingt).
OPTIONAL = {
    "presse_kpi/kpi_summary.json",
    "presse_kpi/instagram_summary.json",
    "sdg/catalog_v4.json",
    "sdg/extra_type_i.json",
}

_MISSING = object()


def _walk(doc, path: str):
    """Liefert den Wert am Pfad oder _MISSING. Schlüssel mit Punkt ('PM2.5') werden unterstützt."""
    node = doc
    parts = path.split(".")
    i = 0
    while i < len(parts):
        if not isinstance(node, dict):
            return _MISSING
        # längsten passenden Schlüssel zuerst probieren, damit 'PM2.5' nicht zerfällt
        for j in range(len(parts), i, -1):
            key = ".".join(parts[i:j])
            if key in node:
                node = node[key]
                i = j
                break
        else:
            return _MISSING
    return node


def _type_ok(value, expected: str) -> bool:
    if expected == "any":
        return True
    if expected == NUM:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == STR:
        return isinstance(value, str) and value != ""
    if expected == DICT:
        return isinstance(value, dict) and len(value) > 0
    if expected == LIST:
        return isinstance(value, list) and len(value) > 0
    if expected == "bool":
        return isinstance(value, bool)
    return False


def check_file(root: Path, rel: str, rules: list[tuple[str, str]]) -> list[str]:
    path = root / "data" / rel
    if not path.exists():
        return [f"{rel}: Datei fehlt"]
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{rel}: ungültiges JSON ({exc})"]
    errors = []
    for raw_path, expected in rules:
        nullable = raw_path.endswith("?")
        dotted = raw_path.rstrip("?")
        value = _walk(doc, dotted)
        if value is _MISSING:
            errors.append(f"{rel}: Pflichtfeld '{dotted}' fehlt")
        elif value is None:
            if not nullable:
                errors.append(f"{rel}: '{dotted}' ist null (erwartet {expected})")
        elif not _type_ok(value, expected):
            errors.append(f"{rel}: '{dotted}' hat unerwarteten Typ/Inhalt (erwartet {expected}, ist {type(value).__name__})")
    return errors


def check_optional_json(root: Path, rel: str) -> list[str]:
    path = root / "data" / rel
    if not path.exists():
        return []
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{rel}: ungültiges JSON ({exc})"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args()
    errors: list[str] = []
    for rel, rules in SCHEMA.items():
        errors += check_file(args.root, rel, rules)
    for rel in sorted(OPTIONAL):
        errors += check_optional_json(args.root, rel)
    if errors:
        print(f"{len(errors)} Schema-Verstöße:", file=sys.stderr)
        for line in errors:
            print(" -", line, file=sys.stderr)
        return 1
    print(f"KPI-Schema ok ({len(SCHEMA)} Pflichtdateien geprüft)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
