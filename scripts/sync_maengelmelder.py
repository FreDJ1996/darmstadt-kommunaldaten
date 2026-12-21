#!/usr/bin/env python3
"""Öffentliche Meldungen von „DA ist was!“ lesen und Statuswechsel protokollieren.

GET /bms verweist auf /bms/list.ajax (HTML; pageid ab 1, rows standardmäßig
10). /bms/search bietet messageid, text, state, type (Kategorie-ID),
order (desc-id / asc-id) und address. Ohne Filter: neueste ID zuerst.
Der Filter "Abschliessend bearbeitet" zeigt "Ungelöst Abgeschlossen";
das wird als "other" gezählt, da die Ursache des Abschlusses offen bleibt.
Der Pager nennt die Trefferzahl. Die Übersichtskarte nutzt GET
/api/v1/domain/2/message/geojson?sort=-created&rows=200&visible_map=1
(Punkte, Marker- und Infobox-URLs). Das ist nur eine Teilmenge.
GET /bms/<ID> liefert Koordinaten und die minutengenaue Bearbeitungshistorie.
Detailabrufe erfolgen nach Statusänderungen und verfügbarem Budget. Keine Formularaktionen.

total_reports zählt die in diesem Lauf erfolgreich gelesenen Meldungen.
reports_current bewahrt den letzten bekannten Stand auch außerhalb des Abrufs.
updated_at ist der jüngste öffentliche Historieneintrag, closed_at der Beginn
des aktuellen, explizit abgeschlossenen Status in der Historie.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import fcntl
import json
import math
from functools import lru_cache
import os
from pathlib import Path
import re
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urljoin
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "maengelmelder"
BASE = "https://da-bei.darmstadt.de/bms"
USER_AGENT = "darmstadt-kommunaldaten/1.0 (+https://github.com/FreDJ1996/darmstadt-kommunaldaten)"
BERLIN = ZoneInfo("Europe/Berlin")
STATES = {"Ungeprüft": "open", "in Bearbeitung": "in_progress", "Gelöst": "resolved",
          "Ungelöst Abgeschlossen": "other", "Abgelehnt": "rejected"}
TERMINAL = {"Gelöst", "Ungelöst Abgeschlossen", "Abgelehnt"}
DISTRICTS = ("Arheilgen", "Bessungen", "Eberstadt", "Kranichstein", "Wixhausen", "Mitte", "Nord", "Ost", "West")
DISTRICT = re.compile(r"\b\d{5}\s+(?:Darmstadt-)?(" + "|".join(DISTRICTS) + r")(?=,|$)")
OUTPUTS = ("status_events.jsonl", "reports_current.json", "runs.jsonl")

# Öffentliche Portalrubriken. Neue Rubriken erst nach Prüfung freigeben.
# Dezernatsverteilungsplan vom 08.07.2026 (docs/magistrat-und-dezernate.md).
def responsibility(dezernat, dezernent, amt):
    return dict(dezernat=dezernat, dezernent=dezernent, amt=amt,
                zuordnung_status="querschnitt" if dezernat == "Querschnitt" else "eindeutig")


def cross_department(offices):
    return responsibility("Querschnitt", "Mehrere Dezernate", f"Querschnitt ({offices})")


ORDER = responsibility("Dezernat VI", "Paul Georg Wandrey (CDU)", "Amt 32 (Bürger- und Ordnungsamt)")
MOBILITY = responsibility("Dezernat VI", "Paul Georg Wandrey (CDU)", "Amt 66 (Mobilitäts- und Tiefbauamt)")
EAD = responsibility("Dezernat IV", "André Schellenberg (CDU)", "EB EAD (70)")
GREEN = responsibility("Dezernat III", "Michael Kolmer (Bündnis 90/Die Grünen)", "Amt 67 (Grünflächenamt)")
CATEGORY_RESPONSIBILITY = {
    "Beleuchtung > Beleuchtung": MOBILITY,
    "Defekte & Störungen > Schäden an öffentlichen Einrichtungen": cross_department("mehrere Fachämter / EB IDA 65"),
    "Defekte & Störungen > Störung öffentlicher Uhren": cross_department("EB IDA 65 / Amt 66"),
    "E-Roller": ORDER,
    "Fahrzeuge ohne Zulassung > Fahrzeuge ohne Zulassung": ORDER,
    "Gehwegschäden > Kleinere Gehwegschäden": EAD,
    "Meldungen vom Kompass-Mängelmelder > Meldungen vom Kompass-Mängelmelder": ORDER,
    "Radverkehr > Defekte Verkehrsschilder und Wegweiser": MOBILITY,
    "Radverkehr > Fahrradständer: beschädigt, verschoben oder verschwunden": MOBILITY,
    "Radverkehr > Oberflächenschäden": EAD,
    "Radverkehr > Scherben, Müll und Äste auf Radwegen": EAD,
    "Radverkehr > Winterdienst auf Radwegen": EAD,
    "Sauberkeit & Stadtbild > Entfernung von Graffiti im öffentlichen Raum": cross_department("EB IDA 65 / EAD 70 / Amt 66 / Privat"),
    "Schrottfahrräder > Schrottfahrräder": ORDER,
    "Spielplätze > Defekte an Spielgeräten": GREEN,
    "Spielplätze > Müll auf Spielplätzen": cross_department("Amt 67 / EB EAD 70"),
    "Straßenschilder > Ampeln": MOBILITY,
    "Straßenschilder > Straßenschilder": MOBILITY,
    "Verschmutzungen": EAD,
    "Überfüllte Mülleimer in öffentlichen Parkanlagen > Überfüllte Mülleimer in öffentlichen Parkanlagen": EAD,
}
CATEGORIES = set(CATEGORY_RESPONSIBILITY)
REPORT_KEYS = ("report_id", "url", "category", "title", "status_raw", "status", "status_note",
               "district", "lat", "lon", "created_date", "created_at_local", "created_at_utc",
               "updated_at_local", "updated_at_utc", "closed_at_local", "closed_at_utc",
               "first_seen_utc", "last_seen_utc", "details_fetched", "in_portal", "detail_refresh_pending")
RUN_KEYS = ("run_id", "timestamp_utc", "timestamp_local", "total_reports", "portal_total",
            "errors", "new_reports", "status_changes", "partial_limit")
EVENT_KEYS = ("run_id", "timestamp_utc", "timestamp_local", "event_id", "report_id", "event_type",
              "old_status", "new_status", "old_status_raw", "new_status_raw", "category", "created_at_utc")


def wgs84_to_utm32n(lat, lon):
    """Transverse Mercator, Zone 32 Nord, in Metern."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    phi, lon0 = math.radians(lat), math.radians(9.0)
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    n = a / math.sqrt(1 - e2 * math.sin(phi)**2)
    t = math.tan(phi)**2
    c = ep2 * math.cos(phi)**2
    u = (math.radians(lon) - lon0) * math.cos(phi)
    m = a * ((1 - e2/4 - 3*e2**2/64 - 5*e2**3/256) * phi
             - (3*e2/8 + 3*e2**2/32 + 45*e2**3/1024) * math.sin(2*phi)
             + (15*e2**2/256 + 45*e2**3/1024) * math.sin(4*phi)
             - 35*e2**3/3072 * math.sin(6*phi))
    x = 500000.0 + k0 * n * (u + (1-t+c)*u**3/6 + (5-18*t+t*t+72*c-58*ep2)*u**5/120)
    y = k0 * (m + n * math.tan(phi) * (u**2/2 + (5-t+9*c+4*c*c)*u**4/24
                                        + (61-58*t+t*t+600*c-330*ep2)*u**6/720))
    return x, y


def point_in_ring(x, y, ring):
    if len(ring) < 3:
        return False
    inside = False
    ax, ay = ring[-1][:2]
    for point in ring:
        bx, by = point[:2]
        if (ay > y) != (by > y) and x < ax + (y-ay) * (bx-ax) / (by-ay):
            inside = not inside
        ax, ay = bx, by
    return inside


def point_in_polygon(x, y, rings):
    return (bool(rings) and point_in_ring(x, y, rings[0])
            and not any(point_in_ring(x, y, hole) for hole in rings[1:]))


@lru_cache(maxsize=4)
def district_polygons(path, mtime_ns):
    polygons = []
    for feature in json.loads(path.read_text(encoding="utf-8"))["features"]:
        name = feature["properties"]["DAStadttei"].removeprefix("Darmstadt-")
        if name == "Arheiligen":
            name = "Arheilgen"
        geometry = feature["geometry"]
        if geometry["type"] not in ("Polygon", "MultiPolygon"):
            continue
        coords = geometry["coordinates"]
        for rings in ([coords] if geometry["type"] == "Polygon" else coords):
            xs, ys = zip(*(point[:2] for point in rings[0]))
            polygons.append((min(xs), min(ys), max(xs), max(ys), name, rings))
    return polygons


def resolve_district(lat, lon, path=None):
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (lat, lon)):
        return None
    path = OUT_DIR / "stadtteile.geojson" if path is None else Path(path)
    try:
        polygons = district_polygons(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None
    x, y = wgs84_to_utm32n(lat, lon)
    for left, bottom, right, top, name, rings in polygons:
        if left <= x <= right and bottom <= y <= top and point_in_polygon(x, y, rings):
            return name
    return None


def fill_district(row, path=None):
    if not row.get("district"):
        row["district"] = resolve_district(row.get("lat"), row.get("lon"), path)
        if row["district"]:
            row["district_source"] = "geo"


def validate_labels(category, raw):
    if not isinstance(category, str) or category not in CATEGORIES or not isinstance(raw, str) or raw not in STATES:
        raise ValueError("Fehlende oder unbekannte Kategorie bzw. Statusangabe")


class Barrier(RuntimeError):
    """Zugangssperre. Keine weiteren Abrufe."""


class Client:
    def __init__(self, session):
        self.session = session
        self.session.headers["User-Agent"] = USER_AGENT
        self.last = 0.0

    def get(self, url, params=None):
        if url not in {BASE, BASE + "/list.ajax"} and not re.fullmatch(re.escape(BASE) + r"/[0-9]+", url):
            raise ValueError(f"Unbekannter Leseendpunkt: {url}")
        time.sleep(max(0, self.last + 0.5 - time.monotonic()))
        try:
            r = self.session.get(url, params=params, timeout=30, allow_redirects=False)
        finally:
            self.last = time.monotonic()
        if r.status_code in {401, 403, 429}:
            raise Barrier(f"{r.url} — HTTP {r.status_code}")
        if r.headers.get("cf-mitigated", "").lower() == "challenge":
            raise Barrier(f"{r.url} — Cloudflare-Challenge")
        if r.is_redirect:
            target = urljoin(r.url, r.headers["Location"])
            if re.search(r"login|sign.?in|anmeld|auth|captcha|challenge", target, re.I):
                raise Barrier(f"{r.url} → {target} — Zugangssperre")
            raise ValueError(f"{r.url} — unerwartete Weiterleitung auf {target}")
        page = BeautifulSoup(r.content, "lxml")
        if (page.select_one('input[type=password], iframe[src*=captcha i], [data-sitekey], '
                            'script[src*=challenge-platform], form#challenge-form')
                or re.search(r"cf-chl-|verify you are human|checking your browser|access denied|"
                             r"anmeldung erforderlich|login required|captcha|zu viele anfragen",
                             page.title.get_text(" ", strip=True) if page.title else "", re.I)
                or (not page.select_one('.message-short-tile, .bms-message-attributes, #frm-bms-search')
                    and re.search(r"captcha|verify you are human|anmeldung erforderlich|login required|"
                                  r"checking your browser|melden sie sich .* an|bitte anmelden|"
                                  r"sie müssen angemeldet sein|please (?:log|sign) in|access denied|"
                                  r"challenge-platform|cf-chl-",
                                  r.text, re.I))):
            raise Barrier(f"{r.url} — CAPTCHA, Challenge oder Anmeldung")
        r.raise_for_status()
        return page


def detail_fields(page):
    fields = {}
    for term in page.select(".bms-message-attributes dt"):
        key = term.get_text(strip=True)
        if key in {"Kategorie", "Status", "Geokoordinaten"}:
            value = term.find_next_sibling(["dt", "dd"])
            if value and value.name == "dd":
                fields[key] = value.get_text(" ", strip=True)
    validate_labels(fields.get("Kategorie"), fields.get("Status"))
    return fields


def times(row, key, local):
    row[key + "_local"] = local.isoformat() if local else None
    row[key + "_utc"] = local.astimezone(timezone.utc).isoformat() if local else None


def tile_record(tile, rid, now):
    labels = [node.get_text(" ", strip=True) for node in tile.select(".wdw-details")]
    fields = dict(label.split(":", 1) for label in labels if ":" in label)
    category = fields.get("Kategorie", "").strip()
    raw = fields.get("Status", "").strip()
    validate_labels(category, raw)
    created_date = None
    for label in labels:
        if match := re.fullmatch(r"Gemeldet am (\d\d\.\d\d\.\d{4})", label):
            created_date = datetime.strptime(match[1], "%d.%m.%Y").date().isoformat()
            break
    position = tile.select_one(".message-detail-position")
    district = DISTRICT.search(position.get("aria-label", "")) if position else None
    # Nur die öffentliche Kategorie als Titel übernehmen, keinen Meldungsfreitext.
    return dict(report_id=rid, url=f"{BASE}/{rid}", category=category, title=category.split(" > ")[-1],
                status_raw=raw, status=STATES[raw], status_note=None,
                district=district[1] if district else None, lat=None, lon=None,
                created_date=created_date, created_at_local=created_date, created_at_utc=None,
                updated_at_local=None, updated_at_utc=None, closed_at_local=None, closed_at_utc=None,
                first_seen_utc=now, last_seen_utc=now, details_fetched=False, in_portal=True, detail_refresh_pending=False)


def with_details(tile_row, page):
    fields = detail_fields(page)
    category, raw = fields["Kategorie"], fields["Status"]
    row = dict(tile_row, category=category, title=category.split(" > ")[-1], status_raw=raw,
               status=STATES[raw])
    coord = re.fullmatch(r"(-?\d+(?:,\d+)?)\s+-\s+(-?\d+(?:,\d+)?)", fields.get("Geokoordinaten", ""))
    if coord:
        row["lat"], row["lon"] = (float(v.replace(",", ".")) for v in coord.groups())
    fill_district(row)
    history = []
    created = None
    for item in page.select(".bms-history .history-item"):
        label = item.select_one(".media-heading small")
        state = item.select_one(".bms-history-status")
        match = label and re.search(r"(\d\d\.\d\d\.\d{4}) um (\d\d:\d\d) Uhr", label.get_text(" ", strip=True))
        if not match:
            raise ValueError("Unbekanntes Historien-Datumsformat")
        stamp = datetime.strptime(" ".join(match.groups()), "%d.%m.%Y %H:%M").replace(tzinfo=BERLIN)
        # In der Zeitumstellungsstunde nennt das Portal keinen UTC-Offset.
        if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
            stamp = None
        history.append((state.get_text(" ", strip=True) if state else None, stamp))
        if item.select_one('[class*="bms-classic-created-"]'):
            created = stamp
    if created:
        times(row, "created_at", created)
        row["created_date"] = created.date().isoformat()
    times(row, "updated_at", history[0][1] if history else None)
    closed = None
    if raw in TERMINAL:
        for state, stamp in history:  # Neuestes zuerst. Wiedereröffnungen berücksichtigen.
            if state != raw:
                break
            closed = stamp
    times(row, "closed_at", closed)
    row["details_fetched"] = bool(history)
    if history:
        row["detail_refresh_pending"] = False
    return row


class IncompleteList(ValueError):
    """Die Seiten bilden keinen vollständigen, eindeutigen Listenstand ab."""


def list_records(client, limit, now):
    rows = min(limit, 50) if limit else 50
    records = {}
    total = None
    pageid = 1
    while True:
        page = client.get(BASE + "/list.ajax", {"pageid": pageid, "rows": rows})
        tiles = page.select("#bms-messages-tiles .message-short-tile")
        pager = page.select_one("#wdw-pager-total-entries[data-entries-count]")
        if pager is None:
            if pageid == 1 and not tiles and page.select_one("p.no-messages"):
                return records, 0
            raise IncompleteList("Gesamtzahl der Meldungen fehlt")
        count = int(pager["data-entries-count"])
        if total is not None and count != total:
            raise IncompleteList("Gesamtzahl während des Abrufs geändert")
        total = count
        if not tiles and total == 0 and pageid == 1:
            return records, 0
        before = len(records)
        for tile in tiles:
            match = re.fullmatch(r"message([0-9]+)", tile.get("id", ""))
            if not match:
                raise ValueError("Meldungskennung fehlt in der Liste")
            rid = match[1]
            if rid in records:
                raise IncompleteList("Wiederholte Meldung in der Liste")
            records[rid] = tile_record(tile, rid, now)
        if before == len(records) or len(tiles) != min(rows, total - before):
            raise IncompleteList("Unvollständige Ergebnisseite")
        if limit and len(records) >= limit:
            return dict(list(records.items())[:limit]), total
        if len(records) == total:
            return records, total
        pageid += 1


def fetch(client, limit, now, previous=None, details="changed", max_details=150):
    previous = previous or {}
    entry = client.get(BASE)
    if not entry.select_one('[data-ajaxuri="/bms/list.ajax"]'):
        raise ValueError(f"{BASE} — Meldungsliste fehlt")
    try:
        records, total = list_records(client, limit, now)
    except IncompleteList:
        records, total = list_records(client, limit, now)
    errors = 0
    priority, backfill = [], []
    for rid, row in records.items():
        old = previous.get(rid, {})
        unchanged = old.get("status_raw") == row["status_raw"]
        row["detail_refresh_pending"] = bool(old and (not unchanged or old.get("detail_refresh_pending")))
        verified = unchanged and old.get("details_fetched") is True
        fields = ["first_seen_utc", "lat", "lon", "created_at_utc", "created_at_local"]
        if verified:
            fields.extend(("updated_at_utc", "updated_at_local", "closed_at_utc", "closed_at_local"))
            row["details_fetched"] = True
        if row["district"] is None:
            row["district"] = old.get("district")
        for field in fields:
            if old.get(field) is not None:
                row[field] = old[field]
        if row["created_at_local"]:
            row["created_date"] = row["created_at_local"][:10]
        elif old.get("created_date"):
            row["created_date"] = old["created_date"]
        if details != "none" and not (details == "changed" and verified):
            queue = backfill if unchanged and not row["detail_refresh_pending"] else priority
            queue.append(rid)

    queue = priority + backfill
    for rid in queue[:max_details or None]:
        try:
            records[rid] = with_details(records[rid], client.get(f"{BASE}/{rid}"))
        except (ValueError, requests.RequestException) as exc:
            print(f"{BASE}/{rid} — {exc}", file=sys.stderr)
            errors += 1
    return records, total, errors


def delta(previous, records, run, complete=False):
    current = {row["report_id"]: project("reports", row) for row in previous}
    if complete:
        for rid in current.keys() - records.keys():
            current[rid]["in_portal"] = False
    events = []
    for rid, row in records.items():
        row = project("reports", dict(row, in_portal=True))
        old = current.get(rid)
        if old:
            row["first_seen_utc"] = old["first_seen_utc"]
        current[rid] = row
        if old and (old["status"], old["status_raw"]) == (row["status"], row["status_raw"]):
            continue
        events.append(dict(run_id=run["run_id"], timestamp_utc=run["timestamp_utc"],
                           timestamp_local=run["timestamp_local"], event_id=str(uuid4()), report_id=rid,
                           event_type="status_changed" if old else "discovered",
                           old_status=old["status"] if old else None, new_status=row["status"],
                           old_status_raw=old["status_raw"] if old else None, new_status_raw=row["status_raw"],
                           category=row["category"], created_at_utc=row["created_at_utc"]))
    return [current[rid] for rid in sorted(current)], events


def finish_pending(out):
    pending = out / ".pending"
    if pending.exists():
        for name in OUTPUTS:
            source = pending / name
            if source.exists():
                source.replace(out / name)
        pending.rmdir()


def persist(out, current, events, run):
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out) as name:
        stage = Path(name)
        for filename, rows in zip(OUTPUTS, (events, current, [run])):
            target = stage / filename
            with target.open("w", encoding="utf-8") as handle:
                if filename.endswith(".jsonl"):
                    table = Path(filename).stem
                    for _, old in table_rows(out / filename, table):
                        print(json.dumps(old, ensure_ascii=False), file=handle)
                    for row in rows:
                        print(json.dumps(project(table, row), ensure_ascii=False), file=handle)
                else:
                    json.dump([project("reports", row) for row in rows], handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
            os.chmod(target, 0o644)
        with closing(sqlite3.connect(":memory:")) as db:
            load_tables(db, stage)
        stage.replace(out / ".pending")
        finish_pending(out)


@contextmanager
def data_lock():
    # Verzeichnissperre ohne Lockdatei. Parallelstarts sehen denselben Commit vollständig.
    fd = os.open(OUT_DIR.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def snapshot(limit, dry_run, details="changed", max_details=150):
    with data_lock():
        if dry_run and (OUT_DIR / ".pending").exists():
            raise ValueError("Unvollständiger Schreibvorgang: regulären Snapshot ausführen")
        if not dry_run:
            finish_pending(OUT_DIR)
        stamp = datetime.now(timezone.utc)
        run = dict(run_id=str(uuid4()), timestamp_utc=stamp.isoformat(),
                   timestamp_local=stamp.astimezone(BERLIN).isoformat())
        previous = [row for _, row in table_rows(OUT_DIR / "reports_current.json", "reports")]
        with requests.Session() as session:
            records, total, errors = fetch(Client(session), limit, run["timestamp_utc"],
                                           {r["report_id"]: r for r in previous}, details, max_details)
        current, events = delta(previous, records, run, complete=limit == 0 and errors == 0)
        new = sum(e["event_type"] == "discovered" for e in events)
        run.update(total_reports=len(records), portal_total=total, errors=errors,
                   new_reports=new, status_changes=len(events) - new, partial_limit=bool(limit and limit < total))
        if not dry_run:
            persist(OUT_DIR, current, events, run)
        summary = dict(**run,
                       by_status=Counter(r["status"] for r in records.values()),
                       by_category=Counter(r["category"] for r in records.values()))
        if dry_run:
            summary["sample"] = list(records.values())[:3]
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 3 if errors else 0


def source_rows(path):
    """Liefert Datensätze mit physischer Startzeile, auch aus mehrzeiligen JSON-Arrays."""
    if not path.exists():
        return
    if path.suffix == ".jsonl":
        with path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                try:
                    yield number, json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{number}: {exc.msg}") from exc
        return

    content = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    whitespace = re.compile(r"[ \n\t\r]*")
    pos = whitespace.match(content).end()
    line = 1 + content.count("\n", 0, pos)
    if content[pos:pos + 1] != "[":
        raise ValueError(f"{path}:{line}: JSON-Array erwartet")

    def advance(start):
        nonlocal pos, line
        end = whitespace.match(content, start).end()
        line += content.count("\n", pos, end)
        pos = end

    advance(pos + 1)
    if content[pos:pos + 1] != "]":
        while True:
            try:
                row, end = decoder.raw_decode(content, pos)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{exc.lineno}: {exc.msg}") from exc
            yield line, row
            advance(end)
            if content[pos:pos + 1] == "]":
                break
            if content[pos:pos + 1] != ",":
                raise ValueError(f"{path}:{line}: Komma oder Array-Ende erwartet")
            advance(pos + 1)
    advance(pos + 1)
    if pos != len(content):
        raise ValueError(f"{path}:{line}: Unerwarteter Inhalt nach JSON-Array")


# Nullable Spalten enthalten optionale Portalangaben und historische Detaildaten.
SCHEMAS = {
    "runs": """run_id TEXT PRIMARY KEY NOT NULL, timestamp_utc TEXT NOT NULL, timestamp_local TEXT NOT NULL,
        total_reports INTEGER NOT NULL, portal_total INTEGER NOT NULL, errors INTEGER NOT NULL,
        new_reports INTEGER NOT NULL, status_changes INTEGER NOT NULL, partial_limit INTEGER NOT NULL""",
    "reports": """report_id TEXT PRIMARY KEY NOT NULL, url TEXT NOT NULL, category TEXT NOT NULL,
        title TEXT NOT NULL, status_raw TEXT NOT NULL, status TEXT NOT NULL, district TEXT, district_source TEXT, lat REAL,
        lon REAL, details_fetched INTEGER NOT NULL, first_seen_utc TEXT NOT NULL, last_seen_utc TEXT NOT NULL,
        created_at_utc TEXT, created_at_local TEXT, created_date TEXT, updated_at_utc TEXT,
        updated_at_local TEXT, closed_at_utc TEXT, closed_at_local TEXT, status_note TEXT,
        in_portal INTEGER NOT NULL, detail_refresh_pending INTEGER NOT NULL""",
    "status_events": """event_id TEXT PRIMARY KEY NOT NULL, run_id TEXT NOT NULL, timestamp_utc TEXT NOT NULL,
        timestamp_local TEXT NOT NULL, report_id TEXT NOT NULL, event_type TEXT NOT NULL, old_status TEXT,
        new_status TEXT NOT NULL, old_status_raw TEXT, new_status_raw TEXT NOT NULL, category TEXT NOT NULL,
        created_at_utc TEXT, UNIQUE(run_id, report_id),
        FOREIGN KEY(run_id) REFERENCES runs(run_id), FOREIGN KEY(report_id) REFERENCES reports(report_id)""",
}


def normalize_report(row, source):
    category, raw = row["category"], row["status_raw"]
    validate_labels(category, raw)
    row.update(title=category.split(" > ")[-1], status=STATES[raw], status_note=None,
               url=f"{BASE}/{row['report_id']}")
    for key in ("details_fetched", "in_portal", "detail_refresh_pending"):
        row[key] = source.get(key, key == "in_portal")
        if not isinstance(row[key], bool):
            raise ValueError(f"Ungültiger Wahrheitswert für {key}")
    # Nur Portalangaben persistieren, damit die Geo-Herkunft beim Neuaufbau erhalten bleibt.
    if source.get("district_source") == "geo" or row["district"] == "":
        row["district"] = None
    if row["district"] is not None and row["district"] not in DISTRICTS:
        raise ValueError("Unbekannter Stadtteil")
    for key, bound in (("lat", 90), ("lon", 180)):
        value = row[key]
        if value is not None and (type(value) not in (int, float) or not -bound <= value <= bound):
            raise ValueError("Ungültige Koordinaten")
    if row["created_date"] is None and row["created_at_local"]:
        row["created_date"] = row["created_at_local"][:10]


def project(table, source):
    if not isinstance(source, dict):
        raise ValueError("JSON-Objekt erwartet")
    keys = {"reports": REPORT_KEYS, "status_events": EVENT_KEYS, "runs": RUN_KEYS}[table]
    row = {key: source.get(key) for key in keys}
    for key in ("run_id", "event_id"):
        if key in row and not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", row[key] or ""):
            raise ValueError(f"Ungültige Kennung für {key}")
    if "report_id" in row and not re.fullmatch(r"[0-9]+", row["report_id"] or ""):
        raise ValueError("Ungültige Meldungskennung")
    for key, value in row.items():
        if value is not None and (key.endswith(("_utc", "_local")) or key == "created_date"):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9T:+.Z -]+", value):
                raise ValueError(f"Ungültiges Zeitformat für {key}")
            if key == "created_date":
                date.fromisoformat(value)
            else:
                datetime.fromisoformat(value)
    if table == "reports":
        normalize_report(row, source)
    elif table == "status_events":
        if row["event_type"] not in ("discovered", "status_changed"):
            raise ValueError("Unbekannter Ereignistyp")
        validate_labels(row["category"], row["new_status_raw"])
        row["new_status"] = STATES[row["new_status_raw"]]
        old = row["old_status_raw"]
        if old is not None and old not in STATES:
            raise ValueError("Unbekannter vorheriger Status")
        row["old_status"] = STATES.get(old)
    else:
        for key in ("total_reports", "portal_total", "errors", "new_reports", "status_changes"):
            if type(row[key]) is not int or row[key] < 0:
                raise ValueError(f"Ungültige Anzahl für {key}")
        if not isinstance(row["partial_limit"], bool):
            raise ValueError("Ungültiger Wert für partial_limit")
    return row


def table_rows(path, table):
    for line, row in source_rows(path):
        try:
            yield line, project(table, row)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc


def load_tables(db, directory):
    db.execute("PRAGMA foreign_keys=ON")
    for table, schema in SCHEMAS.items():
        db.execute(f"CREATE TABLE {table} ({schema})")
        path = directory / ("reports_current.json" if table == "reports" else table + ".jsonl")
        columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
        placeholders = ", ".join("?" for _ in columns)
        for line, row in table_rows(path, table):
            if table == "reports":
                fill_district(row, directory / "stadtteile.geojson")
            try:
                db.execute(f"INSERT INTO {table} VALUES ({placeholders})",
                           [row.get(column) for column in columns])
            except (sqlite3.Error, OverflowError) as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc


def build_db():
    target = OUT_DIR.parent / "maengelmelder.sqlite"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as stage:
        temp = Path(stage) / target.name
        with closing(sqlite3.connect(temp)) as db, db:
            load_tables(db, OUT_DIR)
            for table, columns in (("reports", ("status", "category", "district", "created_date")),
                                   ("status_events", ("report_id", "timestamp_utc"))):
                for column in columns:
                    db.execute(f"CREATE INDEX {table}_{column} ON {table}({column})")
        temp.chmod(0o644)
        temp.replace(target)
    return target


def resolution_days(row):
    stamps = []
    for field in ("created_at", "closed_at"):
        value = row[field + "_utc"] or row[field + "_local"]
        if not value or len(value) <= 10:  # Listendatum ohne Uhrzeit
            return None
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=BERLIN)
        stamps.append(stamp.astimezone(timezone.utc))
    days = (stamps[1] - stamps[0]).total_seconds() / 86400
    return days if days >= 0 else None


def metrics(rows, reference, group):
    counts = Counter(row["status"] for row in rows)
    result = {status + "_count": counts[status] for status in STATES.values()}
    result["resolution_rate"] = counts["resolved"] / len(rows) if rows else None
    if group == "overview":
        result["archived_count"] = sum(not row["in_portal"] for row in rows)
        result["resolved_undated_count"] = sum(row["status"] == "resolved" and not row["closed_at_local"] for row in rows)
        result["details_fetched_count"] = sum(row["details_fetched"] for row in rows)
    else:
        result["report_count"] = len(rows)
    if group != "district":
        durations = sorted(days for row in rows if row["status"] == "resolved"
                           if (days := resolution_days(row)) is not None)
        result.update(resolution_sample_count=len(durations),
                      median_resolution_days=statistics.median(durations) if durations else None,
                      p90_resolution_days=durations[math.ceil(.9 * len(durations)) - 1] if durations else None)
    ages = [(reference - date.fromisoformat(row["created_date"])).days for row in rows
            if row["in_portal"] and row["status"] in ("open", "in_progress") and row["created_date"]]
    for threshold in ((30, 90, 180) if group != "district" else (30, 90)):
        result[f"open_gt_{threshold}d"] = sum(age > threshold for age in ages)
    return result


def grouped_responsibility(categories, reference, field):
    groups = defaultdict(list)
    for category, rows in categories.items():
        groups[CATEGORY_RESPONSIBILITY[category][field]].extend(rows)
    result = {}
    for key, rows in sorted(groups.items()):
        names = sorted({row["category"] for row in rows})
        info = CATEGORY_RESPONSIBILITY[names[0]].copy()
        if field == "dezernat":
            del info["amt"]
        result[key] = dict(metrics(rows, reference, field), categories=names, **info)
    return result


def export_kpi():
    with closing(sqlite3.connect(build_db())) as db:
        db.row_factory = sqlite3.Row
        reports = list(db.execute("SELECT * FROM reports"))
        runs = list(db.execute("SELECT timestamp_utc, timestamp_local FROM runs"))
    now = datetime.now(timezone.utc)
    latest = max(runs, key=lambda r: datetime.fromisoformat(r["timestamp_utc"]), default=None)
    reference = datetime.fromisoformat(latest["timestamp_utc"]) if latest else now
    reference_date = reference.astimezone(BERLIN).date()
    categories, districts = defaultdict(list), defaultdict(list)
    months = defaultdict(lambda: dict(created_count=0, resolved_count=0, open_still_count=0))
    dates = []
    for row in reports:
        categories[row["category"]].append(row)
        districts[row["district"] or "Unbekannt"].append(row)
        if created := row["created_date"]:
            dates.append(created)
            month = months[created[:7]]
            month["created_count"] += 1
            month["open_still_count"] += row["in_portal"] and row["status"] in ("open", "in_progress")
        if row["status"] == "resolved" and row["closed_at_local"]:
            months[row["closed_at_local"][:7]]["resolved_count"] += 1
    summary = dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(BERLIN).isoformat(),
                   run_count=len(runs), report_count=len(reports),
                   date_range=dict(min_created_date=min(dates, default=None), max_created_date=max(dates, default=None),
                                   last_run_local=latest["timestamp_local"] if latest else None),
                   overview=dict(metrics(reports, reference_date, "overview"),
                                 district_geo_resolved_count=sum(r["district_source"] == "geo" for r in reports)),
                   by_dezernat=grouped_responsibility(categories, reference_date, "dezernat"),
                   by_amt=grouped_responsibility(categories, reference_date, "amt"),
                   by_category={k: dict(metrics(v, reference_date, "category"), **CATEGORY_RESPONSIBILITY[k])
                                for k, v in sorted(categories.items())},
                   by_month=dict(sorted(months.items())),
                   by_district={k: metrics(v, reference_date, "district") for k, v in sorted(districts.items())})
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT_DIR) as stage:
        temp = Path(stage) / "kpi_summary.json"
        temp.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.chmod(0o644)
        temp.replace(OUT_DIR / temp.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="Maximale Meldungszahl (0: alle)")
    parser.add_argument("--details", choices=("changed", "all", "none"), default="changed")
    parser.add_argument("--max-details", type=int, default=150, help="Detailbudget (0: unbegrenzt)")
    parser.add_argument("--build-db", action="store_true")
    parser.add_argument("--export-kpi", action="store_true")
    args = parser.parse_args()
    if not (args.snapshot or args.build_db or args.export_kpi):
        parser.error("Mindestens eine Aktion angeben: --snapshot, --build-db oder --export-kpi")
    if args.dry_run and not args.snapshot:
        parser.error("--dry-run erfordert --snapshot")
    if args.max_details < 0:
        parser.error("--max-details muss mindestens 0 sein")
    if args.limit < 0:
        parser.error("--limit muss mindestens 0 sein")
    try:
        result = snapshot(args.limit, args.dry_run, args.details, args.max_details) if args.snapshot else 0
        if args.build_db or args.export_kpi:
            OUT_DIR.parent.mkdir(parents=True, exist_ok=True)
            with data_lock():
                finish_pending(OUT_DIR)
                if args.export_kpi:
                    export_kpi()
                else:
                    build_db()
        return result
    except (Barrier, ValueError, OSError, requests.RequestException) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
