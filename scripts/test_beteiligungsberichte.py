#!/usr/bin/env python3
"""Offline-Tests für extract_beteiligungsberichte.py, die erzeugten CSVs und deren Weg in den Index.

Läuft ohne PDFs. Aufruf: python3 -m unittest scripts/test_beteiligungsberichte.py
"""
import csv
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT)]
import build_index  # noqa: E402
import extract_beteiligungsberichte as eb  # noqa: E402
from mcp_server.server import get_beteiligung_data  # noqa: E402

BASE = eb.BASE
YEARS = range(2008, 2025)


def row(*words, y=100.0, height=10.0):
    """Zeile aus (x0, Text) oder (x0, Text, Höhe)."""
    out = []
    for x, text, *h in words:
        h = h[0] if h else height
        out.append(eb.Word(x, y, x + 5 * len(text), y + h, text))
    return eb.Row(out)


def rows_of(name):
    with (BASE / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class Parser(unittest.TestCase):
    def test_zahlen(self):
        self.assertEqual(eb.to_number("-1.234.567"), -1234567)
        self.assertEqual(eb.to_number("94,99%"), 94.99)
        for typo in ("590:966", "15.000.", "--124", "k.A."):
            self.assertIsNone(eb.to_number(typo), typo)

    def test_kopfzeile_mit_status_und_fussnote(self):
        head = eb.Header(row((50, "TEUR"), (300, "2022"), (355, "vorl."), (400, "2023"), (455, "vorl."), (500, "2024")))
        self.assertEqual((head.years, head.status), ([2022, 2023, 2024], ["", "vorläufig", "vorläufig"]))
        for last in [(500, "2018"), (522, "1", 5)], [(500, "20181")]:
            head = row((50, "TEUR"), (300, "2016"), (400, "2017"), *last)
            self.assertTrue(eb.Header.matches(head))
            self.assertEqual(eb.Header(head).years, [2016, 2017, 2018])

    def test_werte_nach_spalte_nicht_nach_reihenfolge(self):
        head = eb.Header(row((50, "TEUR"), (300, "2021"), (400, "2022"), (500, "2023")))
        label, values = eb.split_row(row((50, "EAD"), (400, "1.353"), (500, "1.450")), head)
        self.assertEqual((label, values), ("EAD", ["", "1.353", "1.450"]))
        _, values = eb.split_row(row((50, "Wasser"), (300, "2.641"), (400, "2.276"), (500, "2.045"), (526, "1", 5)), head)
        self.assertEqual(values[2], "2.045")

    def test_titelfortsetzung_verschluckt_keine_zeilen(self):
        self.assertTrue(eb.continues_title("Klinikum Darmstadt GmbH", "Klinikum Darmstadt GmbH", 0))
        self.assertFalse(eb.continues_title("Klinikum Darmstadt GmbH Wirth, Dr. Harald", "Klinikum Darmstadt GmbH", 1))


@unittest.skipUnless((BASE / "gesellschaften.csv").exists(), "Datenbestand fehlt")
class Daten(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fin = {y: rows_of(f"finanzdaten/{y}.csv") for y in YEARS}

    def value(self, year, entity, section, metric):
        hits = [r for r in self.fin[year] if (r["einheit_id"], r["bereich"], r["kennzahl"]) == (entity, section, metric)]
        self.assertEqual(len(hits), 1, (year, entity, metric))
        return hits[0]

    def test_jeder_jahrgang_mit_quelle(self):
        for year, rows in self.fin.items():
            self.assertGreater(len(rows), 4500, year)
            for r in rows:
                self.assertEqual(r["berichtsjahr"], str(year))
                self.assertTrue(r["einheit_id"] and r["kennzahl"] and int(r["seite_pdf"]) > 0, r)

    def test_kennzahl_je_einheit_eindeutig(self):
        for year, rows in self.fin.items():
            keys = [(r["einheit_id"], r["bereich"], r["kennzahl"], r["einheit"]) for r in rows]
            self.assertEqual(len(keys), len(set(keys)), year)

    def test_am_seitenbild_gepruefte_werte(self):
        r = self.value(2008, "stadt_und_kreis_sparkasse_darmstadt", "aktiva", "summe_aktiva")
        self.assertEqual((r["wert_1"], r["wert_3"], r["seite_pdf"]), ("3447071", "3604414", "368"))
        zs = {(r["berichtsjahr"], r["einheit_id"]): r for r in rows_of("zahlenspiegel.csv")}
        self.assertEqual(zs["2012", "bauverein_ag"]["bilanzsumme_teur"], "716160")
        self.assertEqual(zs["2012", "entega_naturpur_ag"]["roce_pct"], "-3.3")
        city = {(r["berichtsjahr"], r["position"], r["geschaeftsjahr"]): r["wert"] for r in rows_of("stadtbeziehungen.csv")
                if r["tabelle"].startswith("Zuschüsse")}
        self.assertEqual(city["2023", "HEAG mobilo GmbH", "2023"], "22954")
        ead = "Eigenbetrieb für kommunale Aufgaben und Dienstleistungen (EAD)"
        self.assertEqual((city["2023", ead, "2023"], city["2022", ead, "2022"]), ("1450", "1358"))

    def test_deckt_sich_mit_kpi_summary(self):
        """Der getrennt ausgelesene KPI-Satz der Website nennt dieselben Bilanzwerte."""
        kpi = json.loads((ROOT / "data/stadtwirtschaft/kpi_summary.json").read_text(encoding="utf-8"))
        entities = next(v for v in kpi.values() if isinstance(v, list) and v and "metrics" in v[0])
        checked = 0
        for entity in entities:
            page = str(entity["sources"]["bilanz_guv_page"])
            for name, section, metric in [("bilanzsumme", "aktiva", "summe_aktiva"), ("eigenkapital", "passiva", "eigenkapital")]:
                rows = [r for r in self.fin[2024] if (r["seite_pdf"], r["bereich"], r["kennzahl"]) == (page, section, metric)]
                self.assertEqual(len(rows), 1, (entity["id"], name))
                expected = entity["metrics"][name]
                self.assertEqual(float(rows[0]["wert_3"]), expected["value"], (entity["id"], name))
                checked += 1
        self.assertEqual(checked, 24)

    def test_organe_enthalten_keinen_fliesstext(self):
        for r in rows_of("organe.csv"):
            self.assertLess(len(r["person"]), 75, r)
            self.assertNotRegex(r["person"], r"^-?[\d.]+,|TEUR|\bEUR\b|Stadtverordnet|Stadtr[aä]t|Vorsitz", r)

    def test_zusammenfassung(self):
        summary = json.loads((BASE / "zusammenfassung.json").read_text(encoding="utf-8"))
        failed = sum(v.get("abweichung", 0) for v in summary["pruefungen"].values())
        self.assertEqual(failed, len(rows_of("pruefung.csv")))


@unittest.skipUnless((BASE / "gesellschaften.csv").exists(), "Datenbestand fehlt")
class Index(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.db = Path(cls.tmp.name) / "test.db"
        conn = sqlite3.connect(cls.db)
        conn.executescript(build_index.SCHEMA_SQL)
        cls.count, cls.note = build_index.sync_beteiligung_tables(conn, ROOT, "data/beteiligungsberichte", False)
        conn.execute("INSERT INTO sync_state VALUES ('beteiligung_tabellen', '', ?, ?)", (cls.count, cls.note))
        cls.again = build_index.sync_beteiligung_tables(conn, ROOT, "data/beteiligungsberichte", False)
        conn.commit()
        conn.close()

    def test_zweiter_lauf_unveraendert(self):
        self.assertGreater(self.count, 100_000)
        self.assertEqual(self.again, (self.count, self.note))

    def test_ordner_ohne_daten(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(build_index.SCHEMA_SQL)
        with TemporaryDirectory() as empty:
            self.assertEqual(build_index.sync_beteiligung_tables(conn, Path(empty), ".", False)[0], 0)

    def test_zeitreihe_nimmt_juengsten_bericht(self):
        data = get_beteiligung_data(self.db, "Klinikum Darmstadt GmbH", "Jahresergebnis")
        self.assertEqual([r["geschaeftsjahr"] for r in data["results"]], list(range(2024, 2005, -1)))
        by_year = {r["geschaeftsjahr"]: r for r in data["results"]}
        self.assertEqual((by_year[2022]["wert"], by_year[2022]["bericht"]), ("-6399", 2024))
        self.assertEqual(by_year[2012]["frueher_berichtet"][0]["wert"], "k.A.")

    def test_suche_nach_altem_namen_und_ohne_treffer(self):
        self.assertIn("entega_ag", [g["einheit_id"] for g in get_beteiligung_data(self.db, "HSE")["gesellschaften"]])
        self.assertEqual(get_beteiligung_data(self.db, "gibtesnicht")["count"], 0)
        self.assertIn("umsatzerloese", get_beteiligung_data(self.db, "bauverein AG", "xyz")["verfuegbare_kennzahlen"])
        self.assertGreater(len(get_beteiligung_data(self.db)["gesellschaften"]), 150)


if __name__ == "__main__":
    unittest.main()
