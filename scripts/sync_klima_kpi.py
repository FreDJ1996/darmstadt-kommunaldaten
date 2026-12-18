#!/usr/bin/env python3
"""Darmstädter Temperatur-, Luftqualitäts- und Verkehrsdaten synchronisieren."""
import argparse
import csv
import fcntl
import io
import json
import math
import os
import shutil
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from urllib.parse import urldefrag, urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "klima"
PORTAL = "https://opendata.darmstadt.de"
CSV_URL = PORTAL + "/sites/default/files/Lufttemperatur_1961-2025_Extremwerte.csv"
UBA = "https://luftdaten.umweltbundesamt.de/api/air-data/v4/annualbalances/json"
TRAFFIC = PORTAL + "/dataset/verkehrsdaten-im-rohformat-"
PLATFORM = "https://datenplattform.darmstadt.de"
STATIONS = {"629": ("DEHE001", "Darmstadt (städt. Hintergrund)"),
            "668": ("DEHE040", "Darmstadt Hügelstraße (Verkehr)")}
COMPONENTS = {"5": ("NO2", 40, 10), "1": ("PM10", 40, 15),
              "9": ("PM2.5", 25, 5), "3": ("O3", 25, 3)}
FIELDS = "Jahr htemp_c htemp_datum ttemp_c tt_datum durchschnitt_t_c".split()


class Barrier(RuntimeError):
    """Zugriff gesperrt."""


class Incomplete(RuntimeError):
    """Quelle oder Snapshot strukturell unvollständig."""


def fetch(session, url, **params):
    for attempt in range(4):
        try:
            response = session.get(url, params=params, timeout=(10, 45))
            head = response.content[:16000].lower()
            if (response.status_code in (401, 403)
                    or response.headers.get("cf-mitigated") == "challenge"
                    or any(s in head for s in (b"cf-chl-", b"/challenge-platform/",
                                               b"<title>just a moment", b"<title>access denied"))):
                raise Barrier(f"Zugriff blockiert: {response.url} (HTTP {response.status_code})")
            if response.status_code == 429:
                if attempt == 3:
                    raise Barrier(f"Zugriff blockiert: {response.url} (HTTP 429)")
                wait = int(response.headers.get("Retry-After") or (2 ** (attempt + 1)))
                time.sleep(min(wait, 15))
                continue
            if response.status_code not in (408, 500, 502, 503, 504) or attempt == 3:
                response.raise_for_status()
                return response
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == 3:
                raise
        time.sleep(2 ** attempt)


def number(value):
    if value is None or str(value).strip() in ("", "-", "–"):
        return None
    try:
        n = float(str(value).strip().replace(",", "."))
    except ValueError as exc:
        raise Incomplete(f"Ungültiger Zahlenwert: {value!r}") from exc
    if not math.isfinite(n):
        raise Incomplete(f"Nicht endlicher Zahlenwert: {value!r}")
    return n


def temperatures(session):
    body = fetch(session, CSV_URL).content
    try:
        content = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = body.decode("iso-8859-1")
    reader = csv.DictReader(io.StringIO(content), delimiter=";")
    if reader.fieldnames != FIELDS:
        raise Incomplete(f"Unerwartete CSV-Spalten: {reader.fieldnames}")
    years = {}
    for row in reader:
        if None in row or None in row.values() or not row["Jahr"].strip().isdigit():
            raise Incomplete(f"Ungültige CSV-Zeile {reader.line_num}")
        year = int(row["Jahr"])
        if year in years:
            raise Incomplete(f"Doppeltes Temperaturjahr {year}")
        years[year] = dict(year=year, tmax_c=number(row["htemp_c"]),
                           tmax_date=row["htemp_datum"].strip() or None,
                           tmin_c=number(row["ttemp_c"]), tmin_date=row["tt_datum"].strip() or None,
                           tmean_c=number(row["durchschnitt_t_c"]))
    return [years[y] for y in sorted(years)]


def temperature_kpis(rows):
    ref = [r for r in rows if 1961 <= r["year"] <= 1990]
    recent = [r for r in rows if r["tmean_c"] is not None][-10:]
    if (len(ref) != 30 or len(recent) != 10
            or any(r[k] is None for r in ref for k in ("tmean_c", "tmax_c"))):
        raise Incomplete("Unvollständige Temperatur-Referenz oder Zehnjahresreihe")
    ref_mean = mean(r["tmean_c"] for r in ref)
    recent_mean = mean(r["tmean_c"] for r in recent)

    def extreme(field, select, date=None):
        candidates = [r for r in rows if r[field] is not None]
        if not candidates:
            raise Incomplete(f"Fehlende Temperaturwerte für {field}")
        record = select(candidates, key=lambda r: r[field])
        if date and not record[date]:
            raise Incomplete(f"Fehlendes Datum für Extremwert {field}")
        return record

    return dict(warmest_year=extreme("tmean_c", max), hottest_day=extreme("tmax_c", max, "tmax_date"),
                coldest_day=extreme("tmin_c", min, "tmin_date"),
                ref_1961_1990_tmean=round(ref_mean, 2),
                ref_1961_1990_tmax=round(mean(r["tmax_c"] for r in ref), 2),
                recent_10y_years=[r["year"] for r in recent], recent_10y_tmean=round(recent_mean, 2),
                warming_delta_c=round(recent_mean - ref_mean, 2))


def air_series(session, last_year):
    result = []
    for cid, (component, _, _) in COMPONENTS.items():
        for year in range(2010, last_year + 1):
            time.sleep(0.25)
            response = fetch(session, UBA, component=cid, year=year, lang="de")
            try:
                payload = response.json()
            except ValueError as exc:
                raise Incomplete(f"Ungültiges JSON: {response.url}") from exc
            if payload == {} and year == last_year:
                # Die laufende Jahresbilanz kann noch vollständig leer sein.
                continue
            if not isinstance(payload, dict) or "data" not in payload or not isinstance(payload["data"], (list, dict)):
                raise Incomplete(f"UBA-Datenliste fehlt: {response.url}")
            rows_data = list(payload["data"].values()) if isinstance(payload["data"], dict) else payload["data"]
            seen = set()
            for row in rows_data:
                if not isinstance(row, list) or not row:
                    raise Incomplete(f"Ungültige UBA-Zeile: {response.url}")
                station = str(row[0])
                if station not in STATIONS:
                    continue
                index = 3 if component == "O3" else 1
                if len(row) <= index or station in seen:
                    raise Incomplete(f"Kurze oder doppelte Zeile für {station}: {response.url}")
                seen.add(station)
                value = number(row[index])
                if value is None:
                    continue
                result.append(dict(component=component, year=year, station_id=station,
                                   station_code=STATIONS[station][0], station_name=STATIONS[station][1],
                                   value=value, days_over_120_3y=number(row[1]) if index == 3 else None))
    return result


def enrich_ozone_3y_means(series):
    by_station_year = {
        (r["station_id"], r["year"]): r["value"]
        for r in series
        if r.get("component") == "O3" and r.get("value") is not None
    }
    enriched = []
    for row in series:
        item = dict(row)
        if item.get("component") == "O3":
            y = item["year"]
            sid = item["station_id"]
            window = [by_station_year.get((sid, yr)) for yr in (y - 2, y - 1, y)]
            item["days_over_120_3y"] = round(mean(window), 1) if all(v is not None for v in window) else None
        enriched.append(item)
    return enriched


def latest_air(series):
    series = enrich_ozone_3y_means(series)
    latest = {}
    for component, eu, who in COMPONENTS.values():
        rows = [r for r in series if r["component"] == component]
        if not rows:
            raise Incomplete(f"Keine Darmstädter Jahreswerte für {component}")
        year = max(r["year"] for r in rows)
        ozone = component == "O3"
        stations = {}
        for row in rows:
            if row["year"] == year:
                eu_measure = row["days_over_120_3y"] if ozone else row["value"]
                stations[row["station_id"]] = dict(**row, eu_ok=None if eu_measure is None else eu_measure <= eu,
                                                   who_ok=row["value"] <= who)
        latest[component] = dict(latest_year=year, stations=stations, eu_threshold=eu,
                                 who_threshold=who, unit="Tage" if ozone else "µg/m³")
        if ozone:
            latest[component]["method"] = ("value = Tage über 120 µg/m³ im Kalenderjahr (UBA row[3]). "
                                            "EU-Zielwert-Abgleich nutzt das aus den Jahreswerten (y-2..y) "
                                            "berechnete Dreijahresmittel (≤ 25 Tage). "
                                            "who_ok vergleicht die Jahrestage mit der vorgegebenen "
                                            "Schwelle 3, als Näherung für den WHO-Abgleich.")
    return latest


class ZipLinks(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href and urlsplit(href).path.lower().endswith(".zip"):
                self.links.add(urldefrag(urljoin(self.base, href)).url)


def audit_entry(source, url, status, coverage, sdg, finding):
    return dict(source=source, url=url, access_status=status, coverage=coverage,
                sdg_relevance=sdg, finding=finding)


def audit(session, temps, air):
    inventory = {}
    for year in range(2022, 2027):
        if year > 2022:
            time.sleep(0.4)
        url = TRAFFIC + str(year)
        try:
            page = fetch(session, url)
        except requests.RequestException as exc:
            inventory[str(year)] = dict(url=url, status="error", zip_count=None, error=str(exc))
            continue
        if "<html" not in page.text.lower():
            raise Incomplete(f"Keine HTML-Dataset-Seite: {url}")
        parser = ZipLinks(page.url)
        parser.feed(page.text)
        inventory[str(year)] = dict(url=url, status="ok", zip_count=len(parser.links))
    return [
        audit_entry("Open Data Darmstadt (Lufttemperatur ab 1961)", CSV_URL, "open_csv",
                    [temps[0]["year"], temps[-1]["year"]], [13], "Jahresmittel und datierte Extremwerte."),
        audit_entry("UBA Air Data API v4 (DEHE001 / DEHE040)", UBA, "open_rest_v4",
                    [min(r["year"] for r in air), max(r["year"] for r in air)], [11],
                    "Stationsbezogene Jahresbilanzen für NO2, PM10, PM2.5 und O3."),
        audit_entry("Open Data Darmstadt (Verkehrsdaten Rohformat 2022–2026)", TRAFFIC + "2022",
                    "open_zip_inventory", inventory, [11, 13], "Eindeutige ZIP-Links je Dataset-Seite."),
        audit_entry("Urban Data Platform Darmstadt (datenplattform.darmstadt.de)", PLATFORM,
                    "no_open_api", "Umwelt, Mobilität und Energie", [11, 13],
                    "R-Shiny-Web-App (shiny.js, plotly-cc.min.js, leaflet.js) ohne öffentliche "
                    "SensorThings-/FROST-/REST-/CSV-Schnittstelle; offene Anfrage für SDG 11/13."),
    ]


def snapshot():
    now = datetime.now(timezone.utc)
    with requests.Session() as session:
        temps = temperatures(session)
        temperature_kpis(temps)
        air = enrich_ozone_3y_means(air_series(session, now.astimezone(ZoneInfo("Europe/Berlin")).year))
        latest_air(air)
        sources = audit(session, temps, air)
    return dict(timestamp_utc=now.isoformat(), temperature_series=temps, air_series=air, api_audit=sources)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def write_db(path, raw):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE temperature_series(year INTEGER PRIMARY KEY, tmax_c REAL, tmax_date TEXT,
                tmin_c REAL, tmin_date TEXT, tmean_c REAL);
            CREATE TABLE air_series(component TEXT, year INTEGER, station_id TEXT, station_code TEXT,
                station_name TEXT, value REAL, days_over_120_3y REAL, PRIMARY KEY(component,year,station_id));
            CREATE TABLE api_audit(source TEXT PRIMARY KEY, url TEXT, access_status TEXT,
                coverage TEXT, sdg_relevance TEXT, finding TEXT);
        """)
        db.executemany("INSERT INTO temperature_series VALUES (:year,:tmax_c,:tmax_date,:tmin_c,:tmin_date,:tmean_c)",
                       raw["temperature_series"])
        db.executemany("INSERT INTO air_series VALUES (:component,:year,:station_id,:station_code,"
                       ":station_name,:value,:days_over_120_3y)", raw["air_series"])
        db.executemany("INSERT INTO api_audit VALUES (:source,:url,:access_status,:coverage,:sdg_relevance,:finding)",
                       (dict(row, coverage=encode(row["coverage"]), sdg_relevance=encode(row["sdg_relevance"]))
                        for row in raw["api_audit"]))


@contextmanager
def data_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    fd = os.open(OUT, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def publish_pending():
    pending = OUT / ".pending"
    if pending.exists():
        for path in sorted(pending.iterdir()):
            target = DATA / path.name if path.name == "klima.sqlite" else OUT / path.name
            path.replace(target)
        pending.rmdir()


def run(args):
    if args.dry_run:
        raw = snapshot()
        print(encode(dict(timestamp_utc=raw["timestamp_utc"], temperature_kpis=temperature_kpis(raw["temperature_series"]),
                          api_audit=raw["api_audit"])))
        return
    with data_lock():
        publish_pending()
        with TemporaryDirectory(dir=OUT) as tmp:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            if args.snapshot:
                raw = snapshot()
                (stage / "raw_snapshot.json").write_text(encode(raw) + "\n", encoding="utf-8")
                history = OUT / "runs.jsonl"
                if history.exists():
                    shutil.copyfile(history, stage / history.name)
                with (stage / history.name).open("a", encoding="utf-8") as log:
                    log.write(encode(dict(timestamp_utc=raw["timestamp_utc"],
                                          temperature_years=len(raw["temperature_series"]),
                                          air_values=len(raw["air_series"]))) + "\n")
            else:
                raw = json.loads((OUT / "raw_snapshot.json").read_text(encoding="utf-8"))
            if args.build_db or args.export_kpi:
                try:
                    enriched_air = enrich_ozone_3y_means(raw["air_series"])
                    normalized = {**raw, "air_series": enriched_air}
                    summary = {**normalized, "temperature_kpis": temperature_kpis(normalized["temperature_series"]),
                               "air_latest": latest_air(enriched_air)}
                    write_db(stage / "klima.sqlite", normalized)
                except (KeyError, TypeError, ValueError, sqlite3.IntegrityError, sqlite3.ProgrammingError) as exc:
                    raise Incomplete(f"Ungültiger Snapshot: {exc}") from exc
                if args.export_kpi:
                    (stage / "kpi_summary.json").write_text(encode(summary) + "\n", encoding="utf-8")
            stage.replace(OUT / ".pending")
            publish_pending()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", action="store_true", help="Live-Quellen synchronisieren")
    parser.add_argument("--build-db", action="store_true", help="SQLite aus dem Snapshot bauen")
    parser.add_argument("--export-kpi", action="store_true", help="KPI-JSON und SQLite exportieren")
    parser.add_argument("--dry-run", action="store_true", help="Snapshot ohne Schreibzugriff prüfen")
    args = parser.parse_args()
    if not any((args.snapshot, args.build_db, args.export_kpi)):
        parser.error("Mindestens eine Aktion angeben.")
    if args.dry_run and (not args.snapshot or args.build_db or args.export_kpi):
        parser.error("--dry-run erfordert --snapshot als einzige Aktion.")
    try:
        run(args)
    except (Barrier, Incomplete, requests.RequestException, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f"{type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
