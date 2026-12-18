"""Offline-Prüfungen für den Haushaltsexport und die lokalen SDG-16-Werte."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_haushalt_kpi as hh
import sync_sdg_kpi as sdg

EXPORT = hh.haushalt.ROOT / "data/haushalt/kpi_summary.json"
COMPARISONS = [
    (2019, 8987347, 23721610.38, 14734263.38),
    (2020, 19001820, 56022436.79, 37020616.79),
    (2021, -69074104, 4202402.23, 73276506.23),
    (2022, -9835543, 9687985.16, 19523528.16),
    (2023, -14880900, -67836476.38, -52955576.38),
]


def synthetic_export(conn):
    conn.executescript("""
        CREATE TABLE messwerte(bereich, kennzahl, jahr, stand, hundertstel, fassung, quelle, fundstelle);
        CREATE TABLE vorgaenge(id);
        CREATE TABLE dokumente(id);
    """)

    def point(name, year, stage, value, area=hh.TOTAL, version="IKVS", source="fixture"):
        conn.execute("INSERT INTO messwerte VALUES (?,?,?,?,?,?,?,?)",
                     (area, name, year, stage, round(value * 100), version, source, 1))

    for year, plan, actual, _ in COMPARISONS:
        point(hh.RESULT, year, "Planvorlage", plan)
        point(hh.RESULT, year, "Ist", actual, version="2026/0267")
    point(hh.RESULT, 2023, "Ist", 123456, version="2025/0260")
    for year, stage in [(2023, hh.PRELIM), (2025, "Ansatz"), (2026, "Ansatz"), (2029, hh.FORECAST)]:
        for name, value in [(hh.INVEST, 10), (hh.OPERATING, 90), (hh.METRICS["finanzierungssaldo"], 8.94),
                            (hh.REVENUE, 200), (hh.METRICS["zinsen"], 4.69), (hh.RESULT, 12)]:
            point(name, year, stage, value)
        if year != 2025:
            point("Steuerquote [%]", year, stage, 50)
        for code in range(1, 17):
            for name in (hh.REVENUE, hh.EXPENSE, hh.RESULT, hh.INVEST):
                point(name, year, stage, code, area=f"{code:02} - Testbereich")
    for name in ("ordentliche_ertraege", "ordentliche_aufwendungen"):
        point(hh.METRICS[name], 2026, "Ansatz", 100)
    for name in ("Personalaufwandsquote", "Aufwandsdeckungsgrad"):
        point(name, 2024, hh.CONTROL, 20)
    point("Aufwanddeckungsgrad [%]", 2026, "Ansatz", 90)
    for year in range(2026, 2030):
        for name, value in [("A", -1), ("B", -5), ("Gesamtsaldo Investitionen", -6)]:
            point(name, year, "Ansatz" if year == 2026 else hh.FORECAST, value, source=hh.PROJECT_SOURCE)
    return hh.summary(conn)


class HaushaltTests(unittest.TestCase):
    def check_export(self, data):
        areas = data["produktbereiche"]
        self.assertEqual(sorted(r["code"] for r in areas), [f"{i:02}" for i in range(1, 17)])
        self.assertNotIn(hh.TOTAL, [r["bereich"] for r in areas])
        self.assertEqual([(r["year"], r["plan_value"], r["ist_value"], r["diff_eur"])
                          for r in data["plan_vs_ist"]], COMPARISONS)
        projects = data["investitionen"]
        self.assertTrue(projects)
        self.assertNotIn("Gesamtsaldo Investitionen", [r["name"] for r in projects])
        sums = [abs(r["sum_2026_2029"]) for r in projects]
        self.assertEqual(sums, sorted(sums, reverse=True))
        indicators = {i["nr"]: i for i in data["sdg16_type_ii"]}
        for nr, value in [(93, 8.94), (94, 4.69)]:
            i = indicators[nr]
            self.assertEqual((i["sdg"], i["latest_ist_year"], i["latest_ist_stage"], i["latest_ist_value"]),
                             (16, 2023, hh.PRELIM, value))
        self.assertNotIn(2025, [p["year"] for p in indicators[94]["series"]])

    def test_synthetic_database(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            data = synthetic_export(conn)
        self.check_export(data)
        self.assertEqual(data["plan_vs_ist"][-1]["ist_version"], "2026/0267")
        self.assertEqual([(p["name"], p["sum_2026_2029"]) for p in data["investitionen"]],
                         [("B", -20), ("A", -4)])

    def test_published_export(self):
        self.check_export(json.loads(EXPORT.read_text(encoding="utf-8")))

    def test_sdg_enrichment(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "sdg.sqlite"
            raw = sdg.load_raw()
            extra = sdg.load_extra()
            sdg.write_db(db, raw, extra)
            data = sdg.kpi_summary(db, raw, extra)
        self.assertEqual(data["overview"]["type_ii_local_filled_count"], 2)
        filled = {g["nr"]: g["local_value"] for g in data["type_ii_gaps"] if g.get("local_value") is not None}
        self.assertEqual(filled, {93: 8.94, 94: 4.69})
