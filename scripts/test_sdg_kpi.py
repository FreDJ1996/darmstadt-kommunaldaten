#!/usr/bin/env python3
"""Offline-Tests für sync_sdg_kpi.py."""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_sdg_kpi as mod  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sdg" / "sample_export.json"


FIXTURE_IDS = {96, 260, 230}
FIXTURE_META = {iid: mod.INDICATOR_META[iid] for iid in FIXTURE_IDS}


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}
        self.text = json.dumps(payload) if isinstance(payload, dict) else str(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, response):
        self._response = response

    def get(self, *args, **kwargs):
        return self._response


class SdgKpiTests(unittest.TestCase):
    def test_normalize_and_export_from_fixture(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        payload["years"].reverse()
        for row in payload["data"]["indicators"]:
            for series in row["regionYearValues"]:
                series.reverse()
        payload["data"]["indicators"][0]["regionYearValues"][1][0] = None
        payload["indicatorsAndTopics"][0]["indicators"][0]["decimalPlaces"] = 0
        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "sdg"
            with patch.object(mod, "OUT_DIR", out_dir), patch.dict(mod.INDICATOR_META, FIXTURE_META, clear=True):
                mod.snapshot(session=FakeSession(FakeResponse(payload)))
                mod.export_kpi()

                summary = json.loads((out_dir / "kpi_summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["overview"]["indicator_count"], 3)
                self.assertEqual(summary["overview"]["improved_5y_count"], 2)
                self.assertEqual(summary["overview"]["worsened_5y_count"], 0)
                self.assertEqual(summary["overview"]["better_than_hessen_count"], 1)
                self.assertEqual(summary["overview"]["worse_than_hessen_count"], 1)
                self.assertEqual(summary["years"], [2019, 2024])
                self.assertEqual(summary["overview"]["hessian_cities_ranked_count"], 1)
                self.assertEqual(summary["overview"]["hessian_cities_top2_count"], 1)

                by_id = {row["id"]: row for row in summary["indicators"]}
                overview = summary["overview"]
                self.assertEqual(overview["catalog_type_i_missing"], 9)
                self.assertEqual(overview["catalog_type_ii_total"], 38)
                self.assertEqual(overview["catalog_type_i_live"], 3)
                self.assertEqual(overview["bnk_core_live_count"], 0)
                self.assertEqual(overview["bnk_recommended_live_count"], 1)
                self.assertEqual(len(summary["missing_type_i"]), 9)
                self.assertEqual(len(summary["type_ii_gaps"]), 38)
                self.assertEqual(len(summary["index_questionnaires"]), 6)
                self.assertEqual({g["nr"] for g in summary["type_ii_gaps"] if g["is_index"]},
                                 {q["nr"] for q in summary["index_questionnaires"]})
                for group in summary["by_sdg"]:
                    for field, rows in (("type_i_missing_count", "missing_type_i"),
                                        ("type_ii_gap_count", "type_ii_gaps")):
                        self.assertEqual(group[field], sum(r["sdg"] == group["sdg"] for r in summary[rows]))
                fields = ("catalog_nr", "unterziel", "bnk_status", "v4_change")
                self.assertEqual({wid: tuple(row[f] for f in fields) for wid, row in by_id.items()}, {
                    96: (2, "1.3.2", "none", "unveraendert"),
                    260: (32, "7.a.2", "empfohlen", "angepasst"),
                    230: (47, "11.1.1", "none", "unveraendert"),
                })
                self.assertEqual(by_id[96]["decimal_places"], 0)
                self.assertEqual(by_id[96]["hessian_city_count"], 4)
                # Kinderarmut: 20.4 -> 18.2 (lower is better => improved), Hessen 15.0 (worse), Rank 1 (lowest of 4 cities)
                self.assertEqual(by_id[96]["trend_5y"], "improved")
                self.assertEqual(by_id[96]["vs_hessen"], "worse")
                self.assertEqual(by_id[96]["hessian_rank"], 1)

                # Ladesäuleninfrastruktur: 0.5 -> 2.8 (higher is better => improved), Hessen 1.5 (better), Rank 1 (highest of 5 cities)
                self.assertEqual(by_id[260]["trend_5y"], "improved")
                self.assertEqual(by_id[260]["vs_hessen"], "better")
                self.assertEqual(by_id[260]["hessian_rank"], 1)

                # Wohnfläche: neutral
                self.assertEqual(by_id[230]["trend_5y"], "neutral")
                self.assertIsNone(by_id[230]["hessian_rank"])

                db = out_dir.with_suffix(".sqlite")
                with sqlite3.connect(db) as conn:
                    obs_count = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
                    self.assertEqual(obs_count, 3 * 7 * 2 - 1)

    def test_extra_election_calendar_and_missing_connectors(self):
        import sync_sdg_extra as extra

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "sdg"
            out.mkdir()
            election = out / "nr_96.csv"
            election.write_text("jahr;wahlberechtigte;waehler_innen\n2026;1000;630\n2021;1000;500\n")
            with patch.object(mod, "OUT_DIR", out), patch.object(extra, "OUT_DIR", out), \
                    patch.object(extra, "fetch", side_effect=extra.requests.ConnectionError("offline")), \
                    patch.dict("os.environ", {}, clear=True):
                extra.sync(out, {}, dry_run=True)
                self.assertFalse((out / "extra_type_i.json").exists())
                extra.sync(out, {}, dry_run=False)
                raw = mod.normalize_payload(json.loads(FIXTURE.read_text()), expected_ids=FIXTURE_IDS)
                db = out.with_suffix(".sqlite")
                (out / "runs.jsonl").touch()
                mod.write_db(db, raw)
                summary = mod.kpi_summary(db, raw)
                entry = next(i for i in summary["indicators"] if i["id"] == 10096)
                self.assertEqual(entry["source_kind"], "extra")
                self.assertEqual(entry["series"]["years"], [2021, 2026])
                self.assertEqual((entry["latest_year"], entry["darmstadt_latest"]), (2026, 63))
                self.assertEqual(entry["trend_5y"], "improved")
                self.assertIsNone(entry["vs_hessen"])
                self.assertIsNone(entry["hessian_rank"])
                self.assertEqual(summary["overview"]["catalog_type_i_extra_live"], 1)
                self.assertEqual(summary["overview"]["catalog_type_i_missing"], 8)
                self.assertEqual(summary["by_sdg"][15]["type_i_missing_count"], 0)
                with sqlite3.connect(db) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT year, value FROM observations WHERE indicator_id=10096 ORDER BY year"
                    ).fetchall(), [(2021, 50), (2026, 63)])

    def test_catalog_mapping(self):
        self.assertEqual(mod.INDICATOR_META[255][0], 11)

    def test_partial_exports(self):
        payload = json.loads(FIXTURE.read_text())
        with self.assertRaises(mod.Incomplete):
            mod.normalize_payload(payload)
        payload["data"]["regions"].pop()
        for row in payload["data"]["indicators"]:
            row["regionYearValues"].pop()
        with self.assertRaises(mod.Incomplete):
            mod.normalize_payload(payload, expected_ids=FIXTURE_IDS)

    def test_malformed_export(self):
        for field, values in (
            ("years", [[2019, 2019], [2019.5, 2024]]),
            ("matrix", [None, "invalid"]),
            ("series", [None, "12", [1, "invalid"], [1, float("nan")], [float("inf"), 2]]),
            ("decimalPlaces", ["invalid", -1, 1.5]),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    payload = json.loads(FIXTURE.read_text())
                    row = payload["data"]["indicators"][0]
                    if field == "years":
                        payload["years"] = value
                    elif field == "matrix":
                        row["regionYearValues"] = value
                    elif field == "series":
                        row["regionYearValues"][0] = value
                    else:
                        payload["indicatorsAndTopics"][0]["indicators"][0][field] = value
                    with self.assertRaises(mod.Incomplete):
                        mod.normalize_payload(payload, expected_ids=FIXTURE_IDS)

    def test_barrier_and_missing_mapping_errors(self):
        with self.assertRaises(mod.Barrier):
            mod.fetch_export(session=FakeSession(FakeResponse("blocked", status_code=403)))

        bad = json.loads(FIXTURE.read_text(encoding="utf-8"))
        bad["data"]["indicators"][0]["id"] = 999999
        with self.assertRaises(mod.Incomplete):
            mod.normalize_payload(bad)

    def test_dry_run_writes_nothing(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "sdg"
            with patch.object(mod, "OUT_DIR", out_dir), patch.dict(mod.INDICATOR_META, FIXTURE_META, clear=True):
                mod.snapshot(dry_run=True, session=FakeSession(FakeResponse(payload)))
                self.assertFalse(out_dir.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
