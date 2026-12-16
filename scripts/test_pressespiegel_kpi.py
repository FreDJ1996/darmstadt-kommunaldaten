"""Offline regression tests for aggregate-only press review exports."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sync_pressespiegel_kpi as kpi


class PressespiegelTests(unittest.TestCase):
    def test_splitting(self):
        for separator in (" vom ", " | "):
            header = f"Zeitung{separator}21.05.2023"
            text = f"Inhaltsverzeichnis Volt\n{header}\nEins\n\f{header}\nZwei"
            self.assertEqual([s.strip() for s in kpi.split_articles(text)], ["Eins", "Zwei"])
        self.assertEqual(kpi.split_articles("Ein Beitrag"), ["Ein Beitrag"])
        self.assertEqual(kpi.split_articles("\n\f"), [])

    def test_factions(self):
        for phrase in ("Volt-Fraktion", "Fraktion Volt", "Volt in Darmstadt", "Volt Stadtv."):
            self.assertEqual(kpi.count_mentions(phrase, kpi.FACTIONS), {"volt": 1})
        for phrase in ("Photovoltaik", "230 Volt", "2,3 milliVolt", "Voltameter",
                       "Volt-Meter", "grüne Ampel"):
            self.assertEqual(kpi.count_mentions(phrase, kpi.FACTIONS), {})
        self.assertEqual(kpi.count_mentions("230 Volt und Volt, Die Grünen", kpi.FACTIONS),
                         {"volt": 1, "gruene": 1})

    def test_people(self):
        self.assertEqual(kpi.count_mentions("Yücel Akdeniz", kpi.PERSON_PATTERNS), {})
        self.assertEqual(kpi.count_mentions("Barbara Akdeniz und Paul Georg Wandrey", kpi.PERSON_PATTERNS),
                         {"barbara_akdeniz": 1, "paul_georg_wandrey": 1})

    def test_missing_and_empty_directory(self):
        with TemporaryDirectory() as tmp:
            for path in (Path(tmp), Path(tmp) / "missing"):
                with self.assertRaises(RuntimeError):
                    kpi.summarize(path)

    def test_exports(self):
        issues = {
            "2023-01-02_Pressespiegel.pdf": (
                "Inhaltsverzeichnis CDU\nZeitung vom 02.01.2023\nGeheime Überschrift\n"
                "Volt und Volt, Hanno Benz und Stadtrat Klötzner.\n"
                "Blatt vom 02.01.2023\nVolt und SPD. „Unveröffentlichter Satz“"),
            "2026-03-04_HEAG Pressespiegel.pdf": (
                "Echo | 04.03.2026\nSPD und Barbara Akdeniz\n"
                "Blatt | 04.03.2026\n230 Volt. https://example.invalid/artikel"),
        }

        def extract(command, **kwargs):
            binary, path, output = command
            self.assertEqual((binary, output), ("pdftotext", "-"))
            return subprocess.CompletedProcess(command, 0, stdout=issues[Path(path).name])

        with TemporaryDirectory() as tmp:
            source = Path(tmp)
            out = source / "out"
            for name in (*issues, "unrelated.pdf"):
                (source / name).write_bytes(b"fixture")
            (source / "2024-06-07_Pressespiegel.pdf").touch()
            with patch.object(kpi.subprocess, "run", side_effect=extract) as run:
                kpi.main(["--pdf-dir", tmp, "--out-dir", str(out), "--export-kpi", "--build-db"])
                self.assertEqual(run.call_count, 2)
            target = out / "pressespiegel_summary.json"
            payload = target.read_text(encoding="utf-8")
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            db = out / "pressespiegel_kpi.sqlite"
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT aggregate_json FROM summary").fetchone()[0], payload.strip())
            for phrase in ("Geheime Überschrift", "Unveröffentlichter Satz", "example.invalid",
                           "Zeitung vom", "Echo |", "Inhaltsverzeichnis", "230 Volt"):
                self.assertNotIn(phrase, payload)
                self.assertNotIn(phrase.encode(), db.read_bytes())
            summary = json.loads(payload)
            self.assertEqual((summary["pdf_count"], summary["article_count"]), (2, 4))
            self.assertEqual(list(summary["by_month"]), ["2023-01", "2026-03"])
            first, last = summary["by_month"].values()
            self.assertEqual(first["volt_with_kloetzner_articles"], 1)
            self.assertEqual(first["volt_without_kloetzner_articles"], 1)
            self.assertEqual(first["volt_mentions"], 3)
            self.assertEqual(first["volt_issues"], 1)
            self.assertEqual(first["volt_share_of_all_articles"], 1)
            self.assertEqual(last["volt_share_of_faction_articles"], 0)
            self.assertEqual(summary["overview"]["volt_share_of_faction_articles"], 2 / 3)
            self.assertEqual(summary["by_faction"]["volt"]["share_of_issues"], 0.5)
            self.assertEqual(summary["by_faction"]["volt"]["exclusive_articles"], 1)
            self.assertEqual(summary["by_year"]["2023"]["both_ob_and_non_ob_articles"], 1)


if __name__ == "__main__":
    unittest.main()
