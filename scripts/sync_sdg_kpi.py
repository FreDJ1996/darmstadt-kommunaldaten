#!/usr/bin/env python3
"""Synchronisiert SDG-Indikatoren für Darmstadt & Vergleichsregionen aus Wegweiser Kommune."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

import requests

from sync_ris_kpi import BERLIN, Barrier, source_rows

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "sdg"


def export_url(end_year=None):
    if end_year is None:
        end_year = datetime.now(BERLIN).year
    return (
        "https://www.wegweiser-kommune.de/data-api/rest/export/"
        "nachhaltigkeit+darmstadt+wiesbaden+offenbach-am-main+kassel+frankfurt-am-main+hessen+deutschland"
        f"+2006-{end_year}+tabelle.json"
    )


EXPORT_URL = export_url()
HEADERS = {"User-Agent": "darmstadt-kommunaldaten-sdg-sync/1.0 (https://github.com/FreDJ1996/darmstadt-kommunaldaten)"}
ACCESS = re.compile(r"captcha|challenge|login|sign.?in|access denied|zugriff verweigert", re.I)

HESSIAN_CITIES = ("darmstadt", "wiesbaden", "offenbach-am-main", "kassel", "frankfurt-am-main")
OUTPUTS = ("raw_snapshot.json", "runs.jsonl")

SDG_META = {
    1: ("Keine Armut", "#e5243b"),
    2: ("Kein Hunger", "#dda63a"),
    3: ("Gesundheit & Wohlergehen", "#4c9f38"),
    4: ("Hochwertige Bildung", "#c5192d"),
    5: ("Geschlechtergleichheit", "#ff3a21"),
    6: ("Sauberes Wasser & Sanitär", "#26bde2"),
    7: ("Bezahlbare & saubere Energie", "#fcc30b"),
    8: ("Menschenwürdige Arbeit & Wirtschaft", "#a21942"),
    9: ("Industrie, Innovation & Infrastruktur", "#fd6925"),
    10: ("Weniger Ungleichheiten", "#dd1367"),
    11: ("Nachhaltige Städte & Gemeinden", "#fd9d24"),
    12: ("Nachhaltiger Konsum & Produktion", "#bf8b2e"),
    13: ("Maßnahmen zum Klimaschutz", "#3f7e44"),
    14: ("Leben unter Wasser", "#0a97d9"),
    15: ("Leben an Land", "#56c02b"),
    16: ("Frieden, Gerechtigkeit & Institutionen", "#00689d"),
    17: ("Partnerschaften für die Ziele", "#19486a"),
}

# Vollständiges Mapping der 53 Wegweiser-Kommune-Indikatoren im Thema "Nachhaltigkeit / SDGs"
INDICATOR_META = {
    212: (1, "lower"),    # SGB II-/SGB XII-Quote (%)
    96: (1, "lower"),     # Kinderarmut (%)
    97: (1, "lower"),     # Jugendarmut (%)
    98: (1, "lower"),     # Altersarmut (%)
    263: (1, "lower"),    # Wohnungslosigkeit (%)
    272: (2, "lower"),    # Stickstoffüberschuss der Landwirtschaft (kg/ha)
    256: (3, "lower"),    # Vorzeitige Sterblichkeit
    295: (3, "lower"),    # Wohnungsnahe Grundversorgung - Apotheke (m)
    297: (3, "lower"),    # Wohnungsnahe Grundversorgung - Hausarzt (m)
    305: (3, "lower"),    # Wohnungsnahe Grundversorgung - Krankenhaus (min)
    210: (3, "higher"),   # Personal in Pflegediensten
    201: (3, "higher"),   # Plätze in Pflegeheimen
    259: (3, "lower"),    # Luftschadstoffbelastung (µg/m³)
    296: (4, "lower"),    # Wohnungsnahe Grundversorgung - Grundschule (m)
    275: (4, "lower"),    # Schulabgänger:innen ohne Hauptschulabschluss (%)
    233: (4, "higher"),   # Unter 3-Jährige in Tageseinrichtungen (%)
    299: (4, "higher"),   # Integrative Kindertageseinrichtungen (%)
    70: (5, "higher"),    # Verhältnis Beschäftigungsquote Frauen/Männer (%)
    258: (5, "higher"),   # Frauenanteil in Stadtrat/Gemeinderat (%)
    203: (6, "higher"),   # Abwasserbehandlung (%)
    273: (7, "higher"),   # Strom aus erneuerbaren Quellen (kW/EW)
    260: (7, "higher"),   # Ladesäuleninfrastruktur (Ladepunkte je 1.000 EW)
    302: (8, "higher"),   # Bruttoinlandsprodukt (EUR/EW)
    261: (8, "lower"),    # Langzeitarbeitslosenquote (%)
    68: (8, "higher"),    # Beschäftigungsquote (%)
    62: (8, "higher"),    # Beschäftigungsquote 55-64 (%)
    31: (8, "lower"),     # Erwerbstätige Aufstocker:innen (%)
    253: (9, "higher"),   # Existenzgründungen (je 1.000 EW)
    67: (9, "higher"),    # Hochqualifizierte am Arbeitsort (%)
    294: (9, "higher"),   # Breitbandversorgung - Private Haushalte (%)
    215: (10, "higher"),  # Verhältnis Beschäftigungsquote Ausländer:innen/gesamt (%)
    293: (10, "lower"),   # Verhältnis Schulabbrecherquote Ausländer:innen/gesamt (%)
    220: (10, "higher"),  # Eingebürgerte im Jahr (%)
    262: (11, "lower"),   # Mietpreise (EUR/m²)
    230: (11, "neutral"), # Wohnfläche pro Person (m²)
    298: (11, "lower"),   # Wohnungsnahe Grundversorgung - Supermarkt (m)
    209: (11, "lower"),   # PKW-Dichte (Pkw je 1.000 EW)
    204: (11, "higher"),  # PKW mit Elektroantrieb (%)
    216: (11, "lower"),   # Verunglückte im Verkehr (je 1.000 EW)
    207: (11, "lower"),   # Flächeninanspruchnahme (%)
    205: (11, "lower"),   # Flächenneuinanspruchnahme (%)
    206: (11, "lower"),   # Flächennutzungsintensität (qm/EW)
    208: (11, "higher"),  # Naherholungsflächen (m²/EW)
    255: (12, "higher"),  # Fertiggestellte Wohngebäude mit erneuerbarer Energie (%)
    254: (12, "lower"),   # Trinkwasserverbrauch (l/EW/Tag)
    271: (12, "lower"),   # Abfallmenge (t/EW)
    213: (13, "lower"),   # Siedlungslast im Überschwemmungsgebiet (%)
    301: (15, "higher"),  # Naturschutzflächen (%)
    304: (15, "lower"),   # Landschaftsqualität (Hemerobiewert, 1=naturnah bis 7=naturfern)
    214: (16, "lower"),   # Straftaten (je 1.000 EW)
    316: (16, "higher"),  # Finanzmittelsaldo (EUR/EW)
    232: (16, "neutral"), # Steuereinnahmen pro EW (EUR/EW)
    318: (16, "lower"),   # Liquiditätskredite (EUR/EW)
}

# Zentrale Typ-II-Lücken aus dem Bertelsmann/Difu-Kernkatalog (SDG/Datenerhebung_Kurzfassung.xlsx),
# die nicht zentral über Bundes-/Landesstatistik vorliegen und lokal (Open Data / Anfrage) erhoben werden müssen.
TYPE_II_GAPS = [
    {"sdg": 2, "name": "Kinder mit Übergewicht (Schuleingang)", "note": "Nur lokal/Gesundheitsamt (Typ II)"},
    {"sdg": 2, "name": "Anteil ökologischer Landwirtschaft", "note": "Keine einheitliche Gemeindestatistik (Typ II)"},
    {"sdg": 6, "name": "Nitrat im Grundwasser", "note": "Messnetzdaten Land/Wasserversorger (Typ II)"},
    {"sdg": 7, "name": "Anteil Erneuerbarer am Gesamtenergieverbrauch", "note": "Kommunale Energie-/Wärmebilanz (Typ II)"},
    {"sdg": 7, "name": "Kommunale Investitionen in Erneuerbare Energien", "note": "Haushalt / Stadtwirtschaft ENTEGA (Typ II)"},
    {"sdg": 11, "name": "Modal Split (Wegeanteile ÖPNV/Rad/Fuß/MIV)", "note": "Mobilitätsbefragung / Open Data (Typ II)"},
    {"sdg": 12, "name": "EMAS-zertifizierte Standorte", "note": "Register / lokale Erhebung (Typ II)"},
    {"sdg": 13, "name": "CO₂-Ausstoß (Haushalte, Wirtschaft, Verkehr)", "note": "Kommunale Treibhausgasbilanz (Typ II)"},
    {"sdg": 14, "name": "Fließgewässerqualität", "note": "Gewässermonitoring (Typ II)"},
    {"sdg": 15, "name": "Nachhaltige Forstwirtschaft", "note": "Kommunale Forststatistik (Typ II)"},
    {"sdg": 16, "name": "Informelle Bürgerbeteiligung & OZG-Onlinequote", "note": "Verwaltungscontrolling / Open Data (Typ II)"},
    {"sdg": 17, "name": "Ausgaben für Entwicklungszusammenarbeit & Fair Trade", "note": "Haushalts-/Beschaffungsdaten (Typ II)"},
]


class Incomplete(RuntimeError):
    """Unerwartete Struktur in den Wegweiser-Kommune-Daten."""


def fetch_export(url=EXPORT_URL, session=None):
    sess = session or requests.Session()
    resp = sess.get(url, headers=HEADERS, timeout=30)
    if resp.status_code in {401, 403, 429} or resp.headers.get("cf-mitigated") == "challenge":
        raise Barrier(f"Zugangssperre bei {url} (HTTP {resp.status_code})")
    if ACCESS.search(resp.text[:2000]) and not resp.text.lstrip().startswith("{"):
        raise Barrier(f"Zugangssperre im Inhalt bei {url}")
    resp.raise_for_status()
    payload = resp.json()
    return normalize_payload(payload)


def normalize_payload(payload, expected_ids=None, expected_regions=None):
    if not isinstance(payload, dict):
        raise Incomplete("Ungültige JSON-Wurzel")
    topics = payload.get("indicatorsAndTopics") or []
    data = payload.get("data") or {}
    years = payload.get("years") or []
    regions = data.get("regions") or payload.get("regionsAndRegionFilters") or []
    ind_values = data.get("indicators") or []
    if not topics or not years or not regions or not ind_values:
        raise Incomplete("Fehlende Pflichtfelder im Wegweiser-Export")

    if not isinstance(years, list) or any(type(year) is not int for year in years) or len(set(years)) != len(years):
        raise Incomplete("Ungültige oder doppelte Jahresangaben")
    year_order = sorted(range(len(years)), key=years.__getitem__)

    meta_by_id = {}
    for topic in topics:
        for item in topic.get("indicators") or []:
            meta_by_id[int(item["id"])] = item

    reg_list = [
        {"slug": r["friendlyUrl"], "name": r["name"], "title": r.get("title", r["name"]), "ags": r.get("ags")}
        for r in regions
    ]
    reg_slugs = [r["slug"] for r in reg_list]
    if expected_regions is None:
        expected_regions = (*HESSIAN_CITIES, "hessen", "deutschland")
    if set(expected_regions).difference(reg_slugs) or len(set(reg_slugs)) != len(reg_slugs):
        raise Incomplete("Fehlende oder doppelte Regionen im Export")

    indicators = []
    for row in ind_values:
        iid = int(row["id"])
        meta = meta_by_id.get(iid) or {}
        if iid not in INDICATOR_META:
            raise Incomplete(f"Unbekannte Indikator-ID ohne SDG-Mapping: {iid} ({row.get('name')})")
        sdg_num, better = INDICATOR_META[iid]
        matrix = row.get("regionYearValues") or []
        if not isinstance(matrix, list) or len(matrix) != len(reg_slugs):
            raise Incomplete(f"Regionenanzahl weicht ab bei Indikator {iid}")
        values_by_region = {}
        for r_idx, slug in enumerate(reg_slugs):
            series = matrix[r_idx]
            if not isinstance(series, list) or len(series) != len(years):
                raise Incomplete(f"Jahresanzahl weicht ab bei Indikator {iid}, Region {slug}")
            try:
                values = [None if series[i] is None else float(series[i]) for i in year_order]
            except (TypeError, ValueError, OverflowError) as exc:
                raise Incomplete(f"Ungültiger Wert bei Indikator {iid}, Region {slug}") from exc
            if any(type(v) is bool for v in series) or any(v is not None and not math.isfinite(v) for v in values):
                raise Incomplete(f"Ungültiger Wert bei Indikator {iid}, Region {slug}")
            values_by_region[slug] = values

        places = meta.get("decimalPlaces")
        if places is not None and not re.fullmatch(r"[0-9]+", str(places)):
            raise Incomplete(f"Ungültige decimalPlaces bei Indikator {iid}")
        try:
            decimal_places = 0 if places is None else int(places)
        except ValueError as exc:
            raise Incomplete(f"Ungültige decimalPlaces bei Indikator {iid}") from exc

        indicators.append({
            "id": iid,
            "friendly_url": row.get("friendlyUrl") or meta.get("friendlyUrl") or str(iid),
            "name": row.get("name") or meta.get("name") or "",
            "unit": row.get("unit") or meta.get("unit") or "",
            "decimal_places": decimal_places,
            "sdg": sdg_num,
            "better": better,
            "explanation": (meta.get("explanation") or "").strip(),
            "calculation": (meta.get("calculation") or "").strip(),
            "source": (meta.get("source") or "").strip(),
            "values": values_by_region,
        })

    ids = {ind["id"] for ind in indicators}
    if set(INDICATOR_META if expected_ids is None else expected_ids).difference(ids) or len(ids) != len(indicators):
        raise Incomplete("Fehlende oder doppelte Indikatoren im Export")
    return {
        "years": [years[i] for i in year_order],
        "regions": reg_list,
        "indicators": sorted(indicators, key=lambda x: (x["sdg"], x["id"])),
    }


@contextmanager
def data_lock():
    OUT_DIR.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(OUT_DIR.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def finish_pending():
    stage = OUT_DIR / ".pending"
    if stage.exists():
        for name in OUTPUTS:
            if (stage / name).exists():
                (stage / name).replace(OUT_DIR / name)
        stage.rmdir()


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    path.chmod(0o644)


def persist(snapshot_obj, run):
    OUT_DIR.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT_DIR) as tmp:
        stage = Path(tmp)
        write_json(stage / OUTPUTS[0], snapshot_obj)
        path = stage / OUTPUTS[1]
        old = OUT_DIR / path.name
        with path.open("wb") as target:
            if old.exists() and old.stat().st_size:
                with old.open("rb") as source:
                    shutil.copyfileobj(source, target)
                    source.seek(-1, 2)
                    if source.read() != b"\n":
                        target.write(b"\n")
            target.write((json.dumps(run) + "\n").encode())
        path.chmod(0o644)
        stage.replace(OUT_DIR / ".pending")
        finish_pending()


def snapshot(dry_run=False, session=None):
    data = fetch_export(session=session)
    now = datetime.now(timezone.utc)
    run = {
        "timestamp_utc": now.isoformat(),
        "timestamp_local": now.astimezone(BERLIN).isoformat(),
        "indicator_count": len(data["indicators"]),
        "region_count": len(data["regions"]),
        "min_year": min(data["years"]),
        "max_year": max(data["years"]),
    }
    if not dry_run:
        persist(data, run)
    print(json.dumps({**run, "dry_run": dry_run}, ensure_ascii=False))
    return data


SCHEMA = """
CREATE TABLE runs(timestamp_utc TEXT PRIMARY KEY NOT NULL, timestamp_local TEXT NOT NULL,
                  indicator_count INTEGER, region_count INTEGER, min_year INTEGER, max_year INTEGER);
CREATE TABLE indicators(id INTEGER PRIMARY KEY NOT NULL, friendly_url TEXT, name TEXT, unit TEXT,
                        decimal_places INTEGER, sdg INTEGER, better TEXT, explanation TEXT,
                        calculation TEXT, source TEXT);
CREATE TABLE observations(indicator_id INTEGER REFERENCES indicators(id), region_slug TEXT,
                          year INTEGER, value REAL, PRIMARY KEY(indicator_id, region_slug, year));
CREATE INDEX obs_region_year ON observations(region_slug, year);
"""


def load_raw():
    path = OUT_DIR / OUTPUTS[0]
    if not path.exists():
        raise Incomplete(f"{path} fehlt; zuerst --snapshot ausführen")
    return json.loads(path.read_text(encoding="utf-8"))


def build_db():
    raw = load_raw()
    db = OUT_DIR.with_suffix(".sqlite")
    with TemporaryDirectory(dir=db.parent) as tmp:
        staged = Path(tmp) / db.name
        write_db(staged, raw)
        staged.replace(db)
    return db


def write_db(staged, raw):
    with closing(sqlite3.connect(staged)) as conn, conn:
        conn.executescript(SCHEMA)
        rpath = OUT_DIR / OUTPUTS[1]
        for line, run in source_rows(rpath):
            try:
                conn.execute(
                    "INSERT INTO runs VALUES(:timestamp_utc,:timestamp_local,:indicator_count,:region_count,:min_year,:max_year)",
                    run,
                )
            except sqlite3.Error as exc:
                raise ValueError(f"{rpath}:{line}: {exc}") from exc
        years = raw["years"]
        for ind in raw["indicators"]:
            conn.execute(
                "INSERT INTO indicators VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ind["id"], ind["friendly_url"], ind["name"], ind["unit"], ind["decimal_places"],
                 ind["sdg"], ind["better"], ind["explanation"], ind["calculation"], ind["source"]),
            )
            for slug, series in ind["values"].items():
                for yr, val in zip(years, series):
                    if val is not None:
                        conn.execute("INSERT INTO observations VALUES(?,?,?,?)", (ind["id"], slug, yr, val))
    staged.chmod(0o644)


def _compare(a, b, better, tol=1e-6):
    if a is None or b is None:
        return None
    if better == "neutral":
        return "neutral"
    diff = a - b
    if abs(diff) <= tol:
        return "equal"
    if better == "higher":
        return "better" if diff > 0 else "worse"
    return "better" if diff < 0 else "worse"


def _trend_5y(years, series, latest_idx, better):
    if latest_idx is None:
        return None, None, None, None
    latest_yr = years[latest_idx]
    latest_val = series[latest_idx]
    target_yr = latest_yr - 5
    # Suche exakt t-5 oder nächstliegendes früheres/späteres Jahr im Abstand <= 1 Jahr
    best_idx = None
    best_dist = 99
    for idx, yr in enumerate(years):
        if idx < latest_idx and series[idx] is not None:
            dist = abs(yr - target_yr)
            if dist <= 1 and dist < best_dist:
                best_dist = dist
                best_idx = idx
    if best_idx is None:
        return None, None, None, None
    prev_val = series[best_idx]
    delta = latest_val - prev_val
    rel = abs(delta) <= max(1e-6, abs(prev_val) * 0.01)
    if better == "neutral":
        state = "neutral"
    elif rel:
        state = "stable"
    elif (delta > 0 and better == "higher") or (delta < 0 and better == "lower"):
        state = "improved"
    else:
        state = "worsened"
    return years[best_idx], prev_val, delta, state


def export_kpi():
    raw = load_raw()
    db = OUT_DIR.with_suffix(".sqlite")
    with TemporaryDirectory(dir=db.parent) as db_tmp, TemporaryDirectory(dir=OUT_DIR) as summary_tmp:
        staged_db = Path(db_tmp) / db.name
        staged_summary = Path(summary_tmp) / "kpi_summary.json"
        write_db(staged_db, raw)
        write_json(staged_summary, kpi_summary(staged_db, raw))
        staged_db.replace(db)
        staged_summary.replace(OUT_DIR / staged_summary.name)


def kpi_summary(db, raw):
    years = raw["years"]
    regions = raw["regions"]
    reg_names = {r["slug"]: r["name"] for r in regions}

    with closing(sqlite3.connect(db)) as conn:
        run_count, last_utc = conn.execute("SELECT COUNT(*), MAX(timestamp_utc) FROM runs").fetchone()
        last_local_row = conn.execute("SELECT timestamp_local FROM runs WHERE timestamp_utc=?", (last_utc,)).fetchone()
        last_local = last_local_row[0] if last_local_row else None

    entries = []
    counts = {
        "improved": 0, "worsened": 0, "stable": 0,
        "better_hessen": 0, "worse_hessen": 0, "top2": 0, "ranked": 0,
    }
    sdg_stats = {
        n: {
            "sdg": n, "title": SDG_META[n][0], "color": SDG_META[n][1],
            "type_i_count": 0, "type_ii_gap_count": 0,
            "improved_count": 0, "worsened_count": 0, "better_than_hessen_count": 0,
        }
        for n in range(1, 18)
    }
    for gap in TYPE_II_GAPS:
        sdg_stats[gap["sdg"]]["type_ii_gap_count"] += 1

    max_latest_year = None
    for ind in raw["indicators"]:
        da_series = ind["values"].get("darmstadt") or [None] * len(years)
        latest_idx = next((i for i in range(len(years) - 1, -1, -1) if da_series[i] is not None), None)
        latest_yr = years[latest_idx] if latest_idx is not None else None
        if latest_yr is not None:
            max_latest_year = max(max_latest_year or latest_yr, latest_yr)
        da_val = da_series[latest_idx] if latest_idx is not None else None
        he_series = ind["values"].get("hessen") or [None] * len(years)
        de_series = ind["values"].get("deutschland") or [None] * len(years)
        he_val = he_series[latest_idx] if latest_idx is not None else None
        de_val = de_series[latest_idx] if latest_idx is not None else None

        prev_yr, prev_val, delta_5y, trend_5y = _trend_5y(years, da_series, latest_idx, ind["better"])
        vs_hessen = _compare(da_val, he_val, ind["better"])

        city_vals = {}
        if latest_idx is not None:
            for slug in HESSIAN_CITIES:
                if slug in ind["values"] and ind["values"][slug][latest_idx] is not None:
                    city_vals[slug] = ind["values"][slug][latest_idx]

        hessian_rank = None
        if ind["better"] in ("higher", "lower") and "darmstadt" in city_vals and len(city_vals) >= 2:
            rev = ind["better"] == "higher"
            da_v = city_vals["darmstadt"]
            # Wettbewerbsrang (bei Gleichstand gleicher Rang)
            hessian_rank = 1 + sum(1 for v in city_vals.values() if (v > da_v if rev else v < da_v))
            if len(city_vals) == len(HESSIAN_CITIES):
                counts["ranked"] += 1
                if hessian_rank <= 2:
                    counts["top2"] += 1

        st = sdg_stats[ind["sdg"]]
        st["type_i_count"] += 1
        if trend_5y == "improved":
            counts["improved"] += 1
            st["improved_count"] += 1
        elif trend_5y == "worsened":
            counts["worsened"] += 1
            st["worsened_count"] += 1
        elif trend_5y == "stable":
            counts["stable"] += 1
        if vs_hessen == "better":
            counts["better_hessen"] += 1
            st["better_than_hessen_count"] += 1
        elif vs_hessen == "worse":
            counts["worse_hessen"] += 1

        entries.append({
            "id": ind["id"],
            "friendly_url": ind["friendly_url"],
            "name": ind["name"],
            "sdg": ind["sdg"],
            "sdg_title": SDG_META[ind["sdg"]][0],
            "unit": ind["unit"],
            "decimal_places": ind["decimal_places"],
            "better": ind["better"],
            "explanation": ind["explanation"],
            "calculation": ind["calculation"],
            "source": ind["source"],
            "latest_year": latest_yr,
            "darmstadt_latest": da_val,
            "prev_5y_year": prev_yr,
            "darmstadt_prev_5y": prev_val,
            "delta_5y": delta_5y,
            "trend_5y": trend_5y,
            "hessen_latest": he_val,
            "deutschland_latest": de_val,
            "vs_hessen": vs_hessen,
            "hessian_rank": hessian_rank,
            "hessian_city_count": len(city_vals),
            "hessian_cities": {reg_names.get(k, k): v for k, v in city_vals.items()},
            "series": {
                "years": years,
                "darmstadt": da_series,
                "hessen": he_series,
                "deutschland": de_series,
            },
        })

    now = datetime.now(timezone.utc)
    return {
        "generated_at_utc": now.isoformat(),
        "generated_at_local": now.astimezone(BERLIN).isoformat(),
        "source_url": EXPORT_URL,
        "run_count": run_count,
        "last_run_local": last_local,
        "years": years,
        "regions": regions,
        "overview": {
            "indicator_count": len(entries),
            "sdgs_covered_count": sum(1 for s in sdg_stats.values() if s["type_i_count"] > 0),
            "type_ii_gap_count": len(TYPE_II_GAPS),
            "darmstadt_latest_year": max_latest_year,
            "improved_5y_count": counts["improved"],
            "worsened_5y_count": counts["worsened"],
            "stable_5y_count": counts["stable"],
            "better_than_hessen_count": counts["better_hessen"],
            "worse_than_hessen_count": counts["worse_hessen"],
            "hessian_cities_ranked_count": counts["ranked"],
            "hessian_cities_top2_count": counts["top2"],
        },
        "by_sdg": [sdg_stats[n] for n in range(1, 18)],
        "indicators": entries,
        "type_ii_gaps": TYPE_II_GAPS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for opt in ("snapshot", "build-db", "export-kpi", "dry-run"):
        parser.add_argument("--" + opt, action="store_true")
    args = parser.parse_args()
    if not (args.snapshot or args.build_db or args.export_kpi):
        parser.error("--snapshot, --build-db oder --export-kpi erforderlich")
    if args.dry_run and (not args.snapshot or args.build_db or args.export_kpi):
        parser.error("--dry-run nur mit --snapshot ohne Ausgabeoptionen")
    try:
        with data_lock():
            if args.dry_run and (OUT_DIR / ".pending").exists():
                raise Incomplete("Unvollständiger Schreibvorgang; regulären Lauf ausführen")
            finish_pending()
            if args.snapshot:
                snapshot(dry_run=args.dry_run)
            if args.export_kpi:
                export_kpi()
            elif args.build_db:
                build_db()
    except Incomplete as exc:
        print(exc, file=sys.stderr)
        return 3
    except (Barrier, ValueError, OSError, requests.RequestException, sqlite3.Error) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
