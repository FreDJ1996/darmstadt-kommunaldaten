#!/usr/bin/env python3
"""Offline-Tests für die Presseportal-Kennzahlen (ohne Netzwerkzugriff)."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import json
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
import requests

import sync_presse_kpi as presse

FIXTURES = Path(__file__).parent / "fixtures" / "presse_kpi"


def soup(name):
    return BeautifulSoup((FIXTURES / name).read_text(encoding="utf-8"), "lxml")


class FixtureTests(unittest.TestCase):
    def test_fixture_articles_and_overview(self):
        rows, pages = presse.overview(soup("overview.html"))
        self.assertEqual(pages, 810)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0][1], "2021-12-17")
        cases = {
            "ob-quoted.html": ("jochen_partsch", True),
            "non-ob.html": ("michael_kolmer", True),
        }
        for filename, (person_id, quoted) in cases.items():
            url = "https://www.darmstadt.de/presseportal/pressemitteilungen/einzelansicht/test"
            row = presse.parse_article(url, soup(filename))
            hit = next(m for m in row["mentions"] if m["person_id"] == person_id)
            self.assertTrue(hit["quoted"] is quoted)
        false_row = presse.parse_article("https://www.darmstadt.de/presseportal/pressemitteilungen/einzelansicht/test",
                                         soup("false-positive.html"))
        self.assertEqual(false_row["mentions"], [])

    def test_names_and_false_positive_protection(self):
        text = "Mercedes-Benz; Carl-Benz-Straße; Yücel Akdeniz"
        hits = presse.mentions("", "", text)
        self.assertEqual(hits, [])
        positive = "OB Hanno Benz. Oberbürgermeister Benz. Bürgermeisterin Akdeniz. " \
                   "Paul Wandrey. Stadtrat Wandrey. Stadtkämmerer Schellenberg."
        ids = {m["person_id"] for m in presse.mentions(positive, "", "")}
        self.assertTrue({"hanno_benz", "barbara_akdeniz", "paul_georg_wandrey", "andre_schellenberg"} <= ids)
        self.assertEqual(len(presse.mentions("Hanno Benz", "", "Benz")), 1)

    def test_title_teaser_counts_and_quote_attribution(self):
        row = presse.parse_article("https://www.darmstadt.de/presseportal/pressemitteilungen/einzelansicht/test",
                                   soup("non-ob.html"))
        hit = next(m for m in row["mentions"] if m["person_id"] == "michael_kolmer")
        self.assertTrue(hit["in_title"])
        self.assertEqual(hit["mention_count"], 2)
        self.assertTrue(hit["quoted"])
        self.assertFalse(presse.mentions("Ohne Treffer", "", "Hanno Benz") [0]["quoted"])
        self.assertTrue(presse.mentions("", "", "„Hallo“, sagt Oberbürgermeister Hanno Benz.")[0]["quoted"])


class StorageAndMetricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "presse_kpi"
        self.out.mkdir()
        self.patcher = patch.object(presse, "OUT_DIR", self.out)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def row(self, slug, day, mentions):
        return dict(slug=slug, url="https://www.darmstadt.de/presseportal/pressemitteilungen/einzelansicht/" + slug,
                    date=day, title="Test", mentions=mentions)

    def mention(self, key, quoted=False, title=False, count=1):
        return dict(person_id=key, in_title=title, mention_count=count, quoted=quoted)

    def test_build_and_export_empty_missing_and_schema(self):
        summary_path = self.out / "kpi_summary.json"
        presse.export_kpi()
        empty = json.loads(summary_path.read_text())
        self.assertEqual(set(empty), {"generated_at_utc", "generated_at_local", "article_count", "run_count",
                                      "date_range", "overview", "by_person", "by_year", "by_month"})
        self.assertEqual(empty["overview"]["total_articles"], 0)
        self.assertFalse((self.out / presse.OUTPUTS[0]).exists())
        self.assertFalse((self.out / presse.OUTPUTS[1]).exists())
        rows = [self.row("a", "2025-01-03", [self.mention("hanno_benz", True, True, 2)]),
                self.row("b", "2025-01-04", [self.mention("michael_kolmer"), self.mention("hanno_benz")]),
                self.row("c", "2026-02-01", [])]
        (self.out / presse.OUTPUTS[0]).write_text(json.dumps(rows), encoding="utf-8")
        run = dict(timestamp_utc="2026-12-01T00:00:00+00:00", timestamp_local="2026-12-01T01:00:00+01:00",
                   since="2023-01-01", full=False, max_articles=0, pages=1, fetched=3, article_count=3)
        (self.out / presse.OUTPUTS[1]).write_text(json.dumps(run) + "\n", encoding="utf-8")
        db = presse.build_db()
        presse.export_kpi()
        with sqlite3.connect(db) as conn:
            self.assertEqual({r[0] for r in conn.execute("select name from sqlite_master where type='table'")},
                             {"articles", "mentions", "runs"})
        summary = json.loads(summary_path.read_text())
        self.assertEqual(summary["article_count"], 3)
        self.assertEqual(summary["overview"]["ob_articles"], 2)
        self.assertEqual(summary["overview"]["ob_exclusive_articles"], 1)
        self.assertEqual(summary["overview"]["both_ob_and_non_ob_articles"], 1)
        self.assertEqual(summary["by_person"]["hanno_benz"]["exclusive_articles"], 1)
        self.assertEqual(summary["by_person"]["hanno_benz"]["articles_quoted"], 1)
        self.assertIn("2025", summary["by_year"])
        self.assertIn("2025-01", summary["by_month"])
        for path in (db, summary_path):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)

    def test_malformed_json_and_jsonl_errors_have_line_numbers(self):
        current = self.out / presse.OUTPUTS[0]
        current.write_text("[\n  {}\n]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"articles_current\.json:2:"):
            presse.articles()
        current.write_text("not-json", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"articles_current\.json:1:"):
            presse.articles()
        current.write_text("[]", encoding="utf-8")
        runs = self.out / presse.OUTPUTS[1]
        valid_run = {"timestamp_utc": "x", "timestamp_local": "x", "since": None, "full": False,
                     "max_articles": 0, "pages": 1, "fetched": 0, "article_count": 0}
        runs.write_text(json.dumps(valid_run) + "\n{\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"runs\.jsonl:2:"):
            presse.build_db()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "presse_kpi"
        self.out.mkdir()
        self.patcher = patch.object(presse, "OUT_DIR", self.out)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def listing(self):
        return [(presse.DETAIL + slug, day) for slug, day in (("new", "2024-01-03"), ("known", "2024-01-02"), ("old", "2022-01-01"))], 1

    def run_snapshot(self, full=False, since="2023-01-01", limit=0):
        class FakeClient:
            calls = []
            def __init__(self, _session): pass
            def get(self, url):
                self.calls.append(url)
                return object()
        existing = self.out / presse.OUTPUTS[0]
        existing.write_text(json.dumps([dict(slug="known", url=presse.DETAIL + "known", date="2024-01-02",
                                               title="old", mentions=[])]) if existing.exists() else "[]")
        output = open(Path(self.tmp.name) / "stdout", "w")
        self.addCleanup(output.close)
        with patch.object(presse, "Client", FakeClient), patch.object(presse, "overview", side_effect=lambda _s: self.listing()), \
             patch.object(presse, "parse_article", side_effect=lambda url, _s: dict(slug=url.rsplit("/", 1)[-1], url=url,
                    date=dict(new="2024-01-03", known="2024-01-02", old="2022-01-01")[url.rsplit("/", 1)[-1]],
                    title="t", mentions=[])), patch.object(presse.time, "sleep"), redirect_stdout(output):
            presse.snapshot(since, limit, full, False)
        return json.loads(existing.read_text()), FakeClient.calls

    def test_incremental_full_cutoff_budget_sort_and_permissions(self):
        rows, calls = self.run_snapshot()
        self.assertEqual({r["slug"] for r in rows}, {"known", "new"})
        self.assertEqual(len(calls), 3)  # Übersichtsseite plus zwei Artikelabrufe
        self.assertEqual([r["slug"] for r in rows], ["known", "new"])
        self.assertEqual(stat.S_IMODE((self.out / presse.OUTPUTS[0]).stat().st_mode), 0o644)
        rows, calls = self.run_snapshot(full=True)
        self.assertIn(presse.DETAIL + "known", calls)
        rows, calls = self.run_snapshot(since="2024-01-03")
        self.assertEqual({r["slug"] for r in rows}, {"known", "new"})
        self.assertNotIn(presse.DETAIL + "known", calls)
        rows, calls = self.run_snapshot(limit=1)
        self.assertEqual(len([c for c in calls if "/einzelansicht/" in c]), 1)

    def test_client_barriers_stop_and_main_returns_two(self):
        class Response:
            def __init__(self, status=200, headers=None, text="<html><div class='news-list-view'>x</div></html>"):
                self.status_code, self.headers, self.text = status, headers or {}, text
                self.content = text.encode()
            def raise_for_status(self):
                if self.status_code >= 400: raise requests.HTTPError()
        for response in ([Response(n) for n in (401, 403, 429)] +
                         [Response(302, {"Location": "/login"}), Response(text="<html><input type='password'></html>"),
                          Response(text="<html><title>Just a moment</title></html>")]):
            session = type("Session", (), {"get": lambda *_a, **_kw: response})()
            with patch.object(presse.time, "sleep"), self.assertRaises(presse.Barrier):
                presse.Client(session).get(presse.LIST_URL)
        before = self.out / presse.OUTPUTS[0]
        before.write_text("previous snapshot\n", encoding="utf-8")
        error_output = open(Path(self.tmp.name) / "err", "w")
        self.addCleanup(error_output.close)
        with patch.object(presse, "data_lock"), patch.object(presse.requests, "Session") as session, \
             patch.object(sys, "argv", ["sync_presse_kpi.py", "--snapshot"]), redirect_stderr(error_output):
            session.return_value.__enter__.return_value = object()
            with patch.object(presse, "snapshot", side_effect=presse.Barrier("blocked")):
                self.assertEqual(presse.main(), 2)
        self.assertEqual(before.read_text(), "previous snapshot\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
