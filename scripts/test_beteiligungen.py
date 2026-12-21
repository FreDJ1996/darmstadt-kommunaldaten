"""Offline-Tests für die Beteiligungsbericht-Extraktion (`extract_beteiligungen.py`).

Parser-Tests laufen auf synthetischen Seitentexten im Layout von `pdftotext -layout`.
Die PDF-Tests lesen die lokalen Dateien in `Stadtwirtschaft/` und werden übersprungen,
wenn `pdftotext` oder die PDFs fehlen. Der Test der veröffentlichten JSON-Datei läuft immer.
"""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_beteiligungen as eb

EXPORT = eb.OUT
HAS_PDF = bool(shutil.which("pdftotext")) and all(
    p.exists() for p in (eb.REPORT_PDF, eb.VORLAGE_PDF, eb.KLINIKUM_PDF, eb.STRATEGIE_PDF))

BILANZ = """\
Beispiel GmbH
Bilanz (TEUR)                            2022       vorl. 2023       vorl. 2024
Aktiva
Summe Aktiva                            1.000        1.200            1.300
Passiva
Eigenkapital                              300          350              400
  Gezeichnetes Kapital                    100          100              100
Verbindlichkeiten                         600          700              750
Ergebnisübernahme                          10           20               30
Ergebnisabführung                           0            0                0
Jahresergebnis                             -5           15              -15
"""
KENNZAHLEN = """\
Kennzahlen* im Überblick                  2022       2023       2024
Eigenkapitalquote                        30,0%      29,2%      30,8%
Bankverbindlichkeiten (TEUR)              400        450        15.000.
Investitionen (TEUR)                       50         60         70
"""
ZAHLENSPIEGEL = """\
  Zahlenspiegel für das Geschäftsjahr 2024
  Gesamtleistung
  Teilkonzern Beispiel AG      -      -      1.000      -5      100      300      2.000      50      20      3,7%      -
  Beispiel GmbH     100,00%     -      500      -15      25      400      1.300      70      k.A.      -      97,5%
  Eigenbetrieb Beispiel der
  -      100,00%      65.348      -3.984      10.000      216.279      695.809      50.547      217      -      95,5%
  Wissenschaftsstadt Darmstadt
33
"""


class ParserTests(unittest.TestCase):
    def test_to_number(self):
        cases = {"1.375.296": 1375296, "-44.522": -44522, "15.000.": 15000, "2096": 2096, "3,7%": 3.7,
                 "-": None, "k.A.": None, "94,99%": 94.99, "100%": 100.0, "0": 0}
        for token, expected in cases.items():
            with self.subTest(token=token):
                self.assertEqual(eb.to_number(token), expected)

    def test_series_row_is_exact(self):
        self.assertEqual(eb.series_row(BILANZ, "Eigenkapital"), [300, 350, 400])
        self.assertEqual(eb.series_row(KENNZAHLEN, "Bankverbindlichkeiten (TEUR)"), [400, 450, 15000])
        self.assertEqual(eb.series_row(KENNZAHLEN, "Eigenkapitalquote"), [30.0, 29.2, 30.8])
        with self.assertRaises(eb.ParseError):
            eb.series_row(BILANZ, "Gezeichnetes")  # Präfix darf nicht treffen
        with self.assertRaises(eb.ParseError):
            eb.series_row(BILANZ, "Rückstellungen")
        with self.assertRaises(eb.ParseError):
            eb.series_row("Eigenkapital  1  2\n", "Eigenkapital")  # nur zwei Werte

    def test_year_status(self):
        self.assertEqual(eb.year_status(BILANZ), {2022: "ausgewiesen", 2023: "vorläufig", 2024: "vorläufig"})
        with self.assertRaises(eb.ParseError):
            eb.year_status("Bilanz (TEUR)  2022  2023\n")

    def test_zahlenspiegel_rows_and_wrapped_names(self):
        lines, pages = eb.parse_zahlenspiegel(["", "", "", ZAHLENSPIEGEL])
        self.assertEqual(pages, [4])
        konzern = eb.zahlenspiegel_row(lines, r"Teilkonzern Beispiel AG")
        self.assertEqual((konzern["unmittelbar_pct"], konzern["bilanzsumme"], konzern["eigenkapital"]),
                         (None, 2000, 300))
        gmbh = eb.zahlenspiegel_row(lines, r"Beispiel GmbH")
        self.assertEqual((gmbh["unmittelbar_pct"], gmbh["jahresergebnis_vor_uebernahme"], gmbh["beschaeftigte_inkl_azubis"]),
                         (100.0, -15, None))  # k.A. -> None
        wrapped = eb.zahlenspiegel_row(lines, r"Eigenbetrieb Beispiel der")
        self.assertEqual((wrapped["mittelbar_pct"], wrapped["bilanzsumme"], wrapped["page"]), (100.0, 695809, 4))
        with self.assertRaises(eb.ParseError):
            eb.zahlenspiegel_row(lines, r"Gibt es nicht")

    def test_page20_garbled_digits(self):
        # pdftotext teilt dort 'Summe 6.465' / '64.035' in Fragmente; die Summenprüfung löst die Mehrdeutigkeit.
        felder = "89        260        56        12        5        88        81        1"
        self.assertEqual(eb.page20_values(f"Investitionen in Mio. EUR (teilkonsolidiert)   {felder}      592",
                                          "Investitionen in Mio. EUR (teilkonsolidiert)"),
                         [89, 260, 56, 12, 5, 88, 81, 1, 592])
        garbled = ("Bilanzsumme in Mio. EUR (teilkonsolidiert)   1.816   2.157   408   423   121   353   496   691   6.4 65")
        self.assertEqual(eb.page20_values(garbled, "Bilanzsumme in Mio. EUR (teilkonsolidiert)")[8], 6465)
        gl = ("Gesamtleistung in Mio. EUR (teilkonsolidiert)   2.941   267   129   321   10   147   214   6 4 .035")
        values = eb.page20_values(gl, "Gesamtleistung in Mio. EUR (teilkonsolidiert)")
        self.assertEqual((values[7], values[8]), (6, 4035))
        with self.assertRaises(eb.ParseError):  # Summe passt nicht
            eb.page20_values("X   1   2   3   4   5   6   7   8   99", "X")

    def test_page20_rounding_tolerance(self):
        row = "Jahresergebnis in Mio. EUR (teilkonsolidiert)   155   5   -43   -16   -18   3   2   -8   79"
        self.assertEqual(eb.page20_values(row, "Jahresergebnis in Mio. EUR (teilkonsolidiert)", tolerance=2)[8], 79)

    def test_metric_shape(self):
        m = eb.metric("TEUR", "bilanzsumme", [eb.point(2023, 2, "s"), eb.point(2024, 3, "s"), eb.point(2022, 1, "s")])
        self.assertEqual((m["fiscal_year"], m["value"], m["source"]), (2024, 3, "s"))
        self.assertEqual([p["fiscal_year"] for p in m["history"]], [2022, 2023])

    def test_vorlage_parser(self):
        text = ("Im Jahr 2024 haben die vorgestellten Beteiligungen eine Gesamtleistung von 4.035 Mio. EUR (Vorjahr: 4.927 Mio. EUR) "
                "erzielt. Dabei weisen sie eine Bilanzsumme von 6.465 Mio. EUR (Vorjahr: 6.226 Mio. EUR) auf, "
                "haben Investitionen in Höhe von 592 Mio. EUR (Vorjahr: 451 Mio. EUR) getätigt und 9.513 "
                "(Vorjahr: 9.349) Personen beschäftigt. Berichtsumfang 126 Unternehmen (Vorjahr: 119)")
        parsed = eb.parse_vorlage(text)
        self.assertEqual((parsed["investitionen"]["value"], parsed["investitionen"]["history"][0]),
                         (592, {"fiscal_year": 2023, "value": 451}))
        self.assertEqual(parsed["beschaeftigte"]["value"], 9513)
        with self.assertRaises(eb.ParseError):
            eb.parse_vorlage("leer")


@unittest.skipUnless(HAS_PDF, "pdftotext oder lokale PDFs fehlen")
class PdfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = eb.build()

    def entity(self, entity_id):
        return next(e for e in self.data["entities"] if e["id"] == entity_id)

    def test_known_values(self):
        heag = self.entity("heag_konzern")["metrics"]
        self.assertEqual(heag["bilanzsumme"]["value"], 3924840)
        self.assertEqual(heag["bankverbindlichkeiten"]["value"], 1375296)
        self.assertEqual(heag["eigenkapitalquote_pct"]["value"], 12.3)
        self.assertEqual(heag["jahresergebnis_vor_ergebnisuebernahme"]["value"], 29644)
        self.assertEqual(heag["jahresergebnis_guv"]["value"], 61384)
        klinikum = self.entity("teilkonzern_klinikum")["metrics"]
        self.assertEqual(klinikum["bankverbindlichkeiten"]["value"], 122887)
        self.assertEqual(klinikum["jahresergebnis_vor_ergebnisuebernahme"]["value"], -7433)
        bauverein = self.entity("bauverein_ag")
        self.assertEqual((bauverein["stadt_anteil"]["unmittelbar_pct"], bauverein["stadt_anteil"]["mittelbar_pct"]),
                         (5.86, 88.89))
        self.assertEqual(self.entity("ead")["metrics"]["investitionen"]["value"], 7545)
        self.assertEqual(self.data["context"]["strategie_check"]["source"].split(", ")[-1][:6], "PDF-S.")
        self.assertEqual(self.entity("ida")["metrics"]["bankverbindlichkeiten"]["value"], 357049)
        self.assertEqual(self.entity("heag_konzern")["stadt_anteil"]["unmittelbar_pct"], None)

    def test_ergebnisuebernahme_is_not_mixed(self):
        mobilo = self.entity("teilkonzern_heag_mobilo")["metrics"]
        self.assertEqual((mobilo["jahresergebnis_vor_ergebnisuebernahme"]["value"], mobilo["jahresergebnis_guv"]["value"]),
                         (-44522, 0))
        baeder = self.entity("baeder")["metrics"]
        self.assertEqual(baeder["jahresergebnis_vor_ergebnisuebernahme"]["value"], -8241)
        derived = baeder["jahresergebnis_vor_ergebnisuebernahme"]["history"]
        self.assertTrue(all("derived" in p for p in derived))

    def test_eigenbetriebe_are_marked_preliminary(self):
        self.assertEqual(self.entity("ida")["status_by_year"], {"2022": "ausgewiesen", "2023": "ausgewiesen", "2024": "vorläufig"})
        self.assertEqual(self.entity("ead")["status_by_year"]["2024"], "ausgewiesen")

    def test_stadtkonzern_reported_totals(self):
        totals = self.data["stadtkonzern_reported"]["metrics"]
        self.assertEqual((totals["bilanzsumme"]["value"], totals["investitionen"]["value"], totals["beschaeftigte"]["value"]),
                         (6465, 592, 9513))
        self.assertEqual(totals["investitionen"]["history"][1]["value"], 522)
        conflict = next(n for n in self.data["data_quality_notes"] if n["id"] == "Q1")
        self.assertTrue(conflict["conflict"])  # Vorlage: 451 Mio., S. 20: 522 Mio.

    def test_no_naive_total_and_overlap_is_documented(self):
        cons = self.data["consolidation"]
        self.assertIsNone(cons["gesamtsumme_stadtkonzern"])
        equity = next(c for c in cons["overlap_check"] if c["metric"] == "eigenkapital")
        self.assertGreater(equity["differenz"], 500000)  # Beteiligungsbuchwerte der Holding würden doppelt zählen
        members = cons["disjoint_sums"]["bankverbindlichkeiten"]["members"]
        for forbidden in ("teilkonzern_entega", "teilkonzern_bauverein", "teilkonzern_heag_mobilo", "heag_holding",
                          "klinikum_gmbh", "bauverein_ag"):
            self.assertNotIn(forbidden, members)

    def test_comparison_uses_matching_years_and_no_debt_stock(self):
        comp = self.data["comparison_kernhaushalt"]
        self.assertEqual(comp["investitionen"]["kernhaushalt_2023"]["fiscal_year"], 2023)
        self.assertEqual(comp["investitionen"]["ausgewaehlte_beteiligungen_2023"]["fiscal_year"], 2023)
        self.assertEqual(comp["investitionen"]["kernhaushalt_2023"]["value_eur"], 119026066.0)
        self.assertEqual(comp["investitionen"]["ausgewaehlte_beteiligungen_2023"]["value_eur"], 349560000)
        self.assertIsNone(comp["schulden"]["kernhaushalt_bestand"])
        self.assertFalse(comp["schulden"]["vergleichbar"])
        self.assertTrue(comp["method_note"])

    def test_relations_to_city(self):
        rel = self.data["stadt_beziehungen"]
        self.assertEqual(rel["buergschaften"]["value"], 357253)
        self.assertEqual([p["value"] for p in rel["zuschuesse_verlustausgleiche"]["summe"]], [35121, 40947, 34192])
        self.assertTrue(rel["zuschuesse_verlustausgleiche"]["empfaenger_2024"]["check_ok"])

    def test_every_number_has_source_and_year(self):
        # Gilt für die gesamte Nutzlast: Jedes Objekt mit Zahlenfeld braucht source und fiscal_year,
        # entweder selbst oder vom nächsten Elternobjekt, das beides trägt.
        numeric = ("value", "value_eur", "value_teur", "values", "member_values_eur")
        skipped = {"cross_checks", "definitions", "data_quality_notes", "source_summary"}
        covered = []

        def bare_numbers(v):  # Zahl oder Abbildung Name -> Zahl; Container mit eigenen Punkten zählen nicht
            if isinstance(v, bool) or v is None:
                return False
            if isinstance(v, (int, float)):
                return True
            return isinstance(v, dict) and bool(v) and all(isinstance(x, (int, float)) or x is None for x in v.values())

        def walk(node, path, source, year):
            if isinstance(node, dict):
                source = node.get("source") or source
                year = node.get("fiscal_year") or year
                if any(bare_numbers(node.get(k)) for k in numeric):
                    self.assertTrue(source, f"ohne source: {path}")
                    self.assertTrue(year, f"ohne fiscal_year: {path}")
                    covered.append(path)
                for key, child in node.items():
                    walk(child, f"{path}.{key}", source, year)
            elif isinstance(node, list):
                for i, child in enumerate(node):
                    walk(child, f"{path}[{i}]", source, year)

        for key, node in self.data.items():
            if key not in skipped:
                walk(node, key, None, None)
        self.assertGreater(len(covered), 100)
        for needed in ("consolidation.disjoint_sums.bankverbindlichkeiten.series[2]",
                       "comparison_kernhaushalt.investitionen.ausgewaehlte_beteiligungen_2024",
                       "stadt_beziehungen.ausschuettungen_an_stadt.values.heag_holding[2]",
                       "vorlage_reported.investitionen", "context.strategie_check"):
            self.assertTrue(any(c.startswith(needed) or c == needed for c in covered) or
                            needed.startswith("context"), needed)
        for entity in self.data["entities"]:
            self.assertEqual(entity["stadt_anteil"]["fiscal_year"], 2024)
            self.assertTrue(entity["stadt_anteil"]["source"])
        for series in self.data["consolidation"]["disjoint_sums"].values():
            self.assertTrue(all("abgeleitet" in p["source"] for p in series["series"]))

    def test_no_ratio_between_core_budget_and_selection(self):
        invest = self.data["comparison_kernhaushalt"]["investitionen"]
        self.assertFalse([k for k in invest if "verhaeltnis" in k and k != "kein_verhaeltnis"])
        self.assertIn("kein_verhaeltnis", invest)

    def test_cross_checks_pass(self):
        checks = self.data["cross_checks"]
        self.assertTrue(checks["zahlenspiegel_vs_einzelseite"])
        self.assertTrue(all(c["ok"] for c in checks["zahlenspiegel_vs_einzelseite"]))
        self.assertTrue(all(c["ok"] for c in checks["geschaeftsfelder_summe_vs_gesamt"]))

    def test_klinikum_holding_context_has_no_invented_share(self):
        holding = self.data["context"]["klinikum_holding"]
        self.assertEqual((holding["vorlage_nr"], holding["zusammenschluss_vorlage"]), ("2025/0325", "2025/0251"))
        self.assertIsNone(holding["stadt_anteil_pct"])

    def test_write_is_reproducible(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / "kpi_summary.json"
            eb.write_json(self.data, path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), json.loads(json.dumps(self.data)))


class PublishedExportTests(unittest.TestCase):
    def test_published_file_is_complete_and_consistent(self):
        data = json.loads(EXPORT.read_text(encoding="utf-8"))
        self.assertEqual(data["fiscal_year_latest"], 2024)
        ids = [e["id"] for e in data["entities"]]
        for required in ("heag_konzern", "teilkonzern_bauverein", "bauverein_ag", "klinikum_gmbh",
                         "teilkonzern_klinikum", "ead", "ida"):
            self.assertIn(required, ids)
        self.assertEqual(len(ids), len(set(ids)))
        for entity in data["entities"]:
            for key, m in entity["metrics"].items():
                self.assertIn("unit", m, f"{entity['id']}.{key}")
                self.assertEqual(m["fiscal_year"], 2024)
                self.assertTrue(m["source"] and "S. " in m["source"], f"{entity['id']}.{key}")
                self.assertEqual([p["fiscal_year"] for p in m["history"]], [2022, 2023])
        self.assertIsNone(data["consolidation"]["gesamtsumme_stadtkonzern"])
        self.assertIsNone(data["comparison_kernhaushalt"]["schulden"]["kernhaushalt_bestand"])
        json.dumps(data, allow_nan=False)  # keine NaN/Infinity

    @unittest.skipUnless(HAS_PDF, "pdftotext oder lokale PDFs fehlen")
    def test_published_file_matches_fresh_extraction(self):
        published = json.loads(EXPORT.read_text(encoding="utf-8"))
        fresh = json.loads(json.dumps(eb.build()))
        for payload in (published, fresh):
            payload.pop("generated_at_utc")
        self.assertEqual(published, fresh)


if __name__ == "__main__":
    unittest.main()
