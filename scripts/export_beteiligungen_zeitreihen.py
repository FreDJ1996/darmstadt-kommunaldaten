#!/usr/bin/env python3
"""Zeitreihen 2008-2024 aus den Beteiligungsberichten für das Dashboard.

Liest data/beteiligungsberichte/ und schreibt data/stadtwirtschaft/zeitreihen.json.
Je Geschäftsjahr zählt der jüngste Bericht mit einer Zahl. Bei Lücken bricht das Skript ab.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SOURCE = BASE / "data" / "beteiligungsberichte"
TARGET = BASE / "data" / "stadtwirtschaft" / "zeitreihen.json"
FIRST, LAST = 2008, 2024

# Schlüssel: (einheit_id, bereich, kennzahl)
SERIES = {
    "klinikum_ergebnis": ("klinikum_darmstadt_gmbh", "guv", "jahresergebnis"),
    "klinikum_eigenkapital": ("klinikum_darmstadt_gmbh", "passiva", "eigenkapital"),
    "klinikum_eigenkapitalquote": ("klinikum_darmstadt_gmbh", "kennzahlen_bilanz", "eigenkapitalquote"),
    "mobilo_verlustuebernahme": ("heag_mobilo_gmbh", "guv", "ergebnisuebernahme"),
    "heag_bankverbindlichkeiten": ("heag_konzern", "kennzahlen_bilanz", "bankverbindlichkeiten"),
    "heag_eigenkapital": ("heag_konzern", "passiva", "eigenkapital"),
}

# Aus den Lageberichten gelesen. "suche" muss im Text des Berichts stehen, sonst bricht das Skript ab.
CONTEXT = {
    "klinikum": [
        {
            "text": "Für den Verlust 2023 nennt der Bericht vor allem die Tarifabschlüsse und den Wegfall der "
            "Corona-Ausgleichszahlungen. Dazu kamen Abschreibungen auf Forderungen und Ausleihungen an die Tochter "
            "Marienhospital von zusammen 11,3 Mio. €.",
            "quelle": "Beteiligungsbericht 2023, PDF-S. 341; 2024, PDF-S. 353",
            "suche": [(2023, "beeinträchtigt durch die Tarifabschlüsse"), (2024, "5.801 TEUR"), (2024, "5.545 TEUR")],
        },
        {
            "text": "Für 2025 erwartet das Klinikum einen höheren Verlust als 2024.",
            "quelle": "Beteiligungsbericht 2024, PDF-S. 354",
            "suche": [(2024, "Daher wird ein höheres negatives Ergebnis")],
        },
    ],
    "mobilo": [
        {
            "text": "Den Verlust trägt nicht allein die HEAG: Ihr Anteil ist seit einem Vertrag von 1995 auf "
            "12,8 Mio. € im Jahr begrenzt.",
            "quelle": "Beteiligungsbericht 2024, HEAG Holding AG, PDF-S. 487",
            "suche": [(2024, "12.782 TEUR begrenzt")],
        },
        {
            "text": "Für 2025 sind 53,0 Mio. € geplant (Plan, kein Ist), unter anderem wegen Abschreibungen und "
            "Zinsen für die neuen Straßenbahnen.",
            "quelle": "Beteiligungsbericht 2024, PDF-S. 318",
            "suche": [(2024, "-53,0 Millionen Euro geplant")],
        },
    ],
    "heag": [
        {
            "text": "2012 kaufte die HEAG 40 % der HSE (heute ENTEGA) von E.ON zurück, finanziert mit Darlehen. "
            "Die Schulden stiegen. Das Eigenkapital sank, weil der Kaufpreisaufschlag und die Anteile anderer "
            "Gesellschafter verrechnet wurden.",
            "quelle": "Beteiligungsbericht 2012, PDF-S. 70",
            "suche": [(2012, "darlehensfinanzierte Erwerb"), (2012, "von 575 Mio. EUR auf 236 Mio. EUR")],
        },
    ],
}


def to_number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def read_series() -> dict[str, list[dict]]:
    names = {key: name for name, key in SERIES.items()}
    found: dict[str, dict[int, dict]] = {name: {} for name in SERIES}
    for report in range(FIRST, LAST + 1):  # aufsteigend: der jüngste Bericht gewinnt
        with (SOURCE / "finanzdaten" / f"{report}.csv").open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                name = names.get((row["einheit_id"], row["bereich"], row["kennzahl"]))
                if not name:
                    continue
                for i in "123":
                    value = to_number(row[f"wert_{i}"])
                    if value is None or not FIRST <= int(row[f"jahr_{i}"]) <= LAST:
                        continue
                    point = {
                        "year": int(row[f"jahr_{i}"]),
                        "value": int(value) if value.is_integer() else value,
                        "bericht": report,
                        "seite_pdf": int(row["seite_pdf"]),
                    }
                    if row[f"status_{i}"]:
                        point["status"] = row[f"status_{i}"]
                    found[name][point["year"]] = point
    for name, points in found.items():
        missing = [year for year in range(FIRST, LAST + 1) if year not in points]
        if missing:
            raise SystemExit(f"{name}: Werte fehlen für {missing}")
    return {name: [points[year] for year in sorted(points)] for name, points in found.items()}


def equity_bridge(results: list[dict], equity: list[dict]) -> dict:
    """Eigenkapitaländerung = Jahresergebnis + sonstige Veränderung. Die sonstige Veränderung ist berechnet."""
    other = [
        {"year": now["year"], "value": now["value"] - before["value"] - result["value"]}
        for before, now, result in zip(equity, equity[1:], results[1:])
    ]
    return {
        "von": FIRST,
        "bis": LAST,
        "eigenkapital_anfang": equity[0]["value"],
        "summe_jahresergebnisse": sum(p["value"] for p in results[1:]),
        "summe_sonstige": sum(p["value"] for p in other),
        "eigenkapital_ende": equity[-1]["value"],
        "sonstige_veraenderung": other,
    }


def city_grant() -> dict:
    with (SOURCE / "stadtbeziehungen.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row["berichtsjahr"], row["geschaeftsjahr"], row["position"]) == (str(LAST), str(LAST), "HEAG mobilo GmbH") and row["tabelle"].startswith("Zuschüsse"):
                return {"year": LAST, "value": int(row["wert"]), "bericht": LAST, "seite_pdf": int(row["seite_pdf"])}
    raise SystemExit("Zuschuss an HEAG mobilo nicht gefunden")


def context() -> dict:
    texts: dict[int, str] = {}
    result = {}
    for key, entries in CONTEXT.items():
        for entry in entries:
            for report, phrase in entry["suche"]:
                if report not in texts:
                    path = SOURCE / "texte" / f"beteiligungsbericht_{report}.md"
                    texts[report] = " ".join(path.read_text(encoding="utf-8").split())
                if phrase not in texts[report]:
                    raise SystemExit(f"Beleg fehlt in Bericht {report}: {phrase}")
        result[key] = [{"text": e["text"], "quelle": e["quelle"]} for e in entries]
    return result


def build() -> dict:
    series = read_series()
    return {
        "quelle": "Beteiligungsberichte der Wissenschaftsstadt Darmstadt, Geschäftsjahre 2008-2024",
        "einheit": "TEUR, Eigenkapitalquote in %",
        "hinweis": "Nominale Beträge, nicht inflationsbereinigt. Je Geschäftsjahr zählt der jüngste Bericht. "
        "Der HEAG-Konzern enthält HEAG mobilo; die Reihen dürfen nicht addiert werden.",
        "series": series,
        "klinikum_bruecke": equity_bridge(series["klinikum_ergebnis"], series["klinikum_eigenkapital"]),
        "mobilo_zuschuss_stadt": city_grant(),
        "kontext": context(),
    }


def main() -> None:
    TARGET.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Geschrieben: {TARGET.relative_to(BASE)}")


if __name__ == "__main__":
    main()
