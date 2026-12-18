"""Exportiert Haushaltskennzahlen und ihre Belegstellen aus der lokalen SQLite-Datenbank."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import haushalt

TOTAL = "Gesamthaushalt"
PRELIM = "vorläufiges Ist"
FORECAST = "Finanzplanung"
CONTROL = "Jahrescontrolling"
RESULT = "Ordentliches Ergebnis"
REVENUE = "Ordentliche Erträge"
EXPENSE = "Ordentliche Aufwendungen"
INVEST = "Auszahlungen aus Investitionstätigkeit"
OPERATING = "Auszahlungen aus laufender Verwaltungstätigkeit"
PROJECT_SOURCE = "data/statistik/haushalt/ikvs_2025_2026_wichtige_investitionen.csv"
METRICS = {
    "ordentliche_ertraege": "Gesamtbetrag der ordentlichen Erträge",
    "ordentliche_aufwendungen": "Gesamtbetrag der ordentlichen Aufwendungen",
    "laufender_zahlungssaldo": "Finanzmittelsaldo aus laufender Verwaltungstätigkeit",
    "investitionsauszahlungen": INVEST,
    "zinsen": "Zinsen und ähnliche Aufwendungen",
    "finanzierungssaldo": "Saldo aus Finanzierungstätigkeit",
    "personalaufwandsquote": "Personalaufwandsquote",
    "aufwandsdeckungsgrad_controlling": "Aufwandsdeckungsgrad",
    "aufwandsdeckungsgrad_ikvs": "Aufwanddeckungsgrad [%]",
    "transferaufwandsquote_controlling": "Transferaufwandsquote",
    "transferaufwandsquote_ikvs": "Transferaufwandsquote [%]",
    "steuerertragsquote_controlling": "Steuerertragsquote",
    "steuerquote_ikvs": "Steuerquote [%]",
    "zinslastintensitaet": "Zinslastintensität",
    "sach_dienstleistungsintensitaet": "Sach- und Dienstleistungsintensität [%]",
}
NOTES = {
    "kreditfinanzierungsquote": "Saldo aus Finanzierungstätigkeit / (laufende Verwaltungsauszahlungen + Investitionsauszahlungen) × 100.",
    "zins_steuer_quote": "Zinsen und ähnliche Aufwendungen / (Ordentliche Erträge × Steuerquote / 100) × 100. Für 2023 und 2024 stammt die Steuerertragsquote aus dem Jahrescontrolling, ab 2026 die Steuerquote aus IKVS. Für 2025 fehlt die Steuerquote.",
}


def load_data(conn):
    # Aktenzeichen YYYY/NNNN sind lexikografisch sortierbar. Der letzte
    # Datensatz pro Schlüssel ersetzt ältere Fassungen einschließlich Nullwerten.
    data = defaultdict(dict)
    for area, name, year, stage, cents, version, source, location in conn.execute("""
        SELECT bereich, kennzahl, jahr, stand, hundertstel, fassung, quelle, fundstelle
        FROM messwerte ORDER BY jahr, stand, fassung, quelle, fundstelle
    """):
        data[area, name][year, stage] = dict(year=year, stage=stage,
            value=None if cents is None else cents / 100, version=version,
            source=source, location=location)
    return data


def derived(numerator, denominator, inputs):
    return dict(year=numerator["year"], stage=numerator["stage"],
                value=round(100 * numerator["value"] / denominator, 2),
                version=" + ".join(dict.fromkeys(p["version"] for p in inputs)),
                source=" + ".join(dict.fromkeys(p["source"] for p in inputs)),
                location=[{k: p[k] for k in ("source", "location")} for p in inputs])


def ratios(data):
    result = {key: [] for key in ("investitionsquote", *NOTES)}
    for key, invest in data[TOTAL, INVEST].items():
        year, stage = key
        operating = data[TOTAL, OPERATING][key]
        finance = data[TOTAL, METRICS["finanzierungssaldo"]][key]
        if all(p["value"] is not None for p in (invest, operating)):
            payouts = invest["value"] + operating["value"]
            if payouts:
                result["investitionsquote"].append(derived(invest, payouts, [invest, operating]))
                if finance["value"] is not None:
                    result["kreditfinanzierungsquote"].append(
                        derived(finance, payouts, [finance, operating, invest]))
        tax = data[TOTAL, "Steuerertragsquote"].get((year, CONTROL)) if year in (2023, 2024) else None
        if not tax or tax["value"] is None:
            tax = data[TOTAL, "Steuerquote [%]"].get(key)
        revenue = data[TOTAL, REVENUE][key]
        interest = data[TOTAL, METRICS["zinsen"]][key]
        if tax and tax["value"] and revenue["value"] and interest["value"] is not None:
            point = derived(interest, revenue["value"] * tax["value"] / 100, [interest, revenue, tax])
            point["method_note"] = NOTES["zins_steuer_quote"]
            result["zins_steuer_quote"].append(point)
    return result


def products(data):
    output = []
    for area in sorted({area for area, _ in data} - {TOTAL}):
        code, title = area.split(" - ", 1)
        row = dict(bereich=area, code=code, title=title)
        for year, stage, suffix in [(2023, PRELIM, "vorl"), (2026, "Ansatz", "ansatz"),
                                    (2029, FORECAST, "plan")]:
            for field, name in [("ertraege", REVENUE), ("aufwendungen", EXPENSE),
                                ("ergebnis", RESULT), ("invest", INVEST)]:
                if (field == "invest" and year == 2023) or (field in ("ertraege", "aufwendungen") and year == 2029):
                    continue
                row[f"{field}_{year}_{suffix}"] = data[area, name][year, stage]["value"]
        output.append(row)
    return output


def projects(data):
    output = []
    for (area, name), points in data.items():
        first = points.get((2026, "Ansatz"))
        if not first or first["source"] != PROJECT_SOURCE or name == "Gesamtsaldo Investitionen":
            continue
        years = {f"y{y}": points[y, "Ansatz" if y == 2026 else FORECAST]["value"]
                 for y in range(2026, 2030)}
        output.append(dict(name=name, bereich=area, **years, source=first["source"],
                           location=first["location"], sum_2026_2029=sum(v for v in years.values() if v is not None)))
    return sorted(output, key=lambda p: -abs(p["sum_2026_2029"]))


def comparisons(data):
    output = []
    for year in range(2019, 2024):
        row = {"year": year}
        for label, stage in [("plan", "Planvorlage"), ("ist", "Ist")]:
            point = data[TOTAL, RESULT][year, stage]
            row.update({f"{label}_{k}": point[k] for k in ("value", "version", "source")})
            for field in ("ordentliche_ertraege", "ordentliche_aufwendungen"):
                points = data[TOTAL, METRICS[field]]
                p = points.get((year, stage))
                if label == "ist" and not p:
                    p = points.get((year, PRELIM))
                if p and p["value"] is not None:
                    row[f"{field}_{label}"] = p["value"]
        row["diff_eur"] = round(row["ist_value"] - row["plan_value"], 2)
        output.append(row)
    return output


def summary(conn):
    data = load_data(conn)
    series = {key: list(data[TOTAL, name].values()) for key, name in METRICS.items()}
    results = data[TOTAL, RESULT]
    for key, stages in [("ist", ("Ist", PRELIM)), ("plan", ("Planvorlage", "Ansatz", FORECAST))]:
        series[f"ordentliches_ergebnis_{key}"] = [p for (_, s), p in results.items() if s in stages]
    series.update(ratios(data))
    ist = [p for (_, s), p in results.items() if s == "Ist"]
    ansatz = [p for (_, s), p in results.items() if s == "Ansatz"][-1]
    overview = dict(latest_ist_year=ist[-1]["year"], latest_ist_ordentliches_ergebnis=ist[-1]["value"],
                    prev_ist_year=ist[-2]["year"], prev_ist_ordentliches_ergebnis=ist[-2]["value"],
                    latest_ansatz_year=ansatz["year"], ansatz_ordentliches_ergebnis=ansatz["value"])
    for field in ("ordentliche_ertraege", "ordentliche_aufwendungen"):
        overview["ansatz_" + field] = data[TOTAL, METRICS[field]][ansatz["year"], "Ansatz"]["value"]
    for field in ("laufender_zahlungssaldo", "zinsen", "investitionsauszahlungen", "investitionsquote", *NOTES):
        for p in series[field]:
            suffix = {(2023, PRELIM): "2023_vorl", (2026, "Ansatz"): "2026_ansatz"}.get((p["year"], p["stage"]))
            if field in ("laufender_zahlungssaldo", "zinsen") and (p["year"], p["stage"]) == (2029, FORECAST):
                suffix = "2029_plan"
            if suffix:
                overview[f"{field}_{suffix}"] = p["value"]
    for field, name, year, stage in [
        ("gesamtsaldo_investitionen_2026_ansatz", "Gesamtsaldo Investitionen", 2026, "Ansatz"),
        ("personalaufwandsquote_2024_controlling", "Personalaufwandsquote", 2024, CONTROL),
        ("aufwanddeckungsgrad_2024_controlling", "Aufwandsdeckungsgrad", 2024, CONTROL),
        ("aufwanddeckungsgrad_2026_ansatz", "Aufwanddeckungsgrad [%]", 2026, "Ansatz")]:
        overview[field] = data[TOTAL, name][year, stage]["value"]

    sdg = []
    for nr, name, field in [(93, "Kreditfinanzierungsquote", "kreditfinanzierungsquote"),
                            (94, "Zins-Steuer-Quote", "zins_steuer_quote")]:
        points = series[field]
        actual = next(p for p in reversed(points) if p["stage"] in ("Ist", PRELIM))
        latest = points[-1]
        sdg.append(dict(nr=nr, sdg=16, name=name, unit="%", latest_ist_year=actual["year"],
                        latest_ist_stage=actual["stage"], latest_ist_value=actual["value"],
                        latest_year=latest["year"], latest_stage=latest["stage"], latest_value=latest["value"],
                        source=actual["source"], method_note=NOTES[field], series=points))
    total, nonnull = conn.execute("SELECT COUNT(*), COUNT(hundertstel) FROM messwerte").fetchone()
    sources = dict(messwerte_total=total, messwerte_nonnull=nonnull,
                   quellen=[r[0] for r in conn.execute("SELECT DISTINCT quelle FROM messwerte ORDER BY quelle")])
    for table in ("vorgaenge", "dokumente"):
        sources[table + "_count"] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    now = datetime.now(timezone.utc)
    return dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(ZoneInfo("Europe/Berlin")).isoformat(),
                source_summary=sources, overview=overview, series=series, plan_vs_ist=comparisons(data),
                produktbereiche=products(data), investitionen=projects(data), sdg16_type_ii=sdg)


def main():
    directory = haushalt.DB.parent / "haushalt"
    directory.mkdir(exist_ok=True)
    with closing(sqlite3.connect(haushalt.DB)) as conn:
        conn.execute("BEGIN")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='messwerte'").fetchone():
            haushalt.build(conn)
        payload = summary(conn)
    with TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "kpi_summary.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        path.replace(directory / path.name)


if __name__ == "__main__":
    main()
