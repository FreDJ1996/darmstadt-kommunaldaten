#!/usr/bin/env python3
"""Offline-Tests für die öffentlichen RIS-Kennzahlen."""
from __future__ import annotations

from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests
import sync_ris_kpi as ris

FIXTURES = Path(__file__).parent / "fixtures" / "ris"
STAMP = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
TODAY = date(2026, 12, 15)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FixtureTests(unittest.TestCase):
    def test_paper_fixture_normalization_and_originators(self):
        paper = fixture("paper-antrag.json")
        client = Mock()
        client.get.side_effect = lambda url: fixture("meeting-beschluss-excerpt.json") if "meeting/2026-Stavo-200" in url else {"name": ""}
        evidence = ris.Evidence(client)
        row = ris.normalize(paper, evidence, STAMP)
        self.assertEqual(row["category"], "antrag")
        self.assertEqual(row["originators"], ["Fraktion Die Linke & Tierschutzpartei"])
        self.assertEqual(row["reference"], "SV-2026/0035")

    def test_paper_page_fixture_drives_pagination(self):
        block = fixture("paper-page-excerpt.json")
        class Client:
            def __init__(self): self.calls = []
            def get(self, url):
                self.calls.append(url)
                page = dict(block)
                page["pagination"] = dict(block["pagination"], totalPages=1, totalElements=2, currentPage=1)
                return page
        rows = list(ris.papers(Client(), date(2026, 1, 1)))
        self.assertEqual(len(rows), 2)

    def test_meeting_fixture_parses_decision_and_ni_alias(self):
        meeting = fixture("meeting-beschluss-excerpt.json")
        client = Mock()
        evidence = ris.Evidence(client)
        evidence.cache_meeting(meeting)
        self.assertEqual(evidence.meeting(meeting["id"])[1][meeting["agendaItem"][0]["id"]][0][0], "decided_adopted")
        alias = meeting["id"].replace("/meeting/ni_", "/meeting/", 1)
        evidence.meeting(alias)
        client.get.assert_not_called()

    def test_stavo_inquiry_fixture_auxiliary_answer_and_proxy_date(self):
        meetings = fixture("stavo-inquiries-page-excerpt.json")["data"]
        item = meetings[0]["agendaItem"][0]
        self.assertEqual(item["auxiliaryFile"][0]["date"], "2026-08-19")
        rows = list(ris.agenda_inquiry_pages(_OnePageClient(meetings), date(2026, 1, 1), TODAY, None))[0]
        row = rows[0]
        self.assertEqual(ris.category(row), "grosse_anfrage")
        inquiry_row = dict(row, date="2026-07-02", paperType="Große Anfrage",
                           auxiliaryFile=[dict(item["auxiliaryFile"][0], name="Antwort des Magistrats")])
        normalized = ris.inquiry(inquiry_row, ris.Evidence(Mock()), date.fromisoformat(inquiry_row["date"]), TODAY, 28)
        self.assertEqual(normalized["answer_source"], "auxiliary_file")
        fallback = dict(inquiry_row, auxiliaryFile=[], acknowledged=True, resolution_date=None, meeting_date="2026-08-27")
        fallback.pop("status", None)
        result = ris.inquiry(fallback, ris.Evidence(Mock()), date.fromisoformat(inquiry_row["date"]), TODAY, 28)
        self.assertEqual((result["answer_source"], result["answer_date"]), ("consultation_meeting", "2026-08-27"))


    def test_import_without_html_parser(self):
        code = "import sys; sys.modules['bs4'] = None; import scripts.sync_ris_kpi"
        subprocess.run([sys.executable, "-c", code], cwd=FIXTURES.parents[2], check=True)

    def test_volt_meeting_proxy_and_berlin_calendar_day(self):
        meetings = fixture("stavo-inquiries-page-excerpt.json")["data"]
        items = ris.agenda_inquiries(_OnePageClient(meetings), date(2025, 1, 1), TODAY)
        volt = next(p for p in items if "Volt" in p["name"])
        row = ris.normalize(volt, ris.Evidence(Mock()), STAMP)
        self.assertEqual((row["answer_source"], row["answer_date"], row["answer_days"]),
                         ("consultation_meeting", "2025-12-11", 33))
        self.assertEqual(ris.day("2026-03-29T22:30:00Z"), date(2026, 3, 30))
        self.assertEqual(ris.day("2026-03-29"), date(2026, 3, 29))
        for invalid in (None, "invalid"):
            fallback = ris.normalize(dict(volt, meeting_date=invalid), ris.Evidence(Mock()), STAMP)
            self.assertEqual(fallback["answer_date"], "2025-12-15")


class _OnePageClient:
    def __init__(self, data): self.data = data
    def get(self, _url): return {"data": self.data, "links": {"next": None}}


class ClassificationTests(unittest.TestCase):
    def test_categories_and_originators(self):
        cases = [
            ({"paperType": "Kleine Anfrage"}, "kleine_anfrage"),
            ({"name": "Große Anfrage der Fraktion X"}, "grosse_anfrage"),
            ({"paperType": "Dringliche Große Anfrage"}, "dringliche_grosse_anfrage"),
            ({"paperType": "Antrag"}, "antrag"),
            ({"paperType": "Antrag", "mainFile": {"text": "Prüfauftrag: prüfen"}}, "pruefauftrag"),
            ({"paperType": "Bericht des Magistrats"}, "bericht"),
            ({"paperType": "Magistratsvorlage"}, "magistratsvorlage"),
            ({"paperType": "Stadtverordnetenvorlage", "name": "Antrag der SPD-Fraktion"}, "antrag"),
            ({"paperType": "Stadtverordnetenvorlage", "name": "Prüfauftrag zur Planung"}, "pruefauftrag"),
            ({"paperType": "Stadtverordnetenvorlage", "name": "Prüfantrag zur Planung"}, "pruefauftrag"),
            ({"paperType": "Stadtverordnetenvorlage", "name": "Dringlichkeitsantrag zur Planung"}, "antrag"),
            ({"paperType": "Stadtverordnetenvorlage", "name": "Debatte zum Antrag"}, "other"),
            ({"paperType": "Sonstiges"}, "other"),
        ]
        for paper, expected in cases:
            self.assertEqual(ris.category(paper), expected, paper)
        name = "Antrag der Fraktion Beispiel vom 1. Januar 2026"
        self.assertEqual(ris.originators({"name": name}, "antrag", lambda _o: None), ["Fraktion Beispiel"])
        self.assertEqual(ris.originators({"originatorOrganization": [{"name": "Grüne"}]}, "antrag", lambda o: o["name"]), ["Grüne"])

    def test_contact_redaction_and_public_urls(self):
        for private in ("mail max@example.org", "Tel.: 06151 123456", "Musterstraße 12",
                        "06151123456", "01701234567", "00496151123456", "+496151123456",
                        "x%40example.org", "kontakt mailto:max"):
            self.assertEqual(ris.label(private), "[redigiert]")
        self.assertEqual(ris.label("Antrag zur Verkehrssicherheit"), "Antrag zur Verkehrssicherheit")
        self.assertEqual(ris.public_url(ris.BASE + "/paper/42"), ris.BASE + "/paper/42")
        for url in ("http://darmstadt.gremien.info/x", "https://evil.example/x", "https://x@y.darmstadt.gremien.info",
                    ris.BASE + "/paper/42?x=1", ris.BASE + "/paper/42?q=a%40b",
                    ris.BASE + "/paper/a%40b", ris.BASE + "/paper/42#part", None):
            self.assertIsNone(ris.public_url(url))

    def test_result_states_and_followup_linking(self):
        for text, expected in (("Angenommen", "decided_adopted"), ("Der Antrag wird abgelehnt", "decided_rejected"),
                               ("Der Antrag wird an den Magistrat verwiesen", "referred"),
                               ("Der Prüfauftrag ist erledigt", "reported_done"),
                               ("Der Antrag wird zurückgestellt", "open"), ("Beratung", "unknown")):
            self.assertEqual(ris.result(text)[0], expected)
        motion = {"oparl_url": "motion", "category": "antrag", "reference": "SV-2026/0035", "date": "2026-05-26", "followup_references": []}
        report = {"reference": "2026/0456", "title": "Abschlussbericht zu SV-2026/0035", "date": "2026-08-01"}
        ris.link_reports([motion], [(report, [])])
        self.assertEqual(motion["followup_references"], ["2026/0456"])
        self.assertEqual(motion["motion_status"], "reported_done")


    def test_withdrawal_and_negated_or_draft_dispositions(self):
        for text in ("Der Antrag wird nicht an den Magistrat überwiesen.",
                     "Der Antrag wird nicht verwiesen.", "Der Antrag wird nicht angenommen.",
                     "Es wird beantragt: Der Antrag wird an den Magistrat überwiesen."):
            self.assertEqual(ris.result(text), ("unknown", None))
        self.assertEqual(ris.result("Es wird beantragt: Der Antrag wird verwiesen. Beschluss: Der Antrag wird abgelehnt."),
                         ("decided_rejected", "Abgelehnt"))
        self.assertEqual(ris.result("Der Antrag wurde zurückgezogen."), ("withdrawn", "Zurückgezogen"))
        paper = dict(fixture("paper-antrag.json"), reference="SV-2026/0037", consultation=[],
                     name="Antrag der Fraktion vom 8. Juni 2026 im ÄR am 18.08.2026 von der Fraktion zurückgezogen!")
        row = ris.normalize(paper, ris.Evidence(Mock()), STAMP)
        self.assertEqual((row["motion_status"], row["decision_date"], row["decision_text"]),
                         ("withdrawn", "2026-08-18", "Zurückgezogen"))
        overview = ris.motions_overview([dict(row, followup_references_json="[]")], TODAY)
        self.assertEqual(overview["by_motion_status"]["withdrawn"], 1)
        self.assertEqual(overview["open_motions_total"], 0)
        self.assertEqual(overview["open_or_referred_gt_90d"], 0)

    def test_contextual_followup_and_explicit_target_priority(self):
        motions = [dict(oparl_url=f"m{i}", category="antrag", reference=ref, date="2023-01-01",
                        followup_references=[]) for i, ref in enumerate(("SV-2023/0018", "SV-2026/0030"))]
        reports = [
            ("2023/0213", "Berichtsvorlage zum Beschluss (Vorlagen-Nr.: SV-2023/0018)", []),
            ("2026/0234", "Prüfungsergebnis zum Antrag Vorlage-Nr. 2026/0030", []),
            ("2026/0235", "Rückbericht zu V-2026/0030", ["m0"]),
            ("2026/0236", "Vergleich SV-2026/0030", []),
            ("2026/0237", "Bericht zu SV-2026/0030 und SV-2023/0018", []),
        ]
        for ref, title, links in reports:
            if ris.report_candidate("magistratsvorlage", title):
                ris.link_reports(motions, [(dict(reference=ref, title=title, date="2026-05-01"), links)])
        self.assertEqual(motions[0]["followup_references"], ["2023/0213", "2026/0235"])
        self.assertEqual(motions[1]["followup_references"], ["2026/0234"])


class PaginationAndBarrierTests(unittest.TestCase):
    def test_pagination_growth_shift_threshold_and_empty_middle(self):
        def block(page, total=100, pages=2, data=None):
            return {"data": data if data is not None else [{"id": f"p{page}-{i}", "date": "2026-01-01"} for i in range(50)],
                    "pagination": {"currentPage": page, "totalElements": total, "totalPages": pages}}
        class Client:
            def __init__(self, blocks): self.blocks=blocks
            def get(self, url):
                n = 1 if "/page/" not in url else int(url.rsplit("/", 1)[1])
                return self.blocks[n]
        rows = list(ris.papers(Client({1:block(1,100,2), 2:block(2,100,3), 3:block(3,100,3)}), date(2021,1,1)))
        self.assertEqual(len(rows), 150)
        with self.assertRaises(ris.Incomplete):
            list(ris.papers(Client({1:block(1,100,2), 2:block(2,100,2, [{"id":"only"} for _ in range(44)])}), date(2021,1,1)))
        with self.assertRaises(ris.Incomplete):
            list(ris.papers(Client({1:block(1), 2:block(2, data=block(1)["data"])}), date(2027,1,1)))
        with self.assertRaises(ris.Incomplete):
            list(ris.papers(Client({1:block(1,100,2), 2:block(2,100,2, [])}), date(2021,1,1)))

    def test_meeting_chain_must_cover_advertised_pages(self):
        for number, next_url in [(1, None), (1, ris.PLENUM + "/page/3"), (2, None)]:
            client = Mock()
            client.get.return_value = {"data": [], "links": {"next": next_url},
                                       "pagination": {"currentPage": number, "totalPages": 2}}
            with self.assertRaises(ris.Incomplete):
                list(ris.agenda_inquiries(client, TODAY, TODAY))
            client.get.assert_called_once()

    def test_structured_access_barrier_stops_collection(self):
        for field in ("error", "errors", "message", "detail"):
            obj = {"data": [], "pagination": {"currentPage": 1, "totalPages": 2, "totalElements": 0},
                   field: {"reason": "Login required"}}
            session = Mock()
            session.headers = {}
            response = session.get.return_value
            response.headers = {}
            response.status_code = 200
            response.is_redirect = False
            response.content = json.dumps(obj).encode()
            response.json.return_value = obj
            with self.assertRaises(ris.Barrier):
                list(ris.papers(ris.Client(session), TODAY))
            session.get.assert_called_once()

    def test_barriers_stop_immediately(self):
        class Response:
            content=b"{}"; text="{}"; is_redirect=False
            def __init__(self, status=200, headers=None, text=None): self.status_code=status; self.headers=headers or {}; self.text=text or "{}"; self.content=self.text.encode()
            def raise_for_status(self):
                if self.status_code >= 400: raise requests.HTTPError()
            def json(self): return {"type":"https://schema.oparl.org/1.0/Paper"}
        for response in ([Response(n) for n in (401,403,429)] + [Response(headers={"cf-mitigated":"challenge"}), Response(text="<html>login required</html>")]):
            session=Mock(); session.headers={}; session.get=Mock(return_value=response)
            client=ris.Client(session)
            with patch.object(ris.time, "sleep"), self.assertRaises(ris.Barrier): client.get(ris.PAPERS)
            session.get.assert_called_once()


class StorageAndMetricsTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.out=Path(tmp.name)/"data"/"ris"; self.out.mkdir(parents=True)
        p=patch.object(ris, "OUT_DIR", self.out); p.start(); self.addCleanup(p.stop)

    def test_inquiry_answer_sources_deadlines_and_overdue(self):
        start=date(2026,1,1)
        p={"date":"2026-01-01", "paperType":"Kleine Anfrage", "auxiliaryFile":[{"name":"Antwort des Magistrats", "date":"2026-01-22"}]}
        self.assertEqual(ris.inquiry(p, ris.Evidence(Mock()), start, date(2026,12,1), 21)["overdue"], False)
        open_row=ris.inquiry({"status":"offen"}, ris.Evidence(Mock()), start, date(2026,2,1), 21)
        self.assertTrue(open_row["overdue"])
        late=ris.inquiry({"mainFile":{"name":"Beantwortung", "date":"2026-01-23"}}, ris.Evidence(Mock()), start, date(2026,12,1), 21)
        self.assertTrue(late["overdue"])
        self.assertEqual(ris.DEADLINES["grosse_anfrage"], 28)

    def test_build_db_export_schema_metrics_and_permissions(self):
        rows=[]
        for i, days in enumerate(range(1,11)):
            rows.append({"paper_id":str(i),"reference":"","title":"A","paper_type":"Kleine Anfrage","category":"kleine_anfrage","date":"2026-01-01","year":2026,"originators":[],"web_url":None,"oparl_url":"u"+str(i),"first_seen_utc":STAMP.isoformat(),"last_seen_utc":STAMP.isoformat(),"deadline_days":21,"answer_status":"answered","answer_date":(date(2026,1,1) + timedelta(days=days)).isoformat(),"answer_source":"auxiliary_file","answer_days":days,"overdue":False})
        rows.append({"paper_id":"m","reference":"SV-1","title":"M","paper_type":"Antrag","category":"antrag","date":"2025-01-01","year":2025,"originators":[],"web_url":None,"oparl_url":"m","first_seen_utc":STAMP.isoformat(),"last_seen_utc":STAMP.isoformat(),"motion_status":"open","decision_date":None,"decision_text":None,"followup_references":[]})
        (self.out/"papers_current.json").write_text(json.dumps(rows))
        run={"run_id":"r","timestamp_utc":STAMP.isoformat(),"timestamp_local":STAMP.isoformat(),"source":ris.PAPERS,"meeting_source":ris.PLENUM,"since":"2021-04-01","limit":0,"total_papers":len(rows),"by_category":{}}
        (self.out/"runs.jsonl").write_text(json.dumps(run)+"\n")
        dbpath=ris.build_db(); ris.export_kpi()
        with closing(sqlite3.connect(dbpath)) as db:
            self.assertEqual({r[0] for r in db.execute("select name from sqlite_master where type='table'")}, {"papers","runs"})
            self.assertTrue({"papers_category","papers_year","papers_answer_status","papers_motion_status","papers_overdue","papers_date"} <= {r[0] for r in db.execute("select name from sqlite_master where type='index'")})
        summary=json.loads((self.out/"kpi_summary.json").read_text())
        self.assertEqual(set(summary), {"generated_at_utc","generated_at_local","run_count","paper_count","date_range","inquiries_overview","motions_overview"})
        self.assertEqual(summary["date_range"]["last_run_since"], run["since"])
        self.assertEqual(summary["date_range"]["oldest_last_seen_utc"], STAMP.isoformat())
        inquiry=summary["inquiries_overview"]["kleine_anfragen"]
        self.assertEqual(inquiry["on_time_rate"],1.0)
        self.assertEqual(inquiry["median_answer_days"],5.5)
        self.assertEqual(inquiry["p90_answer_days"],9)
        self.assertIn("2026",summary["inquiries_overview"]["by_year"])
        self.assertEqual(summary["motions_overview"]["open_or_referred_gt_365d"],1)
        for path in (dbpath,self.out/"kpi_summary.json"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o644)

    def test_empty_missing_inputs_and_line_numbered_errors(self):
        ris.export_kpi()
        self.assertEqual(json.loads((self.out/"kpi_summary.json").read_text())["paper_count"],0)
        (self.out/"papers_current.json").write_text("[]")
        (self.out/"runs.jsonl").write_text("")
        ris.export_kpi()
        self.assertEqual(json.loads((self.out/"kpi_summary.json").read_text())["run_count"],0)
        (self.out/"papers_current.json").write_text("[{}]")
        with self.assertRaisesRegex(ValueError, r"papers_current\.json:1:"):
            ris.build_db()
        (self.out/"papers_current.json").write_text("[]")
        (self.out/"runs.jsonl").write_text("{\n")
        with self.assertRaisesRegex(ValueError, r"runs\.jsonl:1:"):
            ris.build_db()

    def test_retained_rows_resanitized_and_deletions_only_on_full_scan(self):
        paper = dict(fixture("paper-antrag.json"), consultation=[], originatorOrganization=[])
        old = ris.normalize(paper, ris.Evidence(Mock()), STAMP)
        old.update(title="01701234567", paper_type="mailto:test", reference="x%40example.org",
                   originators=["06151123456"], decision_text="Tel.: 06151 123456",
                   web_url=ris.BASE + "/paper/42?q=x%40test", oparl_url=ris.BASE + "/paper/42%40test",
                   followup_references=["stale"])
        current = self.out / "papers_current.json"
        current.write_text(json.dumps([old]))
        retired = {"id": paper["id"], "deleted": True}
        block = {"data": [retired], "pagination": {"currentPage": 1, "totalPages": 1, "totalElements": 1}}
        def get(url):
            return block if url == ris.PAPERS else {"data": [], "links": {}}
        with patch.object(ris.Client, "get", side_effect=get), redirect_stdout(StringIO()):
            ris.snapshot(TODAY, 1, False)
            saved, = json.loads(current.read_text())
            for key in ("title", "paper_type", "reference", "decision_text"):
                self.assertEqual(saved[key], "[redigiert]")
            self.assertEqual(saved["originators"], ["[redigiert]"])
            self.assertIsNone(saved["web_url"])
            self.assertIsNone(saved["oparl_url"])
            self.assertTrue(json.loads((self.out / "runs.jsonl").read_text())["partial_limit"])
            block["pagination"]["totalElements"] = 2
            with self.assertRaises(ris.Incomplete):
                ris.snapshot(TODAY, 0, False)
            self.assertEqual(json.loads(current.read_text()), [saved])
            block["pagination"]["totalElements"] = 1
            ris.snapshot(TODAY, 0, False)
            self.assertEqual(json.loads(current.read_text()), [])

    def test_refresh_rebuilds_explicit_report_links(self):
        paper = dict(fixture("paper-antrag.json"), consultation=[], originatorOrganization=[])
        report = dict(id=ris.BASE + "/paper/99", date="2026-07-01", paperType="Bericht",
                      name="Bericht des Magistrats", reference="2026/0001")
        for field in ris.RELATED:
            linked = dict(report, **{field: [paper["id"]]})
            block = {"data": [paper, linked], "pagination": {"currentPage": 1, "totalPages": 1, "totalElements": 2}}
            with patch.object(ris.Client, "get", side_effect=lambda url: block if url == ris.PAPERS else
                              {"data": [], "links": {}}), redirect_stdout(StringIO()):
                for expected in (["2026/0001"], []):
                    ris.snapshot(date(2026, 1, 1), 0, False)
                    rows = json.loads((self.out / "papers_current.json").read_text())
                    self.assertEqual(next(r for r in rows if r["category"] == "antrag")["followup_references"], expected)
                    linked.pop(field, None)

    def test_future_answer_and_dynamic_overdue(self):
        paper = dict(id=ris.BASE + "/paper/42", date="2026-01-01", paperType="Kleine Anfrage",
                     auxiliaryFile=[dict(name="Antwort", date="2027-01-01")])
        observed = datetime(2026, 1, 21, tzinfo=timezone.utc)
        self.assertEqual(ris.normalize(paper, ris.Evidence(Mock()), observed)["answer_status"], "unknown")
        future_meeting = dict(paper, acknowledged=True, meeting_date="2027-01-01", resolution_date="2026-01-15")
        self.assertEqual(ris.normalize(future_meeting, ris.Evidence(Mock()), observed)["answer_status"], "unknown")
        row = ris.normalize(dict(paper, status="offen"), ris.Evidence(Mock()), observed)
        self.assertEqual((row["answer_status"], row["overdue"]), ("open", False))
        sql_row = ris.database_row("papers", row)
        overview = ris.inquiries_overview([sql_row], date(2026, 2, 10))
        self.assertEqual(overview["kleine_anfragen"]["overdue_open_count"], 1)
        self.assertEqual(overview["open_overdue_inquiries"][0]["days_overdue"], 19)
        sql_row.update(answer_status="answered", answer_date="2026-02-01", answer_days=3)
        overview = ris.inquiries_overview([sql_row], TODAY)
        self.assertEqual(overview["kleine_anfragen"]["overdue_answered_count"], 1)

    def test_open_motion_cap_and_tie_break(self):
        paper = dict(fixture("paper-antrag.json"), date="2024-01-01", consultation=[], originatorOrganization=[])
        row = ris.database_row("papers", ris.normalize(paper, ris.Evidence(Mock()), STAMP))
        rows = [dict(row, paper_id=f"{i:03}", motion_status="open") for i in reversed(range(201))]
        metrics = ris.motions_overview(rows, TODAY)
        self.assertEqual([r["paper_id"] for r in metrics["open_motions"]], [f"{i:03}" for i in range(200)])
        self.assertEqual(metrics["open_motions_total"], 201)
        for age in (90, 180, 365):
            self.assertEqual(metrics[f"open_or_referred_gt_{age}d"], 201)

    def test_incomplete_snapshot_skips_requested_export(self):
        (self.out / "papers_current.json").write_text("[]")
        with patch.object(sys, "argv", ["sync_ris_kpi.py", "--snapshot", "--export-kpi"]), redirect_stderr(StringIO()):
            with patch.object(ris, "snapshot", side_effect=ris.Incomplete("truncated")):
                self.assertEqual(ris.main(), 3)
        self.assertFalse((self.out / "kpi_summary.json").exists())

    def test_failed_initial_snapshot_keeps_kpi_absent(self):
        with patch.object(ris, "data_lock"), patch.object(ris.requests, "Session") as session, \
             patch.object(sys,"argv",["sync_ris_kpi.py","--snapshot","--export-kpi"]), \
             redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            session.return_value.__enter__.return_value = Mock()
            with patch.object(ris, "snapshot", side_effect=ris.Barrier("blocked")):
                self.assertEqual(ris.main(),2)
        self.assertFalse((self.out/"kpi_summary.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
