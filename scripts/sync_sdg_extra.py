#!/usr/bin/env python3
"""Zusätzliche Typ-I-Zeitreihen synchronisieren.

Lokale CSV-Dateien enthalten einen Indikator in der angegebenen Einheit:
year;region;value, jahr;darmstadt;hessen;... oder AGS mit Jahresspalten.
Regionaltabellen können Zähler und Nenner in derselben Zeile enthalten.
UBA: messstelle;ags;jahr;nitrat_mg_l (EUA-Messnetz).
BfG: ags;jahr;zustand;laenge_km (auf Gebietsgrenzen zugeschnitten).
IÖR: U04RG als CSV oder GeoJSON. Für den registrierten WFS-Export
IOER_WFS_URL auf die GetFeature-URL mit {key} als Schlüsselplatzhalter setzen.
"""
import argparse
import codecs
from collections import defaultdict
import csv
from datetime import datetime, timezone
import io
import itertools
import json
import math
import os
from pathlib import Path
import re
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit
from zipfile import ZipFile

import requests

from sync_sdg_kpi import BERLIN, CATALOG, OUT_DIR, write_json

GENESIS = "https://www.regionalstatistik.de/genesisws/rest/2020/data/tablefile"
TABLES = {7: "41141-04-02-4", 20: "22541-01-04-4", 46: "22311-01-02-4", 65: "43531-01-02-4"}
DENOM_TABLES = {65: "13312-01-05-4"}
URLS = {
    27: "https://gis.uba.de/daten/6911e5c7-1123-49aa-8ca9-8a9c57e627c2_csv.zip",
    53: "https://www.inkar.de/", 82: "https://geoportal.bafg.de/",
    86: "https://monitor.ioer.de/monitor_api",
    96: "https://opendata.darmstadt.de/sites/default/files/Kommunalwahlen%20Zeitreihe_0.csv",
}
LABELS = {27: "UBA EUA-Messnetz", 53: "INKAR", 82: "BfG WRRL", 86: "IÖR U04RG", 96: "Open Data Darmstadt"}
UNITS = {7: "%", 20: "Plätze/VZÄ", 27: "mg/l", 46: "%", 53: "m", 65: "MWh/Erwerbst.", 82: "%", 86: "%", 96: "%"}
REGIONS = {"06411": "darmstadt", "06412": "frankfurt-am-main", "06413": "offenbach-am-main",
           "06414": "wiesbaden", "06611": "kassel", "06": "hessen", "dg": "deutschland"}
# FFCSV metric labels are between double underscores, followed by their unit.
COMPONENTS = {
    7: (r"^oeko_betriebe$|betriebe.*(?:ökolog|oekolog)", r"^(?:alle_|landwirtschaftliche_)betriebe$|betriebe_insgesamt"),
    20: (r"genehmigte_plätze|genehmigte_plaetze", r"(pädagogisch|paedagogisch).*?(vzä|vzae|vollzeitäquivalent)"),
    46: (r"reine_wohngeldhaushalte", r"^(alle_haushalte|haushalte_insgesamt)$"),
    65: (r"energieverbrauch", r"erwerbstätige_am_arbeitsort|erwerbstaetige_am_arbeitsort"),
}


UBA_CITIES = {"darmstadt", "frankfurt-am-main", "offenbach-am-main", "wiesbaden", "kassel"}


def region(value):
    key = str(value).strip().lower().replace(" ", "-")
    if key in REGIONS:
        return REGIONS[key]
    if re.fullmatch(r"\d{8,12}", key) and key[:5] in REGIONS and set(key[5:]) == {"0"}:
        return REGIONS[key[:5]]
    return key if key in REGIONS.values() else None


def number(value):
    text = str(value).strip()
    if text in ("", "-", ".", "...", "/", "x", "None"):
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    result = float(text)
    if not math.isfinite(result):
        raise ValueError(f"Ungültiger Zahlenwert {value!r}")
    return result


def ratio(numerator, denominator, scale):
    a, b = number(numerator), number(denominator)
    if a is not None and b:
        return round(a / b * scale, 2)
    return None


def regional_value(nr, row):
    parts = []
    for pattern in COMPONENTS[nr]:
        matches = []
        for field in row:
            pieces = field.split("__")
            label = pieces[1] if len(pieces) >= 3 else field
            if re.search(pattern, label) and not field.endswith(("qualitaet", "qualitätskennzeichen")):
                matches.append(field)
        if len(matches) != 1:
            raise ValueError(f"Nr. {nr}: eindeutige Zähler-/Nennerspalten oder vorberechneten value angeben")
        parts.append(matches[0])
    factor = 100 if nr in (7, 46) else 1
    if nr == 65:
        energy_col = parts[0]
        if energy_col.endswith(("__gj", "_gj")):
            factor = 1 / 3.6
        elif not energy_col.endswith(("__mwh", "_mwh")):
            raise ValueError("Energieeinheit GJ oder MWh angeben")
    return ratio(row[parts[0]], row[parts[1]], factor)


def zip_csv_encoding(archive, member):
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    with archive.open(member) as raw:
        try:
            while chunk := raw.read(65536):
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
            return "utf-8-sig"
        except UnicodeDecodeError:
            return "cp1252"


def iter_zip_csv(archive, member):
    encoding = zip_csv_encoding(archive, member)
    with archive.open(member) as raw:
        first = raw.readline()
    delimiter = ";" if b";" in first else ","
    with archive.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding=encoding, newline="")
        yield from csv.DictReader(text, delimiter=delimiter)


def parse_uba_zip(data):
    with ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        stamm = next((p for p in names if p.endswith("GW_Stammdaten.csv")), None)
        werte = next((p for p in names if p.endswith("GW_Messwerte.csv")), None)
        if not (stamm and werte):
            raise ValueError("UBA-ZIP muss GW_Stammdaten.csv und GW_Messwerte.csv enthalten")
        station_regions = {}
        for row in iter_zip_csv(archive, stamm):
            station = (row.get("Messstellennummer") or "").strip()
            if not station:
                continue
            slugs = ["deutschland"]
            if (row.get("Bundesland") or "").strip().lower() == "hessen":
                slugs.append("hessen")
            city = region((row.get("Gemeinde (laut Koordinaten)") or "").split(",")[0])
            if city in UBA_CITIES:
                slugs.append(city)
            station_regions[station] = slugs
        sites = defaultdict(lambda: defaultdict(list))
        for row in iter_zip_csv(archive, werte):
            if (row.get("Parameteralias - Parameteralias") or "").strip().lower() != "nitrat":
                continue
            station = (row.get("Messstellennummer") or "").strip()
            datum = (row.get("Messung - Probenahmedatum") or "").strip()
            if not station or len(datum) < 4 or not datum[:4].isdigit():
                continue
            value = number(row.get("Grundwassermesswert - Messwert") or "")
            if value is None:
                lod = number(row.get("Grundwassermesswert - Bestimmungsgrenze") or "")
                if lod is not None:
                    value = lod / 2
            if value is None:
                continue
            slugs = station_regions.get(station)
            if slugs is None:
                slugs = ["deutschland"]
                if (row.get("Bundesland") or "").strip().lower() == "hessen":
                    slugs.append("hessen")
            year = int(datum[:4])
            for slug in slugs:
                sites[(year, slug)][station].append(value)
    observations = {
        (year, slug): round(mean(mean(samples) for samples in stations.values()), 2)
        for (year, slug), stations in sites.items()
    }
    regions = sorted({slug for _, slug in observations})
    if "darmstadt" not in regions:
        raise ValueError("Nr. 27: kein Darmstädter Wert")
    years = sorted({year for year, _ in observations})
    return years, {slug: [observations.get((year, slug)) for year in years] for slug in regions}


def read_rows(data):
    if data.startswith(b"PK"):
        with ZipFile(io.BytesIO(data)) as archive:
            files = [p for p in archive.namelist() if p.lower().endswith(".csv")]
            if len(files) != 1:
                raise ValueError("ZIP muss genau eine Indikator-CSV enthalten")
            data = archive.read(files[0])
    if data.lstrip().startswith(b"{"):
        return (f["properties"] for f in json.loads(data)["features"])
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    first = text.partition("\n")[0]
    return csv.DictReader(io.StringIO(text), delimiter=";" if ";" in first else ",")


def parse_year(value):
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    match = re.fullmatch(r"(\d{4})(?:-\d{2}-\d{2})?", text)
    if not match:
        raise ValueError(f"Ungültiges Jahr {value!r}")
    return int(match.group(1))


def is_total_dim(nr, row, idx):
    code = (row.get(f"{idx}_variable_attribute_code") or "").strip()
    label = (row.get(f"{idx}_variable_attribute_label") or "").strip().lower()
    return code == "" or label == "insgesamt" or (nr == 65 and code == "ENRGTRNW0")


def parse_genesis_flat(nr, rows, denom_rows=None):
    if nr == 46:
        raise ValueError("Nr. 46: Tabelle 22311-01-02-4 enthält keinen Nenner (Haushalte insgesamt)")
    nums = {}
    dens = {}
    for raw in rows:
        row = {k.strip().lower().replace(" ", "_"): v for k, v in raw.items() if k}
        slug = region(row.get("1_variable_attribute_code", ""))
        year = parse_year(row.get("time") or row.get("zeit"))
        if not (slug and year and is_total_dim(nr, row, 2) and is_total_dim(nr, row, 3)):
            continue
        val = number(row.get("value", ""))
        if val is None:
            continue
        code = (row.get("value_variable_code") or "").strip()
        label = (row.get("value_variable_label") or "").strip().lower()
        unit = (row.get("value_unit") or "").strip().lower()
        if nr == 7:
            if unit and "anzahl" not in unit:
                continue
            if any(bad in label for bad in ("vieh", "fläche", "flaeche", "bestand", "arbeitskraft")):
                continue
            if "betriebe" in label and ("ökolog" in label or "oekolog" in label):
                nums[(year, slug)] = val
            elif "betriebe" in label:
                dens[(year, slug)] = val
        elif nr == 20:
            if code == "PLZ005" or "genehmigte plätze" in label:
                nums[(year, slug)] = val
            elif code == "RZVPB1" or ("vollzeit" in label and "pädagog" in label):
                dens[(year, slug)] = val
        elif nr == 65 and (code == "VBR001" or "energieverbrauch" in label):
            if unit in ("tsd. mj", "gj"):
                val = val / 3.6
            elif unit == "mj":
                val = val / 3600
            elif unit != "mwh":
                raise ValueError(f"Nr. 65: unbekannte Energieeinheit {unit!r}")
            nums[(year, slug)] = val
    if nr == 65:
        if denom_rows is None:
            raise ValueError("Nr. 65: Nenner-Tabelle 13312-01-05-4 fehlt")
        for raw in denom_rows:
            row = {k.strip().lower().replace(" ", "_"): v for k, v in raw.items() if k}
            slug = region(row.get("1_variable_attribute_code", ""))
            year = parse_year(row.get("time") or row.get("zeit"))
            if not (slug and year and is_total_dim(nr, row, 2) and is_total_dim(nr, row, 3)):
                continue
            val = number(row.get("value", ""))
            if val is None:
                continue
            code = (row.get("value_variable_code") or "").strip()
            label = (row.get("value_variable_label") or "").strip().lower()
            unit = (row.get("value_unit") or "").strip().lower()
            if "erwerbstätige" in label or "erwerbstaetige" in label or code.startswith("ERW"):
                if "1000" in unit or "tsd" in unit:
                    val = val * 1000
                dens[(year, slug)] = val
    scale = 100 if nr == 7 else 1
    observations = {
        key: round(nums[key] / dens[key] * scale, 2)
        for key in sorted(set(nums) & set(dens))
        if dens[key] > 0
    }
    regions = sorted({slug for _, slug in observations})
    if "darmstadt" not in regions:
        raise ValueError(f"Nr. {nr}: kein Darmstädter Wert")
    years = sorted({year for year, _ in observations})
    return years, {slug: [observations.get((year, slug)) for year in years] for slug in regions}


def parse(nr, data, denom_data=None):
    if nr == 27 and data.startswith(b"PK"):
        with ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if any(p.endswith("GW_Stammdaten.csv") for p in names) and any(p.endswith("GW_Messwerte.csv") for p in names):
                return parse_uba_zip(data)
    rows_iter = iter(read_rows(data))
    first = next(rows_iter, None)
    if first is None:
        raise ValueError(f"Nr. {nr}: kein Darmstädter Wert")
    first_norm = {k.strip().lower().replace(" ", "_"): v for k, v in first.items() if k}
    if nr in TABLES and "value_variable_code" in first_norm and "value" in first_norm:
        denom_rows = read_rows(denom_data) if denom_data else None
        return parse_genesis_flat(nr, itertools.chain([first], rows_iter), denom_rows)
    observations = {}
    sites = defaultdict(lambda: defaultdict(list))
    lengths = defaultdict(list)

    def put(year, slug, value):
        if value is None:
            return
        key = (int(year), slug)
        if key in observations and observations[key] != value:
            raise ValueError(f"Widersprüchliche Werte für {key}")
        observations[key] = value

    for raw in itertools.chain([first], rows_iter):
        row = {k.strip().lower().replace(" ", "_"): v for k, v in raw.items() if k}
        year_raw = next((row[k] for k in ("year", "jahr", "zeit", "time") if k in row and row[k] not in (None, "")), None)
        year = parse_year(year_raw)
        if nr == 96 and "waehler_innen" in row:
            put(year, "darmstadt", ratio(row["waehler_innen"], row["wahlberechtigte"], 100))
            continue
        slug = next((region(v) for k, v in row.items()
                     if (k in ("region", "ags", "ars", "rs", "gebietskennziffer", "regionalschlüssel")
                         or k.endswith(("_auspraegung_code", "_ausprägung_code", "_variable_attribute_code")))
                     and region(v)), None)
        if not slug:
            for field, value in row.items():
                if region(field):
                    put(year, region(field), number(value))
            continue
        if not year:
            for field, value in row.items():
                if re.fullmatch(r"\d{4}", field):
                    put(field, slug, number(value))
            continue
        key = (year, slug)
        if nr == 27 and "messstelle" in row:
            value = number(row["nitrat_mg_l"])
            if value is not None:
                sites[key][row["messstelle"]].append(value)
            continue
        if nr == 82 and "laenge_km" in row:
            length = number(row["laenge_km"])
            if length is None or length < 0:
                raise ValueError("Segmentlänge fehlt oder ist negativ")
            lengths[key].append((length, str(row["zustand"]).lower() in ("1", "2", "sehr gut", "gut")))
            continue
        fields = ["value", "wert", "quote"]
        if nr == 86:
            fields += ["u04rg", "indikatorwert"]
        if nr == 53:
            fields += ["distanz_m"]
        col = next((k for k in fields if k in row), None)
        if col:
            value = number(row[col])
        elif nr in TABLES:
            value = regional_value(nr, row)
        else:
            raise ValueError(f"Nr. {nr}: Wertspalte fehlt")
        put(year, slug, value)
    for (year, slug), stations in sites.items():
        put(year, slug, mean(mean(samples) for samples in stations.values()))
    for (year, slug), segments in lengths.items():
        put(year, slug, ratio(sum(n for n, good in segments if good), sum(n for n, _ in segments), 100))
    regions = sorted({slug for year, slug in observations})
    if "darmstadt" not in regions:
        raise ValueError(f"Nr. {nr}: kein Darmstädter Wert")
    years = sorted({year for year, slug in observations})
    return years, {slug: [observations.get((year, slug)) for year in years] for slug in regions}


def genesis_headers():
    token = os.getenv("REGIONALSTATISTIK_TOKEN")
    if token:
        return {"username": token, "password": ""}
    user, password = os.getenv("REGIONALSTATISTIK_USER"), os.getenv("REGIONALSTATISTIK_PASSWORD")
    if user and password:
        return {"username": user, "password": password}
    return None


def fetch_table(table, session, regionalkey="06411,06412,06413,06414,06611,06,DG"):
    payload = {
        "name": table, "format": "ffcsv", "area": "all", "compress": "false", "language": "de",
    }
    if regionalkey:
        payload["regionalkey"] = regionalkey
    response = session.post(GENESIS, headers=genesis_headers(), data=payload, timeout=90, allow_redirects=False)
    response.raise_for_status()
    return response.content


def fetch(nr, session, regionalkey="06411,06412,06413,06414,06611,06,DG"):
    if nr in TABLES:
        return fetch_table(TABLES[nr], session, regionalkey=regionalkey)
    if nr == 86:
        template = os.getenv("IOER_WFS_URL", "")
        host = urlsplit(template)
        if host.scheme != "https" or not (host.hostname or "").endswith(".ioer.de") or "{key}" not in template:
            raise ValueError("IOER_WFS_URL aus dem Monitor-Export für U04RG mit {key} angeben")
        response = session.get(template.replace("{key}", quote(os.environ["IOER_API_KEY"], safe="")),
                               timeout=60, allow_redirects=False)
    else:
        response = session.get(URLS[nr], timeout=30)
    response.raise_for_status()
    return response.content


def debug_genesis_preview(nr, raw):
    """Log unzipped GENESIS CSV header and sample Darmstadt rows safely to stderr."""
    def iter_lines():
        if raw.startswith(b"PK"):
            with ZipFile(io.BytesIO(raw)) as archive:
                csv_name = next((p for p in archive.namelist() if p.lower().endswith(".csv")), None)
                if not csv_name:
                    print(f"DEBUG Nr. {nr} header: <ZIP without CSV: {archive.namelist()[:5]}>", file=sys.stderr)
                    return
                encoding = zip_csv_encoding(archive, csv_name)
                with archive.open(csv_name) as member:
                    for line in io.TextIOWrapper(member, encoding=encoding, errors="replace"):
                        yield line.rstrip("\r\n")
        else:
            for line in raw.decode("utf-8-sig", errors="replace").splitlines():
                yield line

    lines = iter_lines()
    header = next(lines, "")
    print(f"DEBUG Nr. {nr} header: {header[:500]}", file=sys.stderr)
    total = 0
    da_count = 0
    matches = []
    fallback = []
    da_vars = []
    cols = header.split(";" if ";" in header else ",")
    idx_code = cols.index("value_variable_code") if "value_variable_code" in cols else None
    idx_label = cols.index("value_variable_label") if "value_variable_label" in cols else None
    idx_unit = cols.index("value_unit") if "value_unit" in cols else None
    for line in lines:
        total += 1
        if len(fallback) < 3:
            fallback.append(line)
        low = line.lower()
        if "06411" in low or "darmstadt" in low:
            da_count += 1
            if len(matches) < 3:
                matches.append(line)
            if idx_code is not None and idx_label is not None and idx_unit is not None and len(da_vars) < 12:
                parts = line.split(";" if ";" in header else ",")
                if len(parts) > max(idx_code, idx_label, idx_unit):
                    tup = (parts[idx_code], parts[idx_label], parts[idx_unit])
                    if tup not in da_vars:
                        da_vars.append(tup)
    for row in (matches or fallback):
        print(f"DEBUG Nr. {nr} row: {row[:400]}", file=sys.stderr)
    if da_vars:
        print(f"DEBUG Nr. {nr} vars: {da_vars}", file=sys.stderr)
    print(f"DEBUG Nr. {nr} stats: total_lines={total} da_matches={da_count}", file=sys.stderr)


def sync(import_dir, overrides, dry_run):
    now = datetime.now(timezone.utc)
    result = {"generated_at_utc": now.isoformat(), "generated_at_local": now.astimezone(BERLIN).isoformat(),
              "connectors": [], "indicators": []}
    failed = []
    with requests.Session() as session:
        for ind in CATALOG["indicators"]:
            nr = ind["nr"]
            if ind["typ"] != "I" or ind["wegweiser_id"] is not None:
                continue
            stems = [f"nr_{nr}", str(nr)]
            label = LABELS.get(nr, "Regionaldatenbank")
            display_dir = Path("data/sdg/imports") if import_dir == OUT_DIR / "imports" else import_dir
            hint = f"{label}: Import {display_dir / (stems[0] + '.csv')}"
            if nr in TABLES:
                stems += [TABLES[nr], "reg_" + TABLES[nr]]
                hint += " oder REGIONALSTATISTIK_TOKEN bzw. REGIONALSTATISTIK_USER und REGIONALSTATISTIK_PASSWORD setzen"
            elif nr == 86:
                hint += " oder IOER_API_KEY und IOER_WFS_URL setzen"
            candidates = (import_dir / (s + ext) for s in stems for ext in (".csv", ".zip", ".geojson"))
            path = overrides.get(nr) or next((p for p in candidates if p.is_file()), None)
            status = "token_required" if nr in TABLES or nr == 86 else "import_available"
            connector = {"nr": nr, "sdg": ind["sdg"], "name": ind["name"], "status": status,
                         "hint": hint, "source_url": URLS.get(nr, GENESIS)}
            result["connectors"].append(connector)
            enabled = nr in (27, 96) or (nr in TABLES and genesis_headers()) or (nr == 86 and os.getenv("IOER_API_KEY"))
            if not (path or enabled):
                continue
            raw = None
            denom_raw = None
            try:
                if path:
                    years, values = parse(nr, path.read_bytes())
                elif nr in TABLES:
                    if nr in DENOM_TABLES:
                        try:
                            denom_raw = fetch_table(DENOM_TABLES[nr], session)
                        except (requests.RequestException, ValueError, OSError, KeyError):
                            denom_raw = fetch_table(DENOM_TABLES[nr], session, regionalkey=None)
                    try:
                        raw = fetch(nr, session)
                        years, values = parse(nr, raw, denom_data=denom_raw)
                    except (requests.RequestException, ValueError, OSError, KeyError):
                        raw = fetch(nr, session, regionalkey=None)
                        if nr in DENOM_TABLES:
                            denom_raw = fetch_table(DENOM_TABLES[nr], session, regionalkey=None)
                        years, values = parse(nr, raw, denom_data=denom_raw)
                else:
                    years, values = parse(nr, fetch(nr, session))
            except (requests.RequestException, ValueError, OSError, KeyError) as exc:
                if nr in TABLES and raw is not None:
                    debug_genesis_preview(nr, raw)
                if nr in DENOM_TABLES and denom_raw is not None:
                    debug_genesis_preview(f"{nr}-denom", denom_raw)
                # Request exceptions may include the WFS key in the URL.
                reason = type(exc).__name__ if isinstance(exc, requests.RequestException) else str(exc)
                connector.update(status="import_available", hint=f"{reason}. {hint}")
                failed.append(nr)
                continue
            connector.update(status="imported" if path else "live",
                             hint=f"Import {path.name}" if path else f"Live ({label})")
            result["indicators"].append({
                "id": 10000 + nr, "catalog_nr": nr, "sdg": ind["sdg"], "name": ind["name"],
                "unit": UNITS[nr], "decimal_places": 1, "better": "higher" if nr in (7, 82, 86, 96) else "lower",
                "explanation": ind["definition"], "calculation": ind["berechnung"], "source_kind": "extra",
                "source": "Wissenschaftsstadt Darmstadt (Open Data: Kommunalwahlen Zeitreihe)" if nr == 96 else ind["source_institution"],
                "years": years, "values": values,
            })
    target = OUT_DIR / "extra_type_i.json"
    if failed and target.exists():
        previous = json.loads(target.read_text())
        if any(ind["catalog_nr"] in failed for ind in previous["indicators"]):
            raise ValueError(f"Abruf/Import {failed} fehlgeschlagen. Vorhandene Zeitreihe bleibt erhalten.")
    if not dry_run:
        with TemporaryDirectory(dir=OUT_DIR) as tmp:
            stage = Path(tmp) / target.name
            write_json(stage, result)
            stage.replace(target)
    for c in result["connectors"]:
        print(c["nr"], c["status"], c["hint"])
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--import-dir", type=Path, default=OUT_DIR / "imports")
    for nr in UNITS:
        parser.add_argument(f"--import-{nr}", type=Path)
    args = parser.parse_args()
    sys.exit(sync(args.import_dir, {nr: getattr(args, f"import_{nr}") for nr in UNITS}, args.dry_run))
