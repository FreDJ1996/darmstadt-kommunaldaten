#!/usr/bin/env python3
"""Offline-Tests für den öffentlichen Mängelmelder."""
from __future__ import annotations

from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import sqlite3
import sys
import tempfile
import unittest
from uuid import uuid4
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

import sync_maengelmelder as sm

FIXTURES = Path(__file__).parent / "fixtures" / "maengelmelder"
NOW = "2026-12-14T12:00:00+00:00"


def run_record(count=3):
    return dict(run_id=str(uuid4()), timestamp_utc=NOW, timestamp_local=NOW,
                total_reports=count, portal_total=count, errors=0, new_reports=0,
                status_changes=0, partial_limit=False)


def page(name):
    return BeautifulSoup((FIXTURES / name).read_text(encoding="utf-8"), "lxml")


GEOJSON = sm.OUT_DIR / "stadtteile.geojson"


class DistrictTests(unittest.TestCase):
    def test_real_districts(self):
        self.assertEqual(sm.wgs84_to_utm32n(0, 9), (500000, 0))
        self.assertEqual(sm.resolve_district(49.8728, 8.6512), "Mitte")
        self.assertEqual(sm.resolve_district(49.913, 8.659), "Arheilgen")
        self.assertIsNone(sm.resolve_district(50.11, 8.68))
        self.assertIsNone(sm.resolve_district(float("nan"), 8.65))
        self.assertIsNone(sm.resolve_district(49.8728, 8.6512, FIXTURES / "missing.geojson"))

    def test_hole(self):
        rings = [[[0, 0], [5, 0], [5, 5], [0, 5]], [[1, 1], [3, 1], [3, 3], [1, 3]]]
        self.assertTrue(sm.point_in_polygon(4, 4, rings))
        self.assertFalse(sm.point_in_polygon(2, 2, rings))
        self.assertFalse(sm.point_in_polygon(-1, 2, rings))

    def test_responsibilities(self):
        self.assertEqual(len(sm.CATEGORIES), 20)
        self.assertEqual(set(sm.CATEGORY_RESPONSIBILITY), sm.CATEGORIES)
        for category, info in sm.CATEGORY_RESPONSIBILITY.items():
            self.assertEqual(set(info), {"dezernat", "dezernent", "amt", "zuordnung_status"})
            self.assertEqual(info["zuordnung_status"],
                             "querschnitt" if info["dezernat"] == "Querschnitt" else "eindeutig", category)


class ParseTests(unittest.TestCase):
    def test_tiles_are_normalized_without_details(self):
        rows, total, errors = sm.fetch(self.client(), 0, NOW, details="none")
        self.assertEqual((total, errors), (3, 0))
        self.assertEqual(rows["1"]["status"], "in_progress")
        self.assertEqual(rows["2"]["status"], "open")
        self.assertEqual(rows["16"]["district"], "Bessungen")
        self.assertEqual(rows["1"]["title"], "Schrottfahrräder")
        self.assertFalse(rows["1"]["details_fetched"])
        self.assertIsNone(rows["1"]["lat"])

    def test_details_timestamps_coordinates_and_privacy(self):
        row = sm.with_details(sm.tile_record(page("list.html").select_one("#message1"), "1", NOW), page("in_progress.html"))
        self.assertEqual((row["lat"], row["lon"]), (49.87, 8.65))
        self.assertEqual(row["created_at_local"], "2026-12-14T09:30:00+01:00")
        self.assertEqual(row["updated_at_utc"], "2026-12-14T10:51:00+00:00")
        self.assertIsNone(row["closed_at_utc"])
        self.assertFalse(any("reporter" in key.lower() or "name" in key.lower() or "email" in key.lower() for key in row))

    def test_resolved_closed_time_and_ambiguous_dst(self):
        row = sm.with_details(sm.tile_record(page("list.html").select_one("#message16"), "16", NOW), page("resolved.html"))
        self.assertEqual(row["closed_at_local"], "2026-12-14T13:57:00+01:00")
        self.assertEqual(row["created_at_utc"], "2026-12-12T09:20:00+00:00")
        ambiguous = BeautifulSoup((FIXTURES / "resolved.html").read_text().replace("14.12.2026 um 13:57", "25.10.2026 um 02:30"), "lxml")
        dst = sm.with_details(sm.tile_record(page("list.html").select_one("#message16"), "16", NOW), ambiguous)
        self.assertIsNone(dst["updated_at_utc"])

    @staticmethod
    def client(previous=None, detail_pages=None):
        class Fake:
            calls = []
            def get(self, url, params=None):
                self.calls.append(url)
                if url == sm.BASE: return BeautifulSoup('<div data-ajaxuri="/bms/list.ajax"></div>', "lxml")
                if url == sm.BASE + "/list.ajax": return page("list.html")
                if detail_pages and url.rsplit("/", 1)[-1] in detail_pages: return page(detail_pages[url.rsplit("/", 1)[-1]])
                return page("in_progress.html")
        return Fake()


class FetchTests(unittest.TestCase):
    def test_changed_reuses_cached_details(self):
        old = {rid: dict(sm.tile_record(t, rid, "old"), details_fetched=True, lat=1.0)
               for rid, t in (("1", page("list.html").select_one("#message1")),)}
        c = ParseTests.client()
        sm.fetch(c, 0, NOW, old, "changed", 0)
        self.assertNotIn(sm.BASE + "/1", c.calls)

    def test_list_refresh_preserves_verified_fields_across_modes(self):
        tile = page("list.html").select_one("#message16")
        old = sm.with_details(sm.tile_record(tile, "16", NOW), page("resolved.html"))
        old.update(category="E-Roller", district="Nord", title="E-Roller")
        for mode, budget in (("none", 0), ("changed", 1), ("all", 1)):
            with self.subTest(mode=mode):
                rows, _, errors = sm.fetch(ParseTests.client(), 0, "2026-12-15T12:00:00+00:00",
                                           {"16": old}, mode, budget)
                row = rows["16"]
                self.assertEqual(errors, 0)
                for key in ("created_date", "created_at_local", "created_at_utc", "closed_at_local",
                            "closed_at_utc", "updated_at_local", "updated_at_utc", "lat", "lon",
                            "details_fetched", "first_seen_utc"):
                    self.assertEqual(row[key], old[key], key)
                self.assertEqual((row["category"], row["title"], row["district"]),
                                 ("Verschmutzungen", "Verschmutzungen", "Bessungen"))
                self.assertNotEqual(row["last_seen_utc"], old["last_seen_utc"])

    def test_missing_and_empty_history_are_retried(self):
        tile = sm.tile_record(page("list.html").select_one("#message16"), "16", NOW)
        for missing in (True, False):
            detail = page("resolved.html")
            section = detail.select_one(".bms-history")
            if missing:
                section.decompose()
            else:
                section.clear()
            row = sm.with_details(tile, detail)
            self.assertFalse(row["details_fetched"])
            client = ParseTests.client(detail_pages={"16": "resolved.html"})
            rows, _, _ = sm.fetch(client, 0, NOW, {"16": row}, "changed", 0)
            self.assertTrue(rows["16"]["details_fetched"])
            self.assertIn(sm.BASE + "/16", client.calls)

    def test_invalid_category_and_status_in_both_sources(self):
        for label, bad in (("Kategorie", "Max Mustermann"), ("Kategorie", "01234 12345"),
                           ("Kategorie", "x" * 201), ("Status", "mail@example.org"),
                           ("Status", "<b>Gelöst</b>")):
            with self.subTest(label=label, bad=bad):
                tile = page("list.html").select_one("#message16")
                field = next(n for n in tile.select(".wdw-details b") if label in n.text)
                field.parent.string = f"{label}: {bad}"
                with self.assertRaises(ValueError):
                    sm.tile_record(tile, "16", NOW)
                detail = page("resolved.html")
                term = next(n for n in detail.select("dt") if n.get_text(strip=True) == label)
                term.find_next_sibling("dd").string = bad
                with self.assertRaises(ValueError):
                    sm.with_details({}, detail)

    def test_priority_and_budget(self):
        listing = page("list.html")
        previous = {"1": dict(sm.tile_record(listing.select_one("#message1"), "1", "old"), details_fetched=False),
                    "2": dict(sm.tile_record(listing.select_one("#message2"), "2", "old"), details_fetched=False)}
        c = ParseTests.client()
        sm.fetch(c, 0, NOW, previous, "changed", 1)
        self.assertIn(sm.BASE + "/16", c.calls)
        self.assertNotIn(sm.BASE + "/1", c.calls)


class PaginationTests(unittest.TestCase):
    @staticmethod
    def listing(ids, total):
        tiles = "".join(f'<div class="message-short-tile" id="message{rid}">'
                        '<span class="wdw-details">Kategorie: E-Roller</span>'
                        '<span class="wdw-details">Status: Gelöst</span></div>' for rid in ids)
        return BeautifulSoup(f'<div id="bms-messages-tiles">{tiles}</div>'
                             f'<span id="wdw-pager-total-entries" data-entries-count="{total}"></span>', "lxml")

    def test_restart_on_overlap_and_total_drift(self):
        first = self.listing(range(1, 51), 52)
        last = self.listing([51, 52], 52)
        for bad in (first, self.listing([50, 51], 52), self.listing([51, 52], 53),
                    self.listing([], 52)):
            client = Mock()
            client.get.side_effect = [ParseTests.client().get(sm.BASE), first, bad, first, last]
            rows, total, errors = sm.fetch(client, 0, NOW, details="none")
            self.assertEqual((len(rows), total, errors), (52, 52, 0))
            self.assertEqual([call.args[1]["pageid"] for call in client.get.call_args_list[1:]], [1, 2, 1, 2])

    def test_persistent_repeated_final_page_is_fatal(self):
        first = self.listing(range(50), 100)
        client = Mock()
        client.get.side_effect = [ParseTests.client().get(sm.BASE)] + [first] * 4
        with tempfile.TemporaryDirectory() as tmp, patch.object(sm, "OUT_DIR", Path(tmp) / "data"), \
                patch.object(sm, "Client", return_value=client), patch.object(sys, "argv", ["sync", "--snapshot"]), \
                redirect_stderr(StringIO()):
            self.assertEqual(sm.main(), 2)
            self.assertFalse(sm.OUT_DIR.exists())
        self.assertEqual(client.get.call_count, 5)


class PersistenceTests(unittest.TestCase):
    def test_delta_pending_sort_and_permissions(self):
        records, _, _ = sm.fetch(ParseTests.client(), 0, NOW, details="none")
        old = [dict(records["1"], first_seen_utc="2025-01-01T00:00:00+00:00", status_raw="Ungeprüft", status="open")]
        run = run_record()
        current, events = sm.delta(old, records, run)
        self.assertEqual([x["report_id"] for x in current], ["1", "16", "2"])
        self.assertEqual(current[0]["first_seen_utc"], old[0]["first_seen_utc"])
        self.assertEqual({e["event_type"] for e in events}, {"discovered", "status_changed"})
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp); sm.persist(out,current,events,run)
            self.assertEqual((out/"reports_current.json").stat().st_mode & 0o777, 0o644)
            (out/".pending").mkdir(); (out/".pending"/"runs.jsonl").write_text('{"run_id":"recovered"}\n')
            sm.finish_pending(out)
            self.assertIn("recovered", (out/"runs.jsonl").read_text())


class BarrierTests(unittest.TestCase):
    def test_access_barriers_and_main_exit_code(self):
        class Resp:
            url=sm.BASE; content=b""; text=""; is_redirect=False
            def __init__(self,status=200,headers=None,body=""):
                self.status_code=status; self.headers=headers or {}; self.content=body.encode(); self.text=body
            def raise_for_status(self):
                if self.status_code >= 400: raise requests.HTTPError()
        cases=[Resp(n) for n in (401,403,429)]+[Resp(headers={"cf-mitigated":"challenge"}), Resp(body="<title>CAPTCHA</title>")]
        for response in cases:
            session=Mock(); session.headers={}
            client=sm.Client(session); client.session.get=Mock(return_value=response)
            with patch.object(sm.time,"sleep"):
                with self.assertRaises(sm.Barrier): client.get(sm.BASE)
        redirect=Resp(302,{"Location":"https://da-bei.darmstadt.de/login"}); redirect.is_redirect=True
        session=Mock(); session.headers={}; client=sm.Client(session); client.session.get=Mock(return_value=redirect)
        with patch.object(sm.time,"sleep"), self.assertRaises(sm.Barrier): client.get(sm.BASE)
        class Blocked:
            headers={}
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def get(self,*a,**k): raise sm.Barrier("blocked")
        with patch.object(sm,"data_lock"), patch.object(sm.requests,"Session",return_value=Blocked()), patch.object(sys,"argv",["sync_maengelmelder.py","--snapshot"]):
            with patch.object(sm,"OUT_DIR",Path(tempfile.gettempdir())/"mm-test-never-used"):
                self.assertEqual(sm.main(),2)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.out=Path(self.tmp.name)/"data"/"maengelmelder"; self.out.mkdir(parents=True)
        p=patch.object(sm,"OUT_DIR",self.out); p.start(); self.addCleanup(p.stop)

    def test_geo_and_responsibility_export(self):
        (self.out / GEOJSON.name).write_bytes(GEOJSON.read_bytes())
        tile = sm.tile_record(page("list.html").select_one("#message1"), "1", NOW)
        row = sm.with_details(dict(tile, district=None), page("in_progress.html"))
        self.assertEqual((row["district"], row["district_source"]), ("Mitte", "geo"))
        current = sm.project("reports", row)
        self.assertEqual(set(current), set(sm.REPORT_KEYS))
        self.assertIsNone(current["district"])
        rows = [dict(current, category="E-Roller"),
                dict(current, report_id="2", district="Nord", category="Beleuchtung > Beleuchtung"),
                dict(current, report_id="3", district="", category="Spielplätze > Müll auf Spielplätzen")]
        (self.out / "reports_current.json").write_text(json.dumps(rows))
        sm.export_kpi()
        summary = json.loads((self.out / "kpi_summary.json").read_text())
        self.assertEqual(summary["overview"]["district_geo_resolved_count"], 2)
        self.assertEqual(summary["by_district"]["Nord"]["report_count"], 1)
        category = summary["by_category"]["E-Roller"]
        for key, value in sm.CATEGORY_RESPONSIBILITY["E-Roller"].items():
            self.assertEqual(category[key], value)
        dept = summary["by_dezernat"]["Dezernat VI"]
        self.assertEqual(dept["categories"], ["Beleuchtung > Beleuchtung", "E-Roller"])
        self.assertEqual(dept["report_count"], 2)
        self.assertEqual(summary["by_dezernat"]["Querschnitt"]["zuordnung_status"], "querschnitt")
        office = summary["by_amt"]["Amt 32 (Bürger- und Ordnungsamt)"]
        self.assertEqual(office, dict(category, categories=["E-Roller"]))
        self.assertIn("open_gt_180d", dept)

    def test_missing_category_does_not_publish_reporter(self):
        sentinel = "Max Mustermann"
        detail = BeautifulSoup('<div class="bms-message-attributes"><dl><dt>Kategorie</dt>'
                               f'<dt>Melder</dt><dd>{sentinel}</dd>'
                               '<dt>Status</dt><dd>Gelöst</dd></dl></div>', "lxml")
        with self.assertRaises(ValueError):
            sm.with_details({}, detail)
        client = Mock()
        client.get.side_effect = [ParseTests.client().get(sm.BASE), page("list.html"), detail]
        with patch.object(sm, "Client", return_value=client), redirect_stdout(StringIO()), redirect_stderr(StringIO()), \
                patch.object(sys, "argv", ["sync", "--snapshot", "--max-details", "1", "--export-kpi"]):
            self.assertEqual(sm.main(), 3)
        for path in (self.out / "reports_current.json", self.out / "status_events.jsonl",
                     self.out.parent / "maengelmelder.sqlite", self.out / "kpi_summary.json"):
            self.assertNotIn(sentinel.encode(), path.read_bytes())

    def test_legacy_projection_and_newline_boundary(self):
        records, _, _ = sm.fetch(ParseTests.client(), 0, NOW, details="none")
        run = run_record()
        current, events = sm.delta([], records, run)
        sm.persist(self.out, current, events, run)
        marker = "unexpected-private-value"
        for row in current:
            row.update(reporter=marker, title=marker, status_note=marker, details_fetched=True)
        for name, rows in (("runs", [run]), ("status_events", events)):
            (self.out / (name + ".jsonl")).write_text("\n".join(
                json.dumps(dict(r, reporter=marker)) for r in rows))
        listing = page("list.html")
        for tile in listing.select(".message-short-tile")[1:]:
            tile.decompose()
        client = Mock()
        client.get.side_effect = [ParseTests.client().get(sm.BASE), listing]
        rows, _, _ = sm.fetch(client, 1, NOW, {r["report_id"]: r for r in current}, "changed")
        second = run_record(1)
        rows["1"].update(status_raw="Gelöst", status="resolved")
        current, new_events = sm.delta(current, rows, second)
        sm.persist(self.out, current, new_events, second)
        sm.export_kpi()
        for filename, keys, count in (("runs.jsonl", sm.RUN_KEYS, 2),
                                      ("status_events.jsonl", sm.EVENT_KEYS, 4),
                                      ("reports_current.json", sm.REPORT_KEYS, 3)):
            path = self.out / filename
            self.assertNotIn(marker, path.read_text())
            contents = list(sm.source_rows(path))
            self.assertEqual(len(contents), count)
            for _, row in contents:
                self.assertEqual(set(row), set(keys))
        self.assertNotIn(marker.encode(), (self.out.parent / "maengelmelder.sqlite").read_bytes())

    def test_history_validation_preserves_previous_files(self):
        records, _, _ = sm.fetch(ParseTests.client(), 0, NOW, details="none")
        run = run_record()
        current, events = sm.delta([], records, run)
        sm.persist(self.out, current, events, run)
        path = self.out / "status_events.jsonl"
        pristine = path.read_text()
        for extra, message in (("{", "jsonl:4:"), (json.dumps(dict(events[0], event_id=str(uuid4()))), "UNIQUE"),
                               (json.dumps(dict(events[0], report_id="999", event_id=str(uuid4()))), "FOREIGN KEY")):
            path.write_text(pristine + extra)
            with self.assertRaisesRegex(ValueError, "status_events.jsonl:4:"):
                sm.build_db()
            with self.assertRaisesRegex(ValueError, message):
                sm.persist(self.out, current, [], run_record())
            self.assertEqual(path.read_text(), pristine + extra)
            self.assertEqual(len((self.out / "runs.jsonl").read_text().splitlines()), 1)

    def test_archive_membership_and_kpi_backfill(self):
        records, _, _ = sm.fetch(ParseTests.client(detail_pages={"16": "resolved.html"}), 0, NOW,
                                 details="all")
        records["1"]["created_at_local"] = "2024-01-01"
        records["1"]["created_date"] = None
        run = run_record()
        current, events = sm.delta([], records, run)
        sm.persist(self.out, current, events, run)
        sm.export_kpi()
        before = json.loads((self.out / "kpi_summary.json").read_text())
        self.assertEqual(before["overview"]["open_gt_180d"], 1)
        self.assertEqual(before["overview"]["resolution_sample_count"], 1)
        second = run_record()
        rows, _, _ = sm.fetch(ParseTests.client(), 0, NOW, records, details="none")
        del rows["1"]
        rows["2"].update(status_raw="Gelöst", status="resolved")
        partial, _ = sm.delta(current, rows, second)
        self.assertTrue(all(r["in_portal"] for r in partial))
        archived, events = sm.delta(current, rows, second, complete=True)
        sm.persist(self.out, archived, events, second)
        sm.export_kpi()
        after = json.loads((self.out / "kpi_summary.json").read_text())
        overview = after["overview"]
        self.assertEqual((overview["archived_count"], overview["open_gt_180d"]), (1, 0))
        self.assertEqual(overview["resolution_sample_count"], 1)
        self.assertEqual(overview["resolved_undated_count"], 1)
        self.assertEqual(overview["resolved_count"], 1 + sum(m["resolved_count"] for m in after["by_month"].values()))
        self.assertEqual(after["by_month"]["2024-01"]["open_still_count"], 0)
        unseen, _ = sm.delta(archived, {}, second)
        self.assertFalse(unseen[0]["in_portal"])
        self.assertTrue(unseen[0]["details_fetched"])
        returned, _ = sm.delta(unseen, {"1": records["1"]}, second)
        self.assertTrue(returned[0]["in_portal"])

    def test_empty_export_schema_and_indexes(self):
        sm.export_kpi(); summary=json.loads((self.out/"kpi_summary.json").read_text())
        self.assertEqual(summary["report_count"],0)
        with closing(sqlite3.connect(self.out.parent/"maengelmelder.sqlite")) as db:
            self.assertTrue({"runs","reports","status_events","reports_status","reports_category"} <= {r[0] for r in db.execute("select name from sqlite_master")})

    def test_metrics_and_bad_json_line(self):
        reports=[]
        for i,days in enumerate((1,2,3,4,5,6,7,8,9,10)):
            reports.append({"report_id":str(i),"url":"u","category":"E-Roller","title":"A","status_raw":"Gelöst","status":"resolved","details_fetched":True,"first_seen_utc":NOW,"last_seen_utc":NOW,"created_at_utc":f"2026-01-01T00:00:00+00:00","created_at_local":"2026-01-01T01:00:00+01:00","created_date":"2026-01-01","closed_at_utc":f"2026-01-{days+1:02}T00:00:00+00:00","closed_at_local":f"2026-01-{days+1:02}T01:00:00+01:00","updated_at_utc":None,"updated_at_local":None,"status_note":None,"district":"Nord","lat":None,"lon":None})
        (self.out/"reports_current.json").write_text(json.dumps(reports))
        (self.out/"runs.jsonl").write_text(json.dumps({"run_id":str(uuid4()),"timestamp_utc":"2026-12-14T10:00:00+00:00","timestamp_local":"2026-12-14T11:00:00+01:00","total_reports":10,"portal_total":10,"errors":0,"new_reports":0,"status_changes":0,"partial_limit":False})+"\n")
        sm.export_kpi(); s=json.loads((self.out/"kpi_summary.json").read_text())
        self.assertEqual(s["overview"]["resolution_sample_count"],10)
        self.assertEqual(s["overview"]["median_resolution_days"],5.5)
        self.assertEqual(s["overview"]["p90_resolution_days"],9)
        self.assertEqual(s["by_category"]["E-Roller"]["resolution_sample_count"],10)
        self.assertEqual(s["date_range"]["last_run_local"],"2026-12-14T11:00:00+01:00")
        (self.out/"status_events.jsonl").write_text('{\n')
        with self.assertRaisesRegex(ValueError,r"status_events\.jsonl:1:"):
            sm.build_db()

    def test_backlog_thresholds_and_month_district_groups(self):
        rows=[]
        for rid, created in (("31","2026-11-01"),("91","2026-09-01"),("181","2026-05-01")):
            rows.append({"report_id":rid,"url":"u","category":"Beleuchtung > Beleuchtung","title":"Beleuchtung","status_raw":"Ungeprüft","status":"open","details_fetched":False,"first_seen_utc":NOW,"last_seen_utc":NOW,"created_at_utc":None,"created_at_local":None,"created_date":created,"updated_at_utc":None,"updated_at_local":None,"closed_at_utc":None,"closed_at_local":None,"status_note":None,"district":"Nord","lat":None,"lon":None})
        (self.out/"reports_current.json").write_text(json.dumps(rows))
        run={"run_id":str(uuid4()),"timestamp_utc":"2026-12-14T10:00:00+00:00","timestamp_local":"2026-12-14T11:00:00+01:00","total_reports":3,"portal_total":3,"errors":0,"new_reports":0,"status_changes":0,"partial_limit":False}
        (self.out/"runs.jsonl").write_text(json.dumps(run)+"\n")
        sm.export_kpi(); summary=json.loads((self.out/"kpi_summary.json").read_text())
        self.assertEqual(summary["overview"]["open_gt_30d"],3)
        self.assertEqual(summary["overview"]["open_gt_90d"],2)
        self.assertEqual(summary["overview"]["open_gt_180d"],1)
        self.assertEqual(summary["by_category"]["Beleuchtung > Beleuchtung"]["open_gt_90d"],2)
        self.assertIn("2026-05",summary["by_month"])
        self.assertEqual(summary["by_district"]["Nord"]["report_count"],3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
