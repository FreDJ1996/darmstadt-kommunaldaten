"""Offline-Tests: python3 -m unittest scripts/test_beteiligungen_zeitreihen.py"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_beteiligungen_zeitreihen as export  # noqa: E402


class ZeitreihenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(export.TARGET.read_text(encoding="utf-8"))

    def test_datei_ist_aktuell(self):
        self.assertEqual(self.data, json.loads(json.dumps(export.build())))

    def test_lueckenlos(self):
        for name, points in self.data["series"].items():
            self.assertEqual([p["year"] for p in points], list(range(2008, 2025)), name)

    def test_gleiche_werte_wie_kpi_export(self):
        kpi = json.loads((export.TARGET.parent / "kpi_summary.json").read_text(encoding="utf-8"))
        entities = {e["name"]: e["metrics"] for e in kpi["entities"]}
        pairs = [
            ("klinikum_eigenkapital", "Klinikum Darmstadt GmbH", "eigenkapital"),
            ("klinikum_eigenkapitalquote", "Klinikum Darmstadt GmbH", "eigenkapitalquote_pct"),
            ("heag_bankverbindlichkeiten", "HEAG-Konzern", "bankverbindlichkeiten"),
            ("heag_eigenkapital", "HEAG-Konzern", "eigenkapital"),
        ]
        for name, entity, metric in pairs:
            self.assertEqual(self.data["series"][name][-1]["value"], entities[entity][metric]["value"], name)

    def test_bruecke_geht_auf(self):
        b = self.data["klinikum_bruecke"]
        self.assertEqual(
            b["eigenkapital_anfang"] + b["summe_jahresergebnisse"] + b["summe_sonstige"], b["eigenkapital_ende"]
        )
        other = {p["year"]: p["value"] for p in b["sonstige_veraenderung"]}
        self.assertEqual((other[2012], other[2023]), (15720, 15000))


if __name__ == "__main__":
    unittest.main()
