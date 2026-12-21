#!/usr/bin/env python3
"""Liest öffentliche Terminvorschläge der Wissenschaftsstadt Darmstadt.

Einstieg: Digitales Rathaus → Online-Dienste. TEVIS liefert per GET auf
select2?md=… den Katalog und setzt anonyme Sitzungscookies. GET location
(mdt, select_cnc=1, cnc-<ID>=1) zeigt in derselben Sitzung den ersten
Vorschlag je Standort. Die Vorschau ist kein vollständiger Kalender.
Der Traukalender listet auf / die Trauorte und verlinkt auf
/de/Start-155.html?trauort=<ID>. Hier liegt die Terminauswahl hinter der
Eingabe von Personendaten. Der Abruf endet auf dieser Einstiegsseite.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, Comment

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "data" / "termine"
RATHAUS = "https://digitales-rathaus.darmstadt.de/"
TEVIS = "https://tevis.ekom21.de/stdar/"
TRAU = "https://standesamt.darmstadt.de/"
USER_AGENT = "darmstadt-kommunaldaten/1.0 (+https://github.com/FreDJ1996/darmstadt-kommunaldaten)"
BERLIN = ZoneInfo("Europe/Berlin")


STATUSES = ("ok", "no_slots", "error", "blocked", "maintenance")

# docs/magistrat-und-dezernate.md, Stand 08.07.2026
OFFICE_METADATA = {
    office: {"amt": amt, "dezernat": "Dezernat VI", "dezernent": "Paul Georg Wandrey (CDU)"}
    for office, amt in {
        "Meldewesen": "32 Bürger- und Ordnungsamt",
        "Zulassungsbehörde": "32 Bürger- und Ordnungsamt",
        "Sicherheitswesen und Bußgeld": "32 Bürger- und Ordnungsamt",
        "Fahrerlaubnisbehörde": "32 Bürger- und Ordnungsamt",
        "Standesamt": "34 Standesamt",
    }.items()
}
OFFICE_METADATA["Meldewesen"]["hinweis"] = (
    "Bezirksverwaltungen organisatorisch Dez. I, Fachaufgabe Einwohnerwesen Dez. VI"
)


class Maintenance(RuntimeError):
    """Das Terminportal meldet Wartungsarbeiten."""


class Barrier(RuntimeError):
    """Zugangssperre: gesamten Abruf sofort beenden."""


class Client:
    """Nur GET, keine automatischen Weiterleitungen oder Wiederholungen."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.last = 0.0

    def get(self, url: str, params: dict | None = None) -> BeautifulSoup:
        if not (url in {RATHAUS + "online-dienste", TEVIS, TEVIS + "location", TRAU}
                or re.fullmatch(re.escape(TEVIS) + r"select2\?md=\d+", url)
                or re.fullmatch(re.escape(TRAU) + r"de/Start-155\.html\?trauort=\d+", url)):
            raise ValueError(f"Unbekannter Leseendpunkt: {url}")
        time.sleep(max(0, self.last + 0.5 - time.monotonic()))
        try:
            r = self.session.get(url, params=params, timeout=25, allow_redirects=False)
        finally:
            self.last = time.monotonic()
        target = urljoin(r.url, r.headers.get("Location", ""))
        marker = re.search(
            r"captcha|cf-chl-|challenge-platform|verify you are human|access denied|"
            r"zu viele anfragen|unusual traffic|checking your browser|bot detection", r.text, re.I,
        )
        if r.status_code in {401, 403, 429} or marker or r.headers.get("cf-mitigated") == "challenge":
            reason = marker.group() if marker else f"HTTP {r.status_code}"
            raise Barrier(f"{r.url} — {reason}")
        if r.is_redirect:
            if re.search(r"maintenance|wartung", target, re.I):
                raise Maintenance(f"{r.url} → {target} — Wartungsmodus")
            if re.search(r"bundid|id\.bund\.de|login|anmeld", target, re.I):
                raise Barrier(f"{r.url} → {target} — Anmeldung")
            raise ValueError(f"{r.url} — unerwartete Weiterleitung auf {target}")
        r.raise_for_status()
        soup = BeautifulSoup(r.content, "lxml")
        if soup.select_one('input[type="password"]') or re.search(
            r"(?:mit (?:der )?BundID anmelden|Anmeldung (?:mit|über) (?:die )?BundID)",
            soup.get_text(" ", strip=True), re.I,
        ):
            raise Barrier(f"{r.url} — Anmeldung erforderlich")
        return soup


def concerns(page: BeautifulSoup) -> tuple[str, dict[str, str]]:
    form = page.select_one('form#cnc-select-form[action="location"][method="get" i]')
    if not form:
        raise ValueError("TEVIS-Anliegenauswahl fehlt")
    tenant = form.select_one('input[name="mdt"]')
    items = {}
    for item in form.select("input[data-tevis-cncid][data-tevis-cncname]"):
        cid = item["data-tevis-cncid"]
        if item.has_attr("disabled"):
            continue
        if not cid.isdecimal() or item.get("name") != f"cnc-{cid}":
            raise ValueError("Unerwartete TEVIS-Anliegenkennung")
        items[cid] = item["data-tevis-cncname"].strip()
    if not tenant or not tenant["value"].isdecimal() or not items:
        raise ValueError("Unvollständige TEVIS-Anliegenauswahl")
    return tenant["value"], items


def explicitly_empty(page: BeautifulSoup) -> bool:
    """Nur eine ausdrückliche Ausbuchungsmeldung im Ergebnisbereich zählt."""
    def visible(node):
        for tag in node.parents:
            if (tag.name in {"script", "style", "template", "noscript"} or tag.has_attr("hidden")
                    or tag.get("aria-hidden", "").lower() == "true"
                    or re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                                 tag.get("style", ""), re.I)):
                return False
        return True

    for result in page.select("main :is(#suggest_location_content, .suggest_location_panel, "
                              ".alert, [role=alert], [role=status])"):
        message = " ".join(str(node) for node in result.find_all(string=True)
                           if not isinstance(node, Comment) and visible(node))
        if re.fullmatch(r"(?:derzeit |aktuell |momentan )?keine (?:freien |verfügbaren )?Termine "
                        r"(?:verfügbar|frei|gefunden)[.!]?", " ".join(message.split()), re.I):
            return True
    return False


def locations(page: BeautifulSoup) -> list[dict]:
    """Liest Standortdaten und den optionalen ersten Vorschlag je Standort."""
    result = []
    for panel in page.select(".suggest_location_panel"):
        values = {}
        for label in panel.select("dt"):
            value = label.find_next_sibling("dd")
            if value:
                values[label.get_text(strip=True)] = value.get_text(" ", strip=True)
        lid = panel.select_one('input[name="loc"]')
        if not lid or not values.get("Name"):
            raise ValueError("Unvollständiger TEVIS-Standort")
        first = None
        if "Nächster Termin" in values:
            match = re.fullmatch(r"ab (\d{2}\.\d{2}\.\d{4}), \d{2}:\d{2} Uhr", values["Nächster Termin"])
            if not match:
                raise ValueError("Unbekanntes Format des Terminvorschlags")
            first = datetime.strptime(match[1], "%d.%m.%Y").date().isoformat()
        result.append(dict(id=lid["value"], name=values["Name"], address=values.get("Anschrift"), date=first))
    if not result and not explicitly_empty(page):
        raise ValueError("TEVIS-Standortvorschau fehlt")
    return result


def preview(client: Client, tenant: str, service: dict) -> BeautifulSoup:
    cid = service["service_id"]
    page = client.get(TEVIS + "location", {"mdt": tenant, "select_cnc": 1, f"cnc-{cid}": 1})
    selected = page.select_one("#info_box_cnc_list li")
    actual = selected.get_text(" ", strip=True) if selected else ""
    actual = re.sub(r"^1\s+(?:Mal\s+)?x\s+", "", actual)
    if actual.split() != service["service_name"].split():
        raise ValueError(f"{page.title.get_text(strip=True) if page.title else 'TEVIS'}: "
                         f"Anliegen {service['service_slug']} nicht bestätigt")
    return page


def discover(client: Client) -> list[dict]:
    """Ermittelt je Anliegen die tatsächlich angebotenen Standorte."""
    directory = RATHAUS + "online-dienste"
    page = client.get(directory)
    links = {a["href"] for a in page.select("a[href]")}
    if not any(url.startswith(TEVIS + "select2?md=") for url in links) or TRAU not in links:
        raise ValueError(f"Terminportale fehlen im Verzeichnis {directory}")
    services = []
    for button in client.get(TEVIS).select(".select_mdt_btn"):
        match = re.fullmatch(r"window\.location\.href='select2\?md=(\d+)'[;]?", button.get("onclick", ""))
        if not match:
            raise ValueError("Unbekannter TEVIS-Einstieg")
        unit = match[1]
        url = TEVIS + "select2?md=" + unit
        tenant, items = concerns(client.get(url))
        for cid, name in items.items():
            service = dict(service_slug=f"tevis-{unit}-{cid}", service_id=cid, office_id=unit,
                           office=button.get_text(" ", strip=True), service_name=name,
                           portal_type="tevis", url=url, source_url=directory)
            entries = locations(preview(client, tenant, service))
            service["locations"] = [{k: v for k, v in entry.items() if k != "date"} for entry in entries]
            services.append(service)
    if not services:
        raise ValueError("Keine TEVIS-Funktionseinheiten gefunden")
    venues = client.get(TRAU).select(".trauort")
    if not venues:
        raise ValueError("Traukalender enthält keine Trauorte")
    for venue in venues:
        link = venue.select_one('a[href*="?trauort="]')
        name = venue.select_one(".trauort-name")
        match = link and re.fullmatch(re.escape(TRAU) + r"de/Start-155\.html\?trauort=(\d+)", link["href"])
        if not name or not match:
            raise ValueError("Unbekannter Trauort")
        lid = match[1]
        services.append(dict(service_slug=f"traukalender-{lid}", service_id=lid, office_id="standesamt",
                             office="Standesamt", service_name="Eheschließung", portal_type="traukalender",
                             locations=[dict(id=lid, name=name.get_text(" ", strip=True))],
                             url=link["href"], source_url=directory))
    return services


def empty_row(service: dict, run_id: str) -> dict:
    now = datetime.now(timezone.utc)
    row = {key: service[key] for key in ("service_slug", "office", "service_name")}
    row.update(timestamp_utc=now.isoformat(), timestamp_local=now.astimezone(BERLIN).isoformat(),
               run_id=run_id, location=None, status="error", next_available_date=None,
               days_until_next=None, slots_next_7d=None, slots_next_14d=None,
               slots_next_30d=None, available_dates=[])
    return row


def measure(client: Client, service: dict, row: dict) -> None:
    """Ergänzt den Datensatz um die öffentlich sichtbaren Vorschläge."""
    if service["portal_type"] == "traukalender":
        row["location"] = service["locations"][0]["name"]
        page = client.get(service["url"])
        steps = page.get_text(" ", strip=True)
        if re.search(r"2\s+Personendaten\s+3\s+Termine", steps):
            row.update(status="blocked", error_message=f"{service['url']} — Personendaten vor Terminauswahl erforderlich")
            return
        raise ValueError("Traukalender-Einstieg hat sich geändert")
    tenant, items = concerns(client.get(service["url"]))
    if items.get(service["service_id"]) != service["service_name"]:
        raise ValueError("Anliegen geändert oder entfallen, Katalog neu ermitteln")
    page = preview(client, tenant, service)
    entries = locations(page)
    dates = sorted({entry["date"] for entry in entries if entry["date"]})
    row["location"] = ", ".join(entry["name"] for entry in entries if not dates or entry["date"] == dates[0]) or None
    if dates:
        days = (datetime.fromisoformat(dates[0]).date() - datetime.fromisoformat(row["timestamp_local"]).date()).days
        if days < 0:
            raise ValueError("TEVIS meldet einen vergangenen Termin")
        row.update(status="ok", next_available_date=dates[0], days_until_next=days,
                   available_dates=[dict(date=d, slots=None) for d in dates],
                   raw_note="Erster Vorschlag je Standort. Standortfeld bezieht sich auf das früheste Datum.")
    else:
        if explicitly_empty(page):
            row.update(status="no_slots", raw_note="Portal meldet ausdrücklich keine Termine.")
        else:
            row["error_message"] = "Standortvorschau ohne Datum und ohne ausdrückliche Ausbuchungsmeldung."


def snapshot(client: Client, services: list[dict], dry_run: bool) -> int:
    run_id = str(uuid4())
    if not dry_run:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
    failed = False
    for service in services:
        row = empty_row(service, run_id)
        stop = False
        try:
            measure(client, service, row)
        except Maintenance as exc:
            row.update(status="maintenance", error_message=str(exc))
        except (Barrier, ValueError, requests.RequestException) as exc:
            stop = isinstance(exc, Barrier)
            row.update(status="blocked" if stop else "error", error_message=str(exc))
        line = json.dumps(row, ensure_ascii=False)
        if dry_run:
            print(line)
        else:
            with (OUT_DIR / "snapshots.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        if stop:
            print(row["error_message"], file=sys.stderr)
            return 2
        failed |= row["status"] == "error"
    return 3 if failed else 0


def build_db() -> None:
    """Baut die lokale Termin-Datenbank aus Katalog und Messreihen neu auf."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((OUT_DIR / "services.json").read_text(encoding="utf-8"))
    source = OUT_DIR / "snapshots.jsonl"
    rows = []
    if source.exists():
        with source.open(encoding="utf-8") as handle:
            seen = set()
            for number, line in enumerate(handle, 1):
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("JSON-Objekt erwartet")
                    for field in ("run_id", "service_slug", "timestamp_utc", "status"):
                        if not isinstance(row.get(field), str) or not row[field].strip():
                            raise ValueError(f"{field} fehlt oder ist leer")
                    if row["status"] == "error" and re.search(
                        r"maintenance\.html|maintenance|wartung", str(row.get("error_message") or ""), re.I
                    ):
                        row["status"] = "maintenance"
                    if row["status"] not in STATUSES:
                        raise ValueError(f"Unbekannter Status {row['status']!r}")
                    timestamp = datetime.fromisoformat(row["timestamp_utc"])
                    if timestamp.tzinfo is None:
                        raise ValueError("timestamp_utc ohne Zeitzone")
                    row["timestamp_utc"] = timestamp.astimezone(timezone.utc).isoformat()
                    row["timestamp_local"] = timestamp.astimezone(BERLIN).isoformat()
                    key = (row["run_id"], row["service_slug"])
                    if key in seen:
                        raise ValueError(f"Doppeltes Paar (run_id, service_slug): {key!r}")
                    seen.add(key)
                    rows.append(row)
                except ValueError as exc:
                    raise ValueError(f"{source}:{number}: {exc}") from exc
    target = REPO_ROOT / "data" / "termine.sqlite"
    with NamedTemporaryFile(dir=target.parent, suffix=".sqlite", delete=False) as handle:
        temp = Path(handle.name)
    try:
        with sqlite3.connect(temp) as conn:
            conn.executescript("""CREATE TABLE services(service_slug TEXT PRIMARY KEY, service_id TEXT, office_id TEXT, office TEXT, service_name TEXT, portal_type TEXT, url TEXT, locations_json TEXT);
            CREATE TABLE runs(run_id TEXT PRIMARY KEY, started_at_utc TEXT, started_at_local TEXT, total_services INTEGER, ok_count INTEGER, no_slots_count INTEGER, error_count INTEGER, blocked_count INTEGER, maintenance_count INTEGER DEFAULT 0);
            CREATE TABLE snapshots(id INTEGER PRIMARY KEY, run_id TEXT, service_slug TEXT, office TEXT, service_name TEXT, timestamp_utc TEXT, timestamp_local TEXT, local_date TEXT, local_hour INTEGER, location TEXT, status TEXT, next_available_date TEXT, days_until_next REAL, slots_next_7d INTEGER, slots_next_14d INTEGER, slots_next_30d INTEGER, available_dates_json TEXT, raw_note TEXT, error_message TEXT);
            CREATE INDEX snapshots_service_time ON snapshots(service_slug,timestamp_utc); CREATE INDEX snapshots_office ON snapshots(office); CREATE INDEX snapshots_status ON snapshots(status); CREATE INDEX snapshots_hour ON snapshots(local_hour);""")
            conn.executemany("INSERT INTO services VALUES(?,?,?,?,?,?,?,?)", [(s["service_slug"], s.get("service_id"), s.get("office_id"), s.get("office"), s.get("service_name"), s.get("portal_type"), s.get("url"), json.dumps(s.get("locations", []), ensure_ascii=False)) for s in catalog])
            groups = {}
            for r in rows:
                groups.setdefault(r["run_id"], []).append(r)
                local = datetime.fromisoformat(r["timestamp_local"])
                conn.execute("INSERT INTO snapshots(run_id,service_slug,office,service_name,timestamp_utc,timestamp_local,local_date,local_hour,location,status,next_available_date,days_until_next,slots_next_7d,slots_next_14d,slots_next_30d,available_dates_json,raw_note,error_message) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (r.get("run_id"), r.get("service_slug"), r.get("office"), r.get("service_name"), r.get("timestamp_utc"), r.get("timestamp_local"), local.date().isoformat(), local.hour, r.get("location"), r.get("status"), r.get("next_available_date"), r.get("days_until_next"), r.get("slots_next_7d"), r.get("slots_next_14d"), r.get("slots_next_30d"), json.dumps(r.get("available_dates", []), ensure_ascii=False), r.get("raw_note"), r.get("error_message")))
            for run_id, items in groups.items():
                first = min(items, key=lambda row: row["timestamp_utc"])
                counts = {status: sum(x.get("status") == status for x in items) for status in STATUSES}
                conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)", (run_id, first.get("timestamp_utc"), first.get("timestamp_local"), len(items), counts["ok"], counts["no_slots"], counts["error"], counts["blocked"], counts["maintenance"]))
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def export_kpi() -> None:
    """Exportiert Kennzahlen aus der lokalen Termin-Datenbank."""
    db = REPO_ROOT / "data" / "termine.sqlite"
    build_db()
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM snapshots ORDER BY timestamp_utc, id")]
        catalog = dict(conn.execute("SELECT service_slug, office FROM services ORDER BY service_slug"))

    def metrics(items):
        counts = {f"{status}_count": sum(r["status"] == status for r in items)
                  for status in STATUSES}
        available = counts["ok_count"] + counts["no_slots_count"]
        values = [r["days_until_next"] for r in items
                  if r["status"] == "ok" and r["days_until_next"] is not None]
        return {
            **counts, "measurements": len(items),
            "zero_slots_rate": counts["no_slots_count"] / available if available else None,
            "median_days_until_next": statistics.median(values) if values else None,
            "p90_days_until_next": percentile(values, .9),
        }

    def latest_waits(items):
        summary = metrics(items)
        return {f"latest_{key}": summary[key] for key in ("median_days_until_next", "p90_days_until_next")}

    service_history = defaultdict(list)
    office_history = defaultdict(list)
    hour_history = defaultdict(list)
    runs_by_id = defaultdict(list)
    for row in rows:
        service_history[row["service_slug"]].append(row)
        office_history[row["office"]].append(row)
        hour_history[row["local_hour"]].append(row)
        runs_by_id[row["run_id"]].append(row)

    ordered_runs = sorted(runs_by_id.values(), key=lambda items: min(r["timestamp_utc"] for r in items))
    latest_run = ordered_runs[-1] if ordered_runs else []
    valid_runs = [items for items in ordered_runs if any(r["status"] in ("ok", "no_slots") for r in items)]
    last_valid_run = valid_runs[-1] if valid_runs else []
    last_valid_by_office = defaultdict(list)
    for run_items in ordered_runs:
        per_off = defaultdict(list)
        for r in run_items:
            off = catalog.get(r["service_slug"], r["office"])
            if off:
                per_off[off].append(r)
        for off, items in per_off.items():
            if any(r["status"] in ("ok", "no_slots") for r in items):
                last_valid_by_office[off] = items

    latest_by_office = defaultdict(list)
    by_service = {}
    measurable_slugs = set()
    fields = ("next_available_date", "days_until_next", "location", "timestamp_local",
              "slots_next_7d", "slots_next_14d", "slots_next_30d")
    for slug, office in catalog.items():
        history = service_history[slug]
        latest = history[-1] if history else {}
        if latest:
            latest_by_office[office].append(latest)
        if any(r["status"] in ("ok", "no_slots") for r in history):
            measurable_slugs.add(slug)
        by_service[slug] = {**metrics(history), "status": latest.get("status", "unmeasured"),
                            **{key: latest.get(key) for key in fields}}

    historical = metrics(rows)
    valid_metrics = metrics(last_valid_run)
    overview = {key: value for key, value in historical.items()
                if key.endswith("_count") or key == "zero_slots_rate"}
    overview.update(latest_waits([r for group in latest_by_office.values() for r in group]))
    for key in ("median_days_until_next", "p90_days_until_next"):
        overview[f"all_ok_{key}"] = historical[key]
        overview[f"last_valid_{key}"] = valid_metrics[key]
    overview.update(
        latest_run_ok_count=sum(r["status"] == "ok" for r in latest_run),
        latest_run_has_valid_data=any(r["status"] in ("ok", "no_slots") for r in latest_run),
        last_valid_run_local=max((r["timestamp_local"] for r in last_valid_run), default=None),
        measurable_service_count=len(measurable_slugs),
    )
    by_office = {}
    for office in dict.fromkeys([*catalog.values(), *office_history]):
        valid_off = metrics(last_valid_by_office[office])
        by_office[office] = {
            **OFFICE_METADATA.get(office, {}),
            **metrics(office_history[office]),
            **latest_waits(latest_by_office[office]),
            "last_valid_median_days_until_next": valid_off["median_days_until_next"],
            "last_valid_p90_days_until_next": valid_off["p90_days_until_next"],
            "measurable_service_count": sum(1 for slug, off in catalog.items() if off == office and slug in measurable_slugs),
        }
    hourly = {}
    for hour in range(24):
        summary = metrics(hour_history[hour])
        hourly[str(hour)] = {key: summary[key] for key in
                             ("measurements", "ok_count", "no_slots_count", "zero_slots_rate",
                              "median_days_until_next")}
    now = datetime.now(timezone.utc)
    output = {
        "generated_at_utc": now.isoformat(), "generated_at_local": now.astimezone(BERLIN).isoformat(),
        "snapshot_count": len(rows), "run_count": len({r["run_id"] for r in rows}),
        "date_range": {"min_timestamp_local": rows[0]["timestamp_local"] if rows else None,
                       "max_timestamp_local": rows[-1]["timestamp_local"] if rows else None},
        "overview": overview, "by_office": by_office, "by_service": by_service, "hourly_profile": hourly,
    }
    write_json(OUT_DIR / "kpi_summary.json", output)


def write_json(path: Path, data) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.chmod(temp, 0o644)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discover", action="store_true", help="Anliegen und Standorte ermitteln.")
    parser.add_argument("--snapshot", action="store_true", help="Aktuelle Terminvorschläge abrufen.")
    parser.add_argument("--build-db", action="store_true", help="Lokale Termin-Datenbank neu aufbauen.")
    parser.add_argument("--export-kpi", action="store_true", help="Kennzahlen als JSON exportieren.")
    parser.add_argument("--services", help="Kommagetrennte Auswahl von Service-Slugs.")
    parser.add_argument("--dry-run", action="store_true", help="Ergebnis auf stdout ausgeben.")
    args = parser.parse_args()
    catalog = OUT_DIR / "services.json"
    try:
        if args.discover:
            if args.snapshot or args.build_db or args.export_kpi or args.services:
                parser.error("--discover ist mit --snapshot, --build-db, --export-kpi und --services nicht kombinierbar")
            client = Client()
            data = discover(client)
            if args.dry_run:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                write_json(catalog, data)
            client.session.close()
            return 0
        if args.services and not args.snapshot:
            parser.error("--services erfordert --snapshot")
        if args.dry_run and not args.snapshot and not args.discover:
            parser.error("--dry-run erfordert --snapshot oder --discover")
        result = 0
        if args.snapshot:
            services = json.loads(catalog.read_text(encoding="utf-8"))
            if args.services is not None:
                wanted = {slug.strip() for slug in args.services.split(",")}
                missing = wanted - {s["service_slug"] for s in services}
                if missing:
                    parser.error(f"Unbekannte Slugs: {', '.join(sorted(missing))}")
                services = [s for s in services if s["service_slug"] in wanted]
            client = Client()
            try:
                result = snapshot(client, services, args.dry_run)
            finally:
                client.session.close()
        if args.export_kpi:
            export_kpi()
        elif args.build_db:
            build_db()
        if not (args.snapshot or args.build_db or args.export_kpi):
            parser.error("Mindestens eine Aktion angeben: --discover, --snapshot, --build-db oder --export-kpi")
        return result
    except (OSError, ValueError, Barrier, Maintenance, requests.RequestException) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
