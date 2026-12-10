"""Baut die Haushaltsdatenbank oder zeigt eine Zeitreihe mit Quellenstand an."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "data/statistik/haushalt"
DB = ROOT / "data/haushalt.sqlite"
AGS = "06411000"


def ikvs(file):
    with file.open(newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        for line, row in enumerate(reader, 2):
            name = row.get("Kennzahl") or row.get("Bezeichnung") or row["Maßnahme"]
            for column, raw in row.items():
                m = re.search(r" (20\d\d)$", column)
                if not m:
                    continue
                year = int(m[1])
                stage = "vorläufiges Ist" if year == 2023 else "Finanzplanung" if year > 2026 else "Ansatz"
                amount = None if raw == "--" else Decimal(raw.replace(".", "").replace(",", "."))
                yield (AGS, year, stage, row.get("Produktbereich", "Gesamthaushalt"), name,
                       None if amount is None else int(amount * 100), "%" if row.get("Kennzahl") else "EUR",
                       "IKVS 2025/2026", str(file.relative_to(ROOT)), line)


def build(conn):
    with conn:
        for table in ("messwerte", "dokumente", "vorgaenge"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("""CREATE TABLE messwerte(ags TEXT, jahr INTEGER, stand TEXT, bereich TEXT,
                     kennzahl TEXT, hundertstel INTEGER, einheit TEXT, fassung TEXT, quelle TEXT, fundstelle INTEGER)""")
        conn.execute("CREATE TABLE vorgaenge(id TEXT PRIMARY KEY, az TEXT, titel TEXT, datum TEXT)")
        conn.execute("CREATE TABLE dokumente(vorgang TEXT REFERENCES vorgaenge(id), id TEXT, name TEXT, url TEXT, sha256 TEXT, PRIMARY KEY(vorgang,id))")
        for p in json.loads((ROOT / "data/berichte/haushalt/mandari.json").read_text()):
            conn.execute("INSERT INTO vorgaenge VALUES(?,?,?,?)", (p["id"], p["az"], p["titel"], p["datum"]))
            for f in p["dokumente"]:
                conn.execute("INSERT INTO dokumente VALUES(?,?,?,?,?)", (p["id"], f["id"], f["name"], f["url"], f["sha256"]))
        insert = "INSERT INTO messwerte VALUES(?,?,?,?,?,?,?,?,?,?)"
        for file in sorted(TABLES.glob("ikvs_2025_2026_*.csv")):
            conn.executemany(insert, ikvs(file))
        with (TABLES / "mandari_zeitreihen.csv").open() as stream:
            for r in csv.DictReader(stream, delimiter=";"):
                conn.execute(insert, (AGS, int(r["Jahr"]), r["Datenstand"], "Gesamthaushalt", r["Kennzahl"],
                                      int(Decimal(r["Wert"]) * 100), r["Einheit"], r["Vorlage"], r["Quelle"], int(r["PDF_Seite"])))
        conn.execute("CREATE INDEX zeitreihen ON messwerte(kennzahl,bereich,jahr,stand)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--kennzahl", help="Exakte Bezeichnung, z. B. Ordentliches Ergebnis")
    parser.add_argument("--bereich", default="Gesamthaushalt")
    parser.add_argument("--stand", help="z. B. Ist, Ansatz oder Planvorlage")
    args = parser.parse_args()
    with sqlite3.connect(DB) as conn:
        if args.build or not conn.execute("SELECT 1 FROM sqlite_master WHERE name='messwerte'").fetchone():
            conn.execute("BEGIN IMMEDIATE")
            build(conn)
        if args.kennzahl:
            rows = conn.execute("""SELECT jahr, stand, hundertstel, einheit, fassung, quelle, fundstelle FROM messwerte
                                  WHERE kennzahl=? AND bereich=? AND (? IS NULL OR stand=?) ORDER BY jahr, stand, fassung""",
                                (args.kennzahl, args.bereich, args.stand, args.stand))
            for year, stage, value, unit, version, source, location in rows:
                print(year, stage, "k. A." if value is None else Decimal(value)/100, unit, version, f"{source} ({location})", sep="\t")
        else:
            print(DB, conn.execute("SELECT count(*) FROM messwerte").fetchone()[0], "Wertfelder")


if __name__ == "__main__":
    main()
