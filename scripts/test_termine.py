#!/usr/bin/env python3
"""Offline-Tests für scripts/sync_termine.py; verwendet ausschließlich Fixtures und Temp-Verzeichnisse."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

if __package__:
    from . import sync_termine as st
else:
    import sync_termine as st

FIXTURES = Path(__file__).parent / "fixtures" / "termine"


def fixture(name: str) -> BeautifulSoup:
    return BeautifulSoup((FIXTURES / name).read_text(encoding="utf-8"), "lxml")


class ParseTests(unittest.TestCase):
    def test_concerns(self):
        tenant, items = st.concerns(fixture("tevis_anliegen.html"))
        self.assertEqual(tenant, "106")
        self.assertEqual(items["2211"], "Klärung Meldeangelegenheit")
        self.assertIn("2216", items)

    def test_multiple_locations_and_earliest_date(self):
        entries = st.locations(fixture("tevis_mehrere_standorte.html"))
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[0]["date"], "2026-12-15")
        dated = sorted(e["date"] for e in entries if e["date"])
        self.assertEqual(dated[0], "2026-12-15")
        self.assertIsNone(entries[-1]["date"])

    def test_measure_multiple_locations(self):
        page = fixture("tevis_mehrere_standorte.html")
        self.assertFalse(st.explicitly_empty(page))
        client = Mock()
        client.get.return_value = fixture("tevis_anliegen.html")
        service = self.service()
        row = dict(st.empty_row(service, "run"), timestamp_local="2026-12-14T08:00:00+01:00")
        with patch.object(st, "preview", return_value=page):
            st.measure(client, service, row)
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["next_available_date"], "2026-12-15")
        self.assertEqual(row["days_until_next"], 1)
        self.assertEqual(row["location"], "Bezirksverwaltung Wixhausen, "
                         "Bürger- und Ordnungsamt (Luisencenter), Bezirksverwaltung Arheilgen")

    def test_only_visible_unconditional_results_are_empty(self):
        msg = "Keine Termine verfügbar."
        for html in (
            f"<main><p>{msg}</p></main>",
            f"<div role='status'>{msg}</div>",
            "<main><div role='alert'>Wenn keine Termine verfügbar sind, versuchen Sie es später.</div></main>",
            "<main><div role='status'>Falls keine Termine verfügbar sind ...</div></main>",
            f"<main hidden><div role='alert'>{msg}</div></main>",
            f"<main><div role='alert' style='display: none'>{msg}</div></main>",
            f"<main><div role='alert'><span aria-hidden='true'>{msg}</span></div></main>",
        ):
            with self.subTest(html=html):
                self.assertFalse(st.explicitly_empty(BeautifulSoup(html, "lxml")))

    def test_missing_date_is_not_no_slots_without_explicit_message(self):
        page = fixture("tevis_ohne_datum.html")
        self.assertFalse(st.explicitly_empty(page))
        self.assertIsNone(st.locations(page)[0]["date"])

    def test_explicit_empty_is_no_slots(self):
        page = BeautifulSoup("<main><ul id='info_box_cnc_list'><li>Klärung Meldeangelegenheit</li></ul><div role='status'>Derzeit keine freien Termine verfügbar.</div></main>", "lxml")
        self.assertTrue(st.explicitly_empty(page))
        service = self.service()
        class FakeClient:
            def get(self, url, params=None):
                if url == service["url"]:
                    return fixture("tevis_anliegen.html")
                return page
        row = st.empty_row(service, "run")
        st.measure(FakeClient(), service, row)
        self.assertEqual(row["status"], "no_slots")

    @staticmethod
    def service():
        return {"service_slug":"test", "service_id":"2211", "office":"Bürgeramt", "service_name":"Klärung Meldeangelegenheit", "portal_type":"tevis", "url":st.TEVIS+"select2?md=106", "locations":[]}


class BarrierTests(unittest.TestCase):
    def test_captcha_429_and_bundid_are_barriers(self):
        class Response:
            url = st.TEVIS
            def __init__(self, status, text="", headers=None):
                self.status_code=status; self.text=text; self.content=text.encode(); self.headers=headers or {}; self.is_redirect=status in {301,302,303,307,308}
            def raise_for_status(self):
                if self.status_code >= 400: raise requests.HTTPError()
        cases = [Response(200, "captcha challenge"), Response(429, ""),
                 Response(302, "", {"Location":"https://id.bund.de/login"})]
        for response in cases:
            client = st.Client()
            client.session.get = lambda *a, _r=response, **kw: _r
            with patch.object(st.time, "sleep"):
                with self.assertRaises(st.Barrier): client.get(st.TEVIS)

    def test_snapshot_stops_after_barrier_and_returns_2(self):
        services = [ParseTests.service(), dict(ParseTests.service(), service_slug="second")]
        class FakeClient:
            calls=0
            def get(self, *a, **k):
                self.calls += 1
                raise st.Barrier("CAPTCHA")
        client=FakeClient()
        with tempfile.TemporaryDirectory() as tmp, patch.object(st, "OUT_DIR", Path(tmp)):
            self.assertEqual(st.snapshot(client, services, False), 2)
            self.assertEqual(client.calls, 1)
            rows=[json.loads(line) for line in (Path(tmp)/"snapshots.jsonl").read_text().splitlines()]
            self.assertEqual(rows[0]["status"], "blocked")
            self.assertEqual(len(rows), 1)

    def test_standamt_personal_data_gate_is_blocked(self):
        service={"service_slug":"traukalender-2", "service_id":"2", "office":"Standesamt", "service_name":"Eheschließung", "portal_type":"traukalender", "url":st.TRAU+"de/Start-155.html?trauort=2", "locations":[{"name":"Trauort"}]}
        class Client:
            def get(self, *a, **k): return BeautifulSoup("<main>1 Trauort 2 Personendaten 3 Termine</main>","lxml")
        row=st.empty_row(service,"r"); st.measure(Client(),service,row)
        self.assertEqual(row["status"],"blocked")


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / "data" / "termine"
        self.out.mkdir(parents=True)
        for key, value in (("REPO_ROOT", root), ("OUT_DIR", self.out)):
            override = patch.object(st, key, value)
            override.start()
            self.addCleanup(override.stop)
        self.catalog = self.out / "services.json"
        self.catalog.write_text(json.dumps([{"service_slug": "svc", "office": "Amt"}]))
        self.source = self.out / "snapshots.jsonl"

    def append(self, row):
        with self.source.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def export(self):
        with patch.object(sys, "argv", ["sync_termine.py", "--export-kpi"]):
            self.assertEqual(st.main(), 0)
        return json.loads((self.out / "kpi_summary.json").read_text())

    def test_maintenance_redirect(self):
        client = st.Client()
        service = ParseTests.service()
        response = requests.Response()
        response.url = service["url"]
        response.status_code = 302
        response.headers["Location"] = "/maintenance.html"
        response._content = b""
        with patch.object(client.session, "get", return_value=response), patch.object(st.time, "sleep"):
            with self.assertRaisesRegex(st.Maintenance, "Wartungsmodus") as caught:
                client.get(service["url"])
            self.assertEqual(st.snapshot(client, [service], False), 0)
        row = json.loads(self.source.read_text())
        self.assertEqual(row["status"], "maintenance")
        self.assertEqual(row["error_message"], str(caught.exception))

    def test_historical_maintenance(self):
        self.append(dict(self.row("error", "2026-12-14T08:00:00+01:00", None),
                         error_message="Weiterleitung auf /maintenance.html"))
        original = self.source.read_bytes()
        data = self.export()
        self.assertEqual(self.source.read_bytes(), original)
        with sqlite3.connect(self.out.parent / "termine.sqlite") as conn:
            self.assertEqual(conn.execute("SELECT status FROM snapshots").fetchall(), [("maintenance",)])
            self.assertEqual(conn.execute("SELECT maintenance_count, error_count FROM runs").fetchall(), [(1, 0)])
        for group in (data["overview"], data["by_office"]["Amt"], data["by_service"]["svc"]):
            self.assertEqual(group["maintenance_count"], 1)
            self.assertEqual(group["error_count"], 0)

    def test_office_metadata(self):
        self.catalog.write_text(json.dumps([
            {"service_slug": "m", "office": "Meldewesen"},
            {"service_slug": "s", "office": "Standesamt"},
        ]))
        offices = self.export()["by_office"]
        for office, amt in (("Meldewesen", "32 Bürger- und Ordnungsamt"), ("Standesamt", "34 Standesamt")):
            self.assertEqual(offices[office]["amt"], amt)
            self.assertEqual(offices[office]["dezernat"], "Dezernat VI")
            self.assertEqual(offices[office]["dezernent"], "Paul Georg Wandrey (CDU)")
        self.assertEqual(offices["Meldewesen"]["hinweis"],
                         "Bezirksverwaltungen organisatorisch Dez. I, Fachaufgabe Einwohnerwesen Dez. VI")
        self.assertNotIn("hinweis", offices["Standesamt"])

    def test_snapshot_appender_and_partial_exit(self):
        service = ParseTests.service()
        for status, expected in (("ok", 0), ("no_slots", 0), ("blocked", 0), ("error", 3)):
            with patch.object(st, "measure", side_effect=lambda c, s, r: r.update(status=status)):
                self.assertEqual(st.snapshot(Mock(), [service], False), expected)
        rows = [json.loads(line) for line in self.source.read_text().splitlines()]
        self.assertEqual([r["status"] for r in rows], ["ok", "no_slots", "blocked", "error"])

    def test_full_pipeline_and_empty_input(self):
        for hour, status, days in ((8, "ok", 2), (9, "ok", 8), (10, "no_slots", None),
                                   (11, "error", None), (12, "blocked", None)):
            self.append(self.row(status, f"2026-12-14T{hour:02}:00:00+01:00", days))
        data = self.export()
        with sqlite3.connect(self.out.parent / "termine.sqlite") as conn:
            names = {x[0] for x in conn.execute("SELECT name FROM sqlite_master")}
            self.assertTrue({"services", "runs", "snapshots", "snapshots_service_time",
                             "snapshots_office", "snapshots_status", "snapshots_hour"} <= names)
        self.assertEqual(data["overview"]["zero_slots_rate"], 1/3)
        self.assertEqual(data["overview"]["all_ok_median_days_until_next"], 5)
        self.assertEqual(data["overview"]["all_ok_p90_days_until_next"], 8)
        self.assertEqual(data["by_office"]["Amt"]["error_count"], 1)
        self.assertEqual(len(data["hourly_profile"]), 24)
        self.assertEqual(data["hourly_profile"]["8"]["measurements"], 1)
        self.source.unlink()
        empty = self.export()
        self.assertEqual(empty["snapshot_count"], 0)
        self.assertIsNone(empty["overview"]["zero_slots_rate"])

    def test_append_then_export_slot_counts(self):
        st.build_db()
        fields = ("slots_next_7d", "slots_next_14d", "slots_next_30d")
        for day, value in enumerate((None, 0, 3), 1):
            row = self.row("ok", f"2026-12-0{day}T08:00:00+01:00", 1)
            row.update(dict.fromkeys(fields, value))
            self.append(row)
            data = self.export()
            self.assertEqual(data["snapshot_count"], day)
            for field in fields:
                self.assertEqual(data["by_service"]["svc"][field], value)

    def test_catalog_changes_and_fall_clock_change(self):
        early = self.row("ok", "2026-10-25T02:50:00+02:00", 90)
        late = self.row("ok", "2026-10-25T02:10:00+01:00", 2)
        self.append(dict(late, timestamp_local="ignored"))
        self.append(dict(early, service_slug="retired"))
        st.build_db()
        self.catalog.write_text(json.dumps([{"service_slug": "new", "office": "New"},
                                            {"service_slug": "svc", "office": "Moved"}]))
        data = self.export()
        self.assertEqual(set(data["by_service"]), {"new", "svc"})
        new = data["by_service"]["new"]
        self.assertEqual(new["status"], "unmeasured")
        self.assertIsNone(new["zero_slots_rate"])
        self.assertIsNone(new["days_until_next"])
        self.assertEqual(data["by_office"]["Amt"]["measurements"], 2)
        self.assertIsNone(data["by_office"]["Amt"]["latest_p90_days_until_next"])
        self.assertEqual(data["by_office"]["Moved"]["latest_p90_days_until_next"], 2)
        self.assertEqual(data["overview"]["all_ok_p90_days_until_next"], 90)
        self.assertEqual(data["overview"]["latest_p90_days_until_next"], 2)
        self.assertEqual(data["hourly_profile"]["2"]["measurements"], 2)
        self.assertEqual(data["date_range"], {"min_timestamp_local": early["timestamp_local"],
                                              "max_timestamp_local": late["timestamp_local"]})

    def test_invalid_input_reports_physical_line(self):
        row = self.row("ok", "2026-12-14T08:00:00+01:00", 2)
        for invalid, detail in [("{", ".*"), (json.dumps(row), "Doppeltes Paar")] + [
            (json.dumps({k: v for k, v in row.items() if k != field}), field)
            for field in ("run_id", "service_slug", "timestamp_utc", "status")
        ]:
            with self.subTest(detail=detail):
                self.source.write_text(json.dumps(row) + "\n" + invalid + "\n")
                with self.assertRaisesRegex(ValueError, rf"snapshots\.jsonl:2: .*{detail}"):
                    st.build_db()

    def test_catalog_required_even_with_existing_db(self):
        st.build_db()
        self.catalog.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "services.json"):
            st.export_kpi()

    def test_last_valid_run_fallback_on_maintenance_run(self):
        self.catalog.write_text(json.dumps([
            {"service_slug": "svc-ok", "office": "Meldewesen"},
            {"service_slug": "svc-err", "office": "Fahrerlaubnis"},
        ]))
        self.append(dict(self.row("ok", "2026-12-17T14:00:00+01:00", 4),
                         run_id="r-valid", service_slug="svc-ok", office="Meldewesen"))
        self.append(dict(self.row("error", "2026-12-17T14:00:00+01:00", None),
                         run_id="r-valid", service_slug="svc-err", office="Fahrerlaubnis"))
        self.append(dict(self.row("error", "2026-12-18T13:00:00+01:00", None),
                         run_id="r-maint", service_slug="svc-ok", office="Meldewesen"))
        self.append(dict(self.row("error", "2026-12-18T13:00:00+01:00", None),
                         run_id="r-maint", service_slug="svc-err", office="Fahrerlaubnis"))
        data = self.export()
        o = data["overview"]
        self.assertIs(o["latest_run_has_valid_data"], False)
        self.assertEqual(o["latest_run_ok_count"], 0)
        self.assertEqual(o["last_valid_run_local"], "2026-12-17T14:00:00+01:00")
        self.assertEqual(o["last_valid_median_days_until_next"], 4)
        self.assertEqual(o["last_valid_p90_days_until_next"], 4)
        self.assertEqual(o["measurable_service_count"], 1)
        self.assertIsNone(o["latest_median_days_until_next"])
        self.assertEqual(data["by_office"]["Meldewesen"]["last_valid_median_days_until_next"], 4)
        self.assertEqual(data["by_office"]["Meldewesen"]["measurable_service_count"], 1)
        self.assertEqual(data["by_office"]["Fahrerlaubnis"]["measurable_service_count"], 0)

    @staticmethod
    def row(status, local, days):
        dt = datetime.fromisoformat(local)
        return {"run_id": "r-" + local, "service_slug": "svc", "office": "Amt",
                "timestamp_utc": dt.astimezone(timezone.utc).isoformat(), "timestamp_local": local,
                "status": status, "days_until_next": days}


if __name__ == "__main__":
    unittest.main(verbosity=2)
