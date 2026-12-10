"""Liest eindeutig zuordenbare Tabellen aus öffentlichen Mandari-PDFs."""
import csv
import json
import re
import subprocess

from sync_haushalt import CACHE, OUT, ROOT

DEST = ROOT / "data/statistik/haushalt/mandari_zeitreihen.csv"
EURO = re.compile(r"(-?[\d.]+)\s*(?:EUR|€)")
CENTS = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}")
# Geprüfte Gesamtergebnisrechnungen mit fünf Wertspalten, einschließlich Vorjahr.
ABSCHLUSS = {"8353ab72-5714-5100-8462-44683a8c042f": 2020,
             "c4dc1bb2-1275-55a2-bbb9-54c98266982c": 2022,
             "a5ce9f20-baae-5a68-b96c-269ca42db0ce": 2023}


def pages(doc, limit):
    path = CACHE / (doc["id"] + ".pdf")
    return subprocess.check_output(["pdftotext", "-layout", "-l", str(limit), path, "-"]).decode().split("\f")


def plan(doc, years):
    for page, text in enumerate(pages(doc, 10), 1):
        block = re.search(r"im ordentlichen Ergebnis\s+(.*?)im außerordentlichen Ergebnis", text, re.S | re.I)
        if not block:
            continue
        values = [EURO.findall(line) for line in block[1].splitlines() if EURO.search(line)]
        if len(values) != 3 or any(len(row) != len(years) for row in values):
            continue
        if not re.search(r"Erträge auf.*Aufwendungen auf", block[1], re.S):
            continue
        for year, (income, cost, balance) in zip(years, zip(*values)):
            income, cost, balance = (int(x.replace(".", "")) for x in (income, cost, balance))
            if "fehlbedarf von" in block[1].lower():
                balance = -abs(balance)
            for name, value in [("Gesamtbetrag der ordentlichen Erträge", income),
                                ("Gesamtbetrag der ordentlichen Aufwendungen", cost),
                                ("Ordentliches Ergebnis", balance)]:
                yield year, "Planvorlage", name, value, page
        return


def actual(doc, year):
    pending = {"Ordentliches Ergebnis", "Finanzergebnis", "Jahresergebnis"}
    for page, text in enumerate(pages(doc, 25), 1):
        for line in text.splitlines():
            for name in sorted(pending):
                if not re.match(r"^\s*\d+\s+(?:77\s+)?" + name + r"(?:\s|$)", line):
                    continue
                vals = CENTS.findall(line)
                if len(vals) == 5:
                    for y, v in [(year - 1, vals[0]), (year, vals[3])]:
                        yield y, "Ist", name, v.replace(".", "").replace(",", "."), page
                    pending.remove(name)
        if not pending:
            return
    raise ValueError(f'Unvollständige Gesamtergebnisrechnung: {doc["url"]}, {pending}')


def controlling(doc):
    labels = ("Aufwandsdeckungsgrad", "Steuerertragsquote", "Personalaufwandsquote",
              "Zuschuss- und Förderquote", "Transferaufwandsquote", "Transferdeckungsquote",
              "Zinslastintensität")
    header = re.compile(r"^\s*\d+\.\d+\s+(" + "|".join(labels) + r")\s*$")
    value = re.compile(r"Wert zum\s+31\.12\.(20\d{2})\s+(-?\d+,\d+)\s*%")
    for page, text in enumerate(pages(doc, 30), 1):
        label = None
        for line in text.splitlines():
            heading = header.match(line)
            if heading:
                label = heading[1]
            match = value.search(line)
            if match and label:
                yield match[1], "Jahrescontrolling", label, match[2].replace(",", "."), page
                label = None


def main():
    rows = []
    for p in json.loads((OUT / "mandari.json").read_text()):
        title = p["titel"].strip()
        match = re.fullmatch(r"Haushaltssatzung (?:für das Haushaltsjahr )?(\d{4}(?:/\d{4})?)", title)
        for doc in p["dokumente"]:
            if doc["endung"] != ".pdf":
                continue
            if doc["id"] in ABSCHLUSS:
                entries = actual(doc, ABSCHLUSS[doc["id"]])
            elif re.search("Finanzcontrolling", title, re.I) and re.search(r"Dezember|31\.12\.", title, re.I):
                entries = controlling(doc)
            elif match or p["az"] == "2026/0036" and doc["name"] == "anlage 2":
                years = match[1] if match else "2025/2026"
                entries = plan(doc, years.split("/"))
            else:
                continue
            for year, status, name, value, page in entries:
                rows.append([year, status, name, value, "%" if status == "Jahrescontrolling" else "EUR", p["az"], doc["url"], page])
    with DEST.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter=";", lineterminator="\n")
        writer.writerow(["Jahr", "Datenstand", "Kennzahl", "Wert", "Einheit", "Vorlage", "Quelle", "PDF_Seite"])
        writer.writerows(rows)


if __name__ == "__main__":
    main()
