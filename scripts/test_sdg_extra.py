"""Offline-Tests für die zusätzlichen Typ-I-Zeitreihen."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_sdg_extra as mod


WAHL = b"Jahr;Waehler_innen;Wahlberechtigte\n2021;30;40\n2016;20;40\n"


def make_uba_zip(encoding="utf-8"):
    stamm = (
        "Messstellennummer;Gemeinde (laut Koordinaten);Bundesland\n"
        "S1;Darmstadt;Hessen\n"
        "S2;Darmstadt;Hessen\n"
        "S3;Wiesbaden;Hessen\n"
        "S4;München;Bayern\n"
    )
    werte = (
        "Messstellennummer;Bundesland;Parameteralias - Parameteralias;Messung - Probenahmedatum;"
        "Grundwassermesswert - Messwert;Grundwassermesswert - Bestimmungsgrenze\n"
        "S1;Hessen;Nitrat;2023-05-01;10,0;2,0\n"
        "S1;Hessen;Nitrat;2023-11-01;14,0;2,0\n"
        "S2;Hessen;Nitrat;2023-06-01;;4,0\n"
        "S2;Hessen;Chlorid;2023-06-01;99,0;1,0\n"
        "S3;Hessen;Nitrat;2023-07-01;30,0;2,0\n"
        "S4;Bayern;Nitrat;2024-02-01;50,0;2,0\n"
    )
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("2026-02-18_EUA_Messnetz_Grundwasser/2026-02-18_GW_Stammdaten.csv", stamm.encode(encoding))
        archive.writestr("2026-02-18_EUA_Messnetz_Grundwasser/2026-02-18_GW_Messwerte.csv", werte.encode(encoding))
    return buf.getvalue()


class ExtraTests(unittest.TestCase):
    def test_wahlen(self):
        data = WAHL + b"2011;;40\n2006;10;0\n2001;/;50\n"
        self.assertEqual(mod.parse(96, data), ([2016, 2021], {"darmstadt": [50, 75]}))
        for row in (b"2020;abc;40", b"unbekannt;20;40", b"2016;10;40"):
            with self.subTest(row=row), self.assertRaises(ValueError):
                mod.parse(96, WAHL + row)

    def test_regionaldatenbank(self):
        cases = [
            (7, "41141-04-02-4", "Oeko_Betriebe__Anzahl", "Alle_Betriebe__Anzahl", 25),
            (20, "22541-01-04-4", "Genehmigte_Plätze__Anzahl", "Pädagogisches_Personal_VZÄ__Anzahl", 0.25),
            (46, "22311-01-02-4", "Reine_Wohngeldhaushalte__Anzahl", "Haushalte_insgesamt__Anzahl", 25),
            (65, "43531-01-02-4", "Energieverbrauch__GJ", "Erwerbstätige_am_Arbeitsort__Anzahl", 0.07),
        ]
        for nr, table, numerator, denominator, expected in cases:
            with self.subTest(nr=nr), patch.dict(os.environ, {"REGIONALSTATISTIK_TOKEN": "token"}, clear=True):
                session = Mock()
                fixture = f"Zeit;1_Auspraegung_Code;A__{numerator};B__{denominator}\n2020;06411;36;144\n"
                session.post.return_value.content = fixture.encode()
                self.assertEqual(mod.parse(nr, mod.fetch(nr, session)), ([2020], {"darmstadt": [expected]}))
                args, kwargs = session.post.call_args
                self.assertEqual(args, (mod.GENESIS,))
                self.assertEqual(kwargs["data"]["name"], table)
                self.assertEqual(kwargs["data"]["format"], "ffcsv")
                self.assertEqual(kwargs["headers"], {"username": "token", "password": ""})

    def test_regionaldatenbank_umlaut_und_ags8(self):
        with patch.dict(os.environ, {"REGIONALSTATISTIK_TOKEN": "token"}, clear=True):
            session = Mock()
            fixture = "Zeit;1_Ausprägung_Code;A__Oeko_Betriebe__Anzahl;B__Alle_Betriebe__Anzahl\n2021;06411000;12;60\n"
            session.post.return_value.content = fixture.encode("utf-8")
            self.assertEqual(mod.parse(7, mod.fetch(7, session)), ([2021], {"darmstadt": [20.0]}))

    def test_genesis_flat_nr7_nr20_nr65(self):
        def zip_csv(name, text):
            buf = io.BytesIO()
            with ZipFile(buf, "w") as archive:
                archive.writestr(name, text.encode("utf-8"))
            return buf.getvalue()

        nr7 = zip_csv(
            "41141-04-02-4_de_flat.csv",
            "statistics_code;statistics_label;time_code;time_label;time;1_variable_code;1_variable_label;"
            "1_variable_attribute_code;1_variable_attribute_label;value;value_unit;value_variable_code;value_variable_label\n"
            "41141;Agrar;JAHR;Jahr;2020;KREISE;Kreise;06411;Darmstadt;3;Anzahl;BTR021;Landwirtschaftl. Betriebe mit ökolog. Viehhaltung\n"
            "41141;Agrar;JAHR;Jahr;2020;KREISE;Kreise;06411;Darmstadt;15;Anzahl;BTR034;Landwirtschaftliche Betriebe mit Viehhaltung\n"
            "41141;Agrar;JAHR;Jahr;2020;KREISE;Kreise;06411;Darmstadt;125;GV;VIE004;Ökologisch bewirtschafteter Viehbestand\n"
            "41141;Agrar;JAHR;Jahr;2020;KREISE;Kreise;06411;Darmstadt;6;Anzahl;BTR020;Landwirtschaftl. Betriebe mit ökolog. Landbau\n"
            "41141;Agrar;JAHR;Jahr;2020;KREISE;Kreise;06411;Darmstadt;30;Anzahl;BTR001;Landwirtschaftliche Betriebe\n",
        )
        self.assertEqual(mod.parse(7, nr7), ([2020], {"darmstadt": [20.0]}))

        nr20 = zip_csv(
            "22541-01-04-4_de_flat.csv",
            "statistics_code;statistics_label;time_code;time_label;time;1_variable_code;1_variable_label;"
            "1_variable_attribute_code;1_variable_attribute_label;2_variable_code;2_variable_label;"
            "2_variable_attribute_code;2_variable_attribute_label;value;value_unit;value_variable_code;value_variable_label\n"
            "22541;Kita;STAG;Stichtag;2026-03-01;KREISE;Kreise;06411;Darmstadt;;;;;75;Anzahl;KIN004;Einrichtungen\n"
            "22541;Kita;STAG;Stichtag;2026-03-01;KREISE;Kreise;06411;Darmstadt;;;;;1374;Anzahl;RZVPB1;Rechn.Zahl d.Vollzeitstellen i.pädagogisch.Bereich\n"
            "22541;Kita;STAG;Stichtag;2026-03-01;KREISE;Kreise;06411;Darmstadt;;;;;8470;Anzahl;PLZ005;Genehmigte Plätze\n",
        )
        self.assertEqual(mod.parse(20, nr20), ([2026], {"darmstadt": [6.16]}))

        nr65 = zip_csv(
            "43531-01-02-4_de_flat.csv",
            "statistics_code;statistics_label;time_code;time_label;time;1_variable_code;1_variable_label;"
            "1_variable_attribute_code;1_variable_attribute_label;2_variable_code;2_variable_label;"
            "2_variable_attribute_code;2_variable_attribute_label;value;value_unit;value_variable_code;value_variable_label\n"
            "43531;Energie;JAHR;Jahr;2024;KREISE;Kreise;06411;Darmstadt;ENRNW1;Energieträger;ENRGTRNW3;Erdgas;999;Tsd. MJ;VBR001;Energieverbrauch (insgesamt)\n"
            "43531;Energie;JAHR;Jahr;2024;KREISE;Kreise;06411;Darmstadt;ENRNW1;Energieträger;ENRGTRNW0;insgesamt;2620338;Tsd. MJ;VBR001;Energieverbrauch (insgesamt)\n",
        )
        nr65_denom = zip_csv(
            "13312-01-05-4_de_flat.csv",
            "statistics_code;statistics_label;time_code;time_label;time;1_variable_code;1_variable_label;"
            "1_variable_attribute_code;1_variable_attribute_label;2_variable_code;2_variable_label;"
            "2_variable_attribute_code;2_variable_attribute_label;value;value_unit;value_variable_code;value_variable_label\n"
            "13312;ETR;JAHR;Jahr;2024;KREISE;Kreise;06411;Darmstadt;WZ08S3;Wirtschaftszweige;WZ08-A;Landwirtschaft;1,0;1000;ERW012;Erwerbstätige am Arbeitsort\n"
            "13312;ETR;JAHR;Jahr;2024;KREISE;Kreise;06411;Darmstadt;WZ08S3;Wirtschaftszweige;;Insgesamt;120,0;1000;ERW012;Erwerbstätige am Arbeitsort\n",
        )
        self.assertEqual(mod.parse(65, nr65, denom_data=nr65_denom), ([2024], {"darmstadt": [6.07]}))

        nr46 = zip_csv(
            "22311-01-02-4_de_flat.csv",
            "statistics_code;statistics_label;time_code;time_label;time;1_variable_code;1_variable_label;"
            "1_variable_attribute_code;1_variable_attribute_label;2_variable_code;2_variable_label;"
            "2_variable_attribute_code;2_variable_attribute_label;value;value_unit;value_variable_code;value_variable_label\n"
            "22311;Wohngeld;STAG;Stichtag;2025-12-31;REGBEZ;RegBez;064;Darmstadt;ADAWG2;Art;;Insgesamt;50150;Anzahl;WGS011;Reine Wohngeldhaushalte\n",
        )
        with self.assertRaisesRegex(ValueError, "Nenner"):
            mod.parse(46, nr46)

    def test_genesis_credentials(self):
        env = {"REGIONALSTATISTIK_USER": "user", "REGIONALSTATISTIK_PASSWORD": "pass"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(mod.genesis_headers(), {"username": "user", "password": "pass"})
            os.environ["REGIONALSTATISTIK_TOKEN"] = "token"
            self.assertEqual(mod.genesis_headers(), {"username": "token", "password": ""})

    def test_messstellen(self):
        data = (b"messstelle;ags;jahr;nitrat_mg_l\nA;06411;2020;2\nA;06411;2020;4\n"
                b"B;06411;2020;9\nA;06411;2021;7\nC;06412;2020;12\n")
        self.assertEqual(mod.parse(27, data), ([2020, 2021], {"darmstadt": [6, 7], "frankfurt-am-main": [12, None]}))

    def test_uba_multi_csv_zip(self):
        # S1=12.0, S2=2.0 (LOD/2) -> DA 2023=(12+2)/2=7.0; Hessen 2023=(12+2+30)/3=14.67; DE 2024=50.0
        for encoding in ("utf-8", "cp1252"):
            with self.subTest(encoding=encoding):
                years, values = mod.parse(27, make_uba_zip(encoding))
                self.assertEqual(years, [2023, 2024])
                self.assertEqual(values, {
                    "darmstadt": [7.0, None],
                    "deutschland": [14.67, 50.0],
                    "hessen": [14.67, None],
                    "wiesbaden": [30.0, None],
                })

    def test_inkar(self):
        self.assertEqual(mod.parse(53, b"ags;2022;2020\n06411;340;410\n"),
                         ([2020, 2022], {"darmstadt": [410, 340]}))

    def test_gewaesser(self):
        data = b"ags;jahr;zustand;laenge_km\n06411;2022;gut;3\n06411;2022;3;1\n"
        self.assertEqual(mod.parse(82, data), ([2022], {"darmstadt": [75]}))

    def test_ioer(self):
        session = Mock()
        properties = {"ags": "06411", "jahr": 2023, "U04RG": "12,5"}
        session.get.return_value.content = json.dumps({"features": [{"properties": properties}]}).encode()
        with patch.dict(os.environ, {"IOER_API_KEY": "a/b", "IOER_WFS_URL": "https://monitor.ioer.de/wfs?key={key}"}):
            self.assertEqual(mod.parse(86, mod.fetch(86, session)), ([2023], {"darmstadt": [12.5]}))
            session.get.assert_called_once_with("https://monitor.ioer.de/wfs?key=a%2Fb", timeout=60, allow_redirects=False)

    def test_unsichere_wfs_url(self):
        for url in ("http://monitor.ioer.de/{key}", "https://ioer.de.example.org/{key}"):
            session = Mock()
            with self.subTest(url=url), patch.dict(os.environ, {"IOER_WFS_URL": url}), self.assertRaises(ValueError):
                mod.fetch(86, session)
            session.get.assert_not_called()

    def test_zip(self):
        for count in (0, 1, 2):
            with self.subTest(count=count):
                buf = io.BytesIO()
                with ZipFile(buf, "w") as archive:
                    archive.writestr("README.txt", "Metadaten")
                    for i in range(count):
                        archive.writestr(f"{i}.csv", WAHL)
                if count == 1:
                    self.assertEqual(mod.parse(96, buf.getvalue()), mod.parse(96, WAHL))
                else:
                    with self.assertRaises(ValueError):
                        mod.parse(96, buf.getvalue())

    def test_sync_ohne_keys_und_mit_abrufausfall(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True), patch.object(
            mod, "OUT_DIR", Path(tmp)
        ), patch.object(mod.requests, "Session") as factory, redirect_stdout(io.StringIO()):
            session = factory.return_value.__enter__.return_value
            uba_zip = make_uba_zip()

            def fake_get(url, timeout=30):
                resp = Mock()
                resp.content = uba_zip if url == mod.URLS[27] else WAHL
                return resp

            session.get.side_effect = fake_get
            imports = Path(tmp) / "imports"
            imports.mkdir()
            (imports / "nr_53.csv").write_bytes(b"ags;2022\n06411;500\n")
            self.assertEqual(mod.sync(imports, {}, False), 0)
            target = Path(tmp) / "extra_type_i.json"
            original = target.read_bytes()
            status = {c["nr"]: c["status"] for c in json.loads(original)["connectors"]}
            self.assertEqual(status, {7: "token_required", 20: "token_required", 27: "live",
                                      46: "token_required", 53: "imported", 65: "token_required",
                                      82: "import_available", 86: "token_required", 96: "live"})
            self.assertEqual([call.args[0] for call in session.get.call_args_list], [mod.URLS[27], mod.URLS[96]])
            session.post.assert_not_called()
            session.get.side_effect = mod.requests.ConnectionError()
            with self.assertRaises(ValueError):
                mod.sync(imports, {}, False)
            self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
