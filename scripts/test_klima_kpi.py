"""Offline-Tests für Temperatur-, Luft- und Verkehrsdaten."""
import io
import json
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from scripts import sync_klima_kpi as klima


def response(body, status=200, url=klima.UBA):
    result = requests.Response()
    result.status_code = status
    result.url = url
    result.encoding = "utf-8"
    result._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    return result


HEADER = "Jahr;htemp_c;htemp_datum;ttemp_c;tt_datum;durchschnitt_t_c"
YEARS = [*range(1961, 1991), *range(2016, 2026)]


def temperature_rows():
    lines = [HEADER]
    for year in YEARS:
        avg = "9,5" if year < 2000 else "11,5"
        lines.append(f"{year};{40 if year == 2024 else 30};07.08.;"
                     f"{-20 if year == 1963 else -10};18.12.;{avg}")
    session = Mock()
    session.get.return_value = response("\n".join(lines))
    return klima.temperatures(session)


def air_response(url, *, params, timeout):
    if params["year"] == 2026:
        return response({} if params["component"] == "3" else {"data": {}})
    if params["component"] == "3":
        o3_val = {2023: 40, 2024: 36, 2025: 2}.get(params["year"], 2)
        return response({"data": [["629", 0, None, o3_val]]})
    return response({"data": [["629", 14], ["668", 23], ["999", 100]]})


class KlimaTests(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enter_patch(klima.time, "sleep")

    def enter_patch(self, obj, name, **kwargs):
        patcher = patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_temperature(self):
        rows = temperature_rows()
        result = klima.temperature_kpis(rows)
        self.assertEqual(result["recent_10y_years"], YEARS[-10:])
        self.assertEqual(result["warming_delta_c"], 2.0)
        self.assertEqual(result["ref_1961_1990_tmean"], 9.5)
        self.assertEqual(result["recent_10y_tmean"], 11.5)
        self.assertEqual(result["warmest_year"]["tmean_c"], 11.5)
        self.assertEqual(result["hottest_day"]["year"], 2024)
        self.assertEqual(result["coldest_day"]["year"], 1963)
        with self.assertRaises(klima.Incomplete):
            klima.temperature_kpis(rows[1:])

    def test_invalid_csv(self):
        row = "1961;32;07.08.;-8;18.12.;10"
        for body in ["Jahr,Wert", HEADER + "\n1961;32", HEADER + "\n" + row + "\n" + row,
                     HEADER + "\n" + row.replace("32", "NaN")]:
            with self.subTest(body=body), self.assertRaises(klima.Incomplete):
                klima.temperatures(Mock(get=Mock(return_value=response(body))))

    def test_air_balances(self):
        session = Mock()
        session.get.side_effect = air_response
        series = klima.air_series(session, 2026)
        self.assertEqual({row["year"] for row in series}, set(range(2010, 2026)))
        latest = klima.latest_air(series)
        self.assertEqual(set(latest["NO2"]["stations"]), {"629", "668"})
        ozone = latest["O3"]["stations"]["629"]
        self.assertEqual((ozone["year"], ozone["value"], ozone["days_over_120_3y"]), (2025, 2, 26.0))
        self.assertIs(ozone["eu_ok"], False)
        self.assertIs(ozone["who_ok"], True)
        session.get.side_effect = None
        session.get.return_value = response({})
        with self.assertRaises(klima.Incomplete):
            klima.air_series(session, 2026)

    def test_http_410_and_429(self):
        session = Mock()
        session.get.return_value = response("", 410)
        with self.assertRaises(requests.HTTPError):
            klima.fetch(session, klima.UBA)
        self.assertEqual(session.get.call_count, 1)
        busy = response("", 429)
        busy.headers["Retry-After"] = "2"
        success = response({"data": []})
        session.get.side_effect = [busy, success]
        self.assertIs(klima.fetch(session, klima.UBA), success)
        self.sleep.assert_called_once_with(2)
        session.get.reset_mock()
        session.get.side_effect = [busy] * 4
        with self.assertRaises(klima.Barrier):
            klima.fetch(session, klima.UBA)
        self.assertEqual(session.get.call_count, 4)

    def test_traffic_partial_failure(self):
        def page(url, **kwargs):
            if url.endswith("2024"):
                return response("", 410, url)
            return response('<html><a href="/A.ZIP">A</a><a href="' + klima.PORTAL +
                            '/A.ZIP#download">A</a><a href="b.zip">B</a><a href="c.csv">C</a></html>', url=url)
        entries = klima.audit(Mock(get=Mock(side_effect=page)), temperature_rows(), [{"year": 2025}])
        coverage = next(e["coverage"] for e in entries if e["access_status"] == "open_zip_inventory")
        self.assertEqual({k: v["zip_count"] for k, v in coverage.items()},
                         {"2022": 2, "2023": 2, "2024": None, "2025": 2, "2026": 2})
        self.assertEqual(coverage["2024"]["status"], "error")

    def test_cli_export_and_dry_run(self):
        raw = dict(timestamp_utc="2026-01-02T00:00:00Z", temperature_series=temperature_rows(),
                   air_series=klima.air_series(Mock(get=Mock(side_effect=air_response)), 2010), api_audit=[])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "klima"
            self.enter_patch(klima, "DATA", new=root)
            self.enter_patch(klima, "OUT", new=out)
            self.enter_patch(klima, "snapshot", return_value=raw)
            with patch.object(sys, "argv", ["sync", "--snapshot", "--dry-run"]), redirect_stdout(io.StringIO()):
                klima.main()
            self.assertEqual(list(root.iterdir()), [])
            with patch.object(sys, "argv", ["sync", "--snapshot", "--export-kpi"]):
                klima.main()
            summary = out / "kpi_summary.json"
            db_path = root / "klima.sqlite"
            self.assertEqual(json.loads(summary.read_text())["temperature_kpis"]["warming_delta_c"], 2)
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM temperature_series").fetchone()[0], len(YEARS))
                self.assertEqual(db.execute("SELECT value FROM air_series WHERE component='O3'").fetchone()[0], 2)
            def files():
                return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            original = files()
            raw["air_series"].append(raw["air_series"][0])
            with patch.object(sys, "argv", ["sync", "--snapshot", "--export-kpi"]), self.assertRaises(SystemExit):
                klima.main()
            self.assertEqual(files(), original)
            self.assertFalse((out / ".pending").exists())


if __name__ == "__main__":
    unittest.main()
