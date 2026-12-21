#!/usr/bin/env python3
"""Belegtes Kennzahlen-Set zur Darmstädter Stadtwirtschaft aus dem 27. Beteiligungsbericht.

Quelle sind ausschließlich die lokalen PDFs in `Stadtwirtschaft/` (per `pdftotext -layout`).
Jede Zahl trägt `source` (Dokument + Seite) und `fiscal_year`. Was der Bericht nicht
ausweist, bleibt `null`. Es wird nichts geschätzt und nichts aus dem Kernhaushalt importiert,
was dort nicht schon als Kennzahl vorliegt.

Aufruf:  python3 scripts/extract_beteiligungen.py [--out PFAD]
Ausgabe: data/stadtwirtschaft/kpi_summary.json

Seitenzählung: Die gedruckte Seitenzahl des Berichts entspricht der PDF-Seite
(Seite 41 trägt die Zahl 41). Die Funktion `locate_entity` prüft das für jede zitierte Seite.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import itertools
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
PDF_DIR = ROOT / "Stadtwirtschaft"
REPORT_PDF = PDF_DIR / "2025-0263_27_Beteiligungsbericht_2024_anlage_1.pdf"
POSTER_PDF = PDF_DIR / "2025-0263_27_Beteiligungsbericht_2024_anlage_2.pdf"
VORLAGE_PDF = PDF_DIR / "2025-0263_27_Beteiligungsbericht_2024_2025-0263.pdf"
KLINIKUM_PDF = PDF_DIR / "2025-0325_Aufsichtsrat_Klinikum_Holding_GmbH_2025-0325.pdf"
STRATEGIE_PDF = PDF_DIR / "Stadtwirtschaftsstrategie-2030-der-Wissenschaftsstadt-Darmstadt.pdf"
KODEX_PDF = PDF_DIR / "Darmstaedter-Beteiligungskodex-1.pdf"
HAUSHALT_KPI = ROOT / "data/haushalt/kpi_summary.json"
OUT = ROOT / "data/stadtwirtschaft/kpi_summary.json"

LATEST = 2024
YEARS = (2022, 2023, 2024)
BB = "27. Beteiligungsbericht 2024, Anlage 1"
VORLAGE = "27. Beteiligungsbericht 2024, Magistratsvorlage 2025/0263"
KLINIKUM_DOC = "Magistratsvorlage 2025/0325 (Aufsichtsrat Klinikum Holding GmbH)"
STRATEGIE = "Stadtwirtschaftsstrategie 2030"
HAUSHALT_SRC = "data/haushalt/kpi_summary.json"

# Definitionen wörtlich aus „Erläuterung der Kennzahlen“, Beteiligungsbericht S. 558–563.
DEFINITIONS = {
    "bilanzsumme": "Summe Aktiva der Bilanz (HGB), Stichtag 31.12.",
    "eigenkapital": "Eigenkapital laut Bilanz; bei Konzernen inkl. nicht beherrschender Anteile.",
    "eigenkapitalquote_pct": "Eigenkapital / Bilanzsumme × 100 (S. 559).",
    "verbindlichkeiten_gesamt": "Verbindlichkeiten laut Bilanz, alle Gläubiger (nicht nur Banken).",
    "bankverbindlichkeiten": "Verbindlichkeiten gegenüber Kreditinstituten (S. 558).",
    "investitionen": "Summe der Zugänge zu immateriellen Vermögensgegenständen, Sachanlagen und "
                     "Finanzanlagen (S. 559). Bilanzielle Zugänge, keine Zahlungsgröße.",
    "kreditaufnahmen": "Einzahlungen aus der Aufnahme von (Finanz-)Krediten und aus der Begebung "
                       "von Anleihen (S. 559). Bruttogröße.",
    "veraenderung_verschuldung": "Verbindlichkeiten des Geschäftsjahres minus Verbindlichkeiten des "
                                 "Vorjahres (S. 560); bezieht sich auf alle Verbindlichkeiten.",
    "jahresergebnis_guv": "Jahresergebnis laut GuV der Einzelseite, nach Ergebnisübernahme/-abführung.",
    "ergebnisuebernahme": "Ergebnisübernahme laut GuV (positiv = Verlust/Zuschuss wurde übernommen).",
    "jahresergebnis_vor_ergebnisuebernahme": "Jahresergebnis vor Ergebnisübernahme bzw. -abführung "
                                             "(Spaltendefinition des Zahlenspiegels, S. 33). Für 2022 und "
                                             "2023 abgeleitet: Jahresergebnis − Ergebnisübernahme (nur bei Ergebnisabführung 0).",
    "beschaeftigte_durchschnitt_inkl_azubis": "Arbeitnehmer + Auszubildende im Jahresdurchschnitt (S. 563). "
                                              "Kein Vollzeitäquivalent.",
}

# kind: konzern | teilkonzern | gesellschaft | eigenbetrieb
ENTITIES = [
    dict(id="heag_konzern", name="HEAG-Konzern", kind="konzern", title=r"HEAG-Konzern",
         zs=r"HEAG Konzern",
         scope="Konzernabschluss der HEAG Holding AG; enthält u. a. die Teilkonzerne ENTEGA, bauverein "
               "und HEAG mobilo. Nicht enthalten: Klinikum Darmstadt GmbH (100 % unmittelbar bei der Stadt) "
               "und die Eigenbetriebe."),
    dict(id="teilkonzern_entega", name="Teilkonzern ENTEGA AG", kind="teilkonzern",
         title=r"Teilkonzern ENTEGA", zs=r"Teilkonzern ENTEGA AG",
         scope="Teilkonzernabschluss; Teil des HEAG-Konzerns."),
    dict(id="teilkonzern_bauverein", name="Teilkonzern bauverein AG", kind="teilkonzern",
         title=r"Teilkonzern bauverein", zs=r"Teilkonzern bauverein AG",
         scope="Teilkonzernabschluss; Teil des HEAG-Konzerns."),
    dict(id="teilkonzern_heag_mobilo", name="Teilkonzern HEAG mobilo GmbH", kind="teilkonzern",
         title=r"Teilkonzern HEAG mobilo GmbH", zs=r"Teilkonzern HEAG mobilo GmbH",
         scope="Teilkonzernabschluss; Teil des HEAG-Konzerns. Verluste werden per Ergebnisübernahme "
               "ausgeglichen."),
    dict(id="heag_holding", name="HEAG Holding AG – Beteiligungsmanagement der Wissenschaftsstadt Darmstadt",
         kind="gesellschaft", title=r"HEAG Holding AG - Beteiligungsmanagement.*",
         zs=r"HEAG Holding AG - Beteiligungsmanagement der",
         scope="Einzelabschluss der Führungsgesellschaft. Eigenkapital und Verbindlichkeiten sind mit dem "
               "HEAG-Konzern überlappend (Beteiligungsbuchwerte, Konzerndarlehen)."),
    dict(id="teilkonzern_klinikum", name="Teilkonzern Klinikum Darmstadt GmbH", kind="teilkonzern",
         title=r"Teilkonzern Klinikum Darmstadt GmbH", zs=r"Teilkonzern Klinikum Darmstadt GmbH",
         scope="Teilkonzernabschluss der Klinikum Darmstadt GmbH mit Tochtergesellschaften; nicht Teil des "
               "HEAG-Konzerns."),
    dict(id="klinikum_gmbh", name="Klinikum Darmstadt GmbH", kind="gesellschaft",
         title=r"Klinikum Darmstadt GmbH", zs=r"Klinikum Darmstadt GmbH",
         scope="Einzelabschluss; nicht Teil des HEAG-Konzerns (Gesellschafter: ausschließlich Stadt, S. 349)."),
    dict(id="bauverein_ag", name="bauverein AG", kind="gesellschaft",
         title=r"bauverein AG", zs=r"bauverein AG",
         scope="Einzelabschluss; im Teilkonzern bauverein und damit im HEAG-Konzern enthalten."),
    dict(id="ead", name="Eigenbetrieb für kommunale Aufgaben und Dienstleistungen (EAD)", kind="eigenbetrieb",
         title=r"Eigenbetrieb für kommunale Aufgaben und Dienstleistungen \(EAD\)",
         zs=r"Eigenbetrieb für kommunale Aufgaben und",
         scope="Sondervermögen mit Sonderrechnung (§ 115 Abs. 1 Nr. 3 HGO); rechtlich unselbständig."),
    dict(id="ida", name="Eigenbetrieb Immobilienmanagement der Wissenschaftsstadt Darmstadt (IDA)",
         kind="eigenbetrieb", title=r"(Eigenbetrieb )?Immobilienmanagement der Wissenschaftsstadt Darmstadt \(IDA\)",
         zs=r"Eigenbetrieb Immobilienmanagement der",
         scope="Sondervermögen mit Sonderrechnung (§ 115 Abs. 1 Nr. 3 HGO); rechtlich unselbständig."),
    dict(id="baeder", name="Eigenbetrieb Bäder der Stadt Darmstadt", kind="eigenbetrieb",
         title=r"Eigenbetrieb Bäder der Stadt Darmstadt", zs=r"Eigenbetrieb Bäder der Stadt Darmstadt",
         scope="Sondervermögen mit Sonderrechnung (§ 115 Abs. 1 Nr. 3 HGO); rechtlich unselbständig."),
    dict(id="werkstaetten", name="Eigenbetrieb Darmstädter Werkstätten und Wohneinrichtungen",
         kind="eigenbetrieb", title=r"Eigenbetrieb Darmstädter Werkstätten und Wohneinrichtungen",
         zs=r"Eigenbetrieb Darmstädter Werkstätten und",
         scope="Sondervermögen mit Sonderrechnung (§ 115 Abs. 1 Nr. 3 HGO); rechtlich unselbständig."),
]

# Gegenseitig überschneidungsfreie Einheiten der obersten Ebene (siehe consolidation.rule).
DISJOINT_IDS = ["heag_konzern", "teilkonzern_klinikum", "ead", "ida", "baeder", "werkstaetten"]
# Teilmengen des HEAG-Konzerns, für den Überlappungsnachweis.
HEAG_PARTS = ["teilkonzern_entega", "teilkonzern_bauverein", "teilkonzern_heag_mobilo", "heag_holding"]

TOKEN = r"(?:-?\d[\d.]*(?:,\d+)?%?|k\.A\.|-)"
ZS_COLUMNS = ["unmittelbar_pct", "mittelbar_pct", "gesamtleistung", "jahresergebnis_vor_uebernahme",
              "gezeichnetes_kapital", "eigenkapital", "bilanzsumme", "investitionen",
              "beschaeftigte_inkl_azubis", "roce_pct", "kostendeckungsgrad_pct"]


class ParseError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- PDF-Zugriff
def pdf_pages(path: Path) -> list[str]:
    """Seitentexte (Index 0 = Seite 1) per `pdftotext -layout`."""
    if not path.exists():
        raise ParseError(f"PDF fehlt: {path}")
    try:
        text = subprocess.run(["pdftotext", "-layout", str(path), "-"], check=True,
                              capture_output=True, text=True).stdout
    except FileNotFoundError as exc:
        raise ParseError("pdftotext (poppler-utils) ist nicht installiert") from exc
    pages = text.replace("−", "-").split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ----------------------------------------------------------------------------- Zahlen
def to_number(token: str) -> int | float | None:
    """Deutsche Zahl -> int/float. `k.A.`, `-` und leer -> None."""
    token = token.strip()
    if token in ("", "-", "k.A.", "n.a."):
        return None
    token = token.rstrip(".")  # Quelle: '15.000.' (Tippfehler)
    pct = token.endswith("%")
    value = float(token.rstrip("%").replace(".", "").replace(",", "."))
    return int(value) if value.is_integer() and not pct and "," not in token else value


def series_row(text: str, label: str, count: int = 3) -> list[int | float | None]:
    """Werte der Zeile `label` (genau eine Zeile je Seite), z. B. 2022/2023/2024."""
    pattern = re.compile(rf"^[ \t]*{re.escape(label)}[ \t]+(?=[-\d]|k\.A)(.*)$", re.M)
    matches = pattern.findall(text)
    if len(matches) != 1:
        raise ParseError(f"Zeile '{label}': {len(matches)} Treffer statt 1")
    tokens = re.findall(r"-?\d[\d.]*(?:,\d+)?%?|k\.A\.", matches[0])
    if len(tokens) != count:
        raise ParseError(f"Zeile '{label}': {len(tokens)} Werte statt {count}: {matches[0]!r}")
    return [to_number(t) for t in tokens]


def first_series_row(text: str, labels: list[str]) -> tuple[str, list]:
    for label in labels:
        if re.search(rf"^[ \t]*{re.escape(label)}[ \t]+[-\d]", text, re.M):
            return label, series_row(text, label)
    raise ParseError(f"keine der Zeilen {labels} gefunden")


def point(year: int, value, source: str, **extra) -> dict:
    return {"fiscal_year": year, "value": value, "source": source, **extra}


def metric(unit: str, key: str, points: list[dict], **extra) -> dict:
    """Metrik mit dem jüngsten Jahr auf oberster Ebene und den Vorjahren in `history`."""
    points = sorted(points, key=lambda p: p["fiscal_year"])
    latest = next(p for p in points if p["fiscal_year"] == LATEST)
    body = {"unit": unit, **latest, **extra,
            "history": [p for p in points if p["fiscal_year"] != LATEST]}
    return body


# ----------------------------------------------------------------------------- Seitenfindung
def has_printed_page_number(text: str, number: int) -> bool:
    return any(line.strip() == str(number) or re.fullmatch(rf".*\s{number}", line) for line in text.splitlines())


def year_status(bilanz_text: str) -> dict[int, str]:
    """'vorläufig', wenn die Spaltenüberschrift der Bilanz 'vorl.' trägt (Eigenbetriebe), sonst 'ausgewiesen'."""
    header = re.search(r"^[ \t]*Bilanz \(TEUR\)(.*)$", bilanz_text, re.M)
    found = re.findall(r"(vorl\.\s*)?(20\d\d)", header.group(1)) if header else []
    status = {int(year): ("vorläufig" if prefix else "ausgewiesen") for prefix, year in found}
    if sorted(status) != list(YEARS):
        raise ParseError(f"Bilanzkopf ohne Jahre {YEARS}: {header.group(0) if header else None!r}")
    return status


def locate_entity(pages: list[str], title: str) -> tuple[int, int]:
    """(Bilanzseite, Kennzahlenseite) – Seite = 1-basiert; Titel = erste nichtleere Zeile(n)."""
    bilanz = None
    for index, text in enumerate(pages):
        lines = [norm(line) for line in text.splitlines() if line.strip()]
        if not lines or "Bilanz (TEUR)" not in text:
            continue
        if any(re.fullmatch(title, " ".join(lines[:n])) for n in (1, 2)):
            if bilanz is not None:
                raise ParseError(f"Titel '{title}' mehrfach mit Bilanz")
            bilanz = index + 1
    if bilanz is None:
        raise ParseError(f"Bilanzseite für '{title}' nicht gefunden")
    kennzahlen = bilanz + 1
    if "Kennzahlen* im Überblick" not in norm(pages[kennzahlen - 1]).replace("Kennzahlen *", "Kennzahlen*"):
        raise ParseError(f"Kennzahlenseite für '{title}' nicht auf Seite {kennzahlen}")
    for number in (bilanz, kennzahlen):
        if not has_printed_page_number(pages[number - 1], number):
            raise ParseError(f"Gedruckte Seitenzahl {number} fehlt – PDF-Seite ≠ Berichtsseite")
    return bilanz, kennzahlen


# ----------------------------------------------------------------------------- Zahlenspiegel
def parse_zahlenspiegel(pages: list[str]) -> tuple[list[dict], list[int]]:
    """Zeilen (Name, Tokens, Seite) der Seiten mit Überschrift 'Zahlenspiegel für das Geschäftsjahr 2024'."""
    numbers = [i + 1 for i, text in enumerate(pages)
               if "Zahlenspiegel für das Geschäftsjahr 2024" in text and "Gesamtleistung" in text]
    if not numbers:
        raise ParseError("Zahlenspiegel nicht gefunden")
    lines = []
    for number in numbers:
        for raw in pages[number - 1].splitlines():
            parts = [p for p in re.split(r"\s{2,}", raw.strip()) if p]
            tokens = []
            while parts and re.fullmatch(TOKEN, parts[-1]):
                tokens.insert(0, parts.pop())
            lines.append({"page": number, "name": " ".join(parts), "tokens": tokens})
    return lines, numbers


def zahlenspiegel_row(lines: list[dict], key: str) -> dict:
    hits = [i for i, line in enumerate(lines) if re.fullmatch(key, line["name"])]
    if len(hits) != 1:
        raise ParseError(f"Zahlenspiegel '{key}': {len(hits)} Treffer statt 1")
    i = hits[0]
    for candidate in (i, i + 1, i - 1):
        if 0 <= candidate < len(lines) and len(lines[candidate]["tokens"]) >= 10:
            tokens = lines[candidate]["tokens"]
            if len(tokens) != len(ZS_COLUMNS):
                raise ParseError(f"Zahlenspiegel '{key}': {len(tokens)} Spalten statt {len(ZS_COLUMNS)}")
            return {"page": lines[candidate]["page"], **dict(zip(ZS_COLUMNS, map(to_number, tokens)))}
    raise ParseError(f"Zahlenspiegel '{key}': keine Wertezeile in Nachbarschaft")


# ----------------------------------------------------------------------------- Einheiten
def extract_entity(pages: list[str], spec: dict, zs_lines: list[dict]) -> tuple[dict, list[dict]]:
    bilanz, kenn = locate_entity(pages, spec["title"])
    b_text, k_text = pages[bilanz - 1], pages[kenn - 1]
    src_b, src_k = f"{BB}, S. {bilanz}", f"{BB}, S. {kenn}"
    zs = zahlenspiegel_row(zs_lines, spec["zs"])
    src_z = f"{BB}, S. {zs['page']} (Zahlenspiegel)"

    status = year_status(b_text)

    def pts(values, source, **extra):
        return [point(y, v, source, status=status[y], **extra) for y, v in zip(YEARS, values)]

    def teur(key, values, source):
        return metric("TEUR", key, pts(values, source))

    result = {}
    result["bilanzsumme"] = teur("bilanzsumme", series_row(b_text, "Summe Aktiva"), src_b)
    result["eigenkapital"] = teur("eigenkapital", series_row(b_text, "Eigenkapital"), src_b)
    result["eigenkapitalquote_pct"] = metric("%", "eigenkapitalquote_pct",
                                              pts(series_row(k_text, "Eigenkapitalquote"), src_k))
    result["verbindlichkeiten_gesamt"] = teur("verbindlichkeiten_gesamt", series_row(b_text, "Verbindlichkeiten"), src_b)
    result["bankverbindlichkeiten"] = teur("bankverbindlichkeiten", series_row(k_text, "Bankverbindlichkeiten (TEUR)"), src_k)
    result["kreditaufnahmen"] = teur("kreditaufnahmen", series_row(k_text, "Kreditaufnahmen (TEUR)"), src_k)
    result["veraenderung_verschuldung"] = (
        teur("veraenderung_verschuldung", series_row(k_text, "Veränderung Verschuldung (TEUR)"), src_k)
        if re.search(r"^\s*Veränderung Verschuldung", k_text, re.M) else None)
    result["investitionen"] = teur("investitionen", series_row(k_text, "Investitionen (TEUR)"), src_k)

    guv = series_row(b_text, "Jahresergebnis")
    uebernahme = series_row(b_text, "Ergebnisübernahme")
    abfuehrung = series_row(b_text, "Ergebnisabführung")
    if any(abfuehrung):  # Vorzeichenkonvention im Bericht nicht belegt -> nicht raten
        raise ParseError(f"{spec['id']}: Ergebnisabführung ≠ 0 {abfuehrung}; Vorzeichen nicht belegt")
    result["jahresergebnis_guv"] = teur("jahresergebnis_guv", guv, src_b)
    result["ergebnisuebernahme"] = teur("ergebnisuebernahme", uebernahme, src_b)
    before = [g - u for g, u in zip(guv, uebernahme)]
    before_points = [point(y, v, src_b, status=status[y],
                           derived="Jahresergebnis − Ergebnisübernahme (Ergebnisabführung ist 0)")
                     for y, v in zip(YEARS[:-1], before[:-1])]
    before_points.append(point(LATEST, zs["jahresergebnis_vor_uebernahme"], src_z, status=status[LATEST]))
    result["jahresergebnis_vor_ergebnisuebernahme"] = metric("TEUR", "jahresergebnis_vor_ergebnisuebernahme",
                                                              before_points)

    label, staff = first_series_row(k_text, ["Beschäftigte im Jahresdurchschnitt, Summe",
                                              "Arbeitnehmer im Jahresdurchschnitt, Summe"])
    trainees = series_row(k_text, "Auszubildende im Jahresdurchschnitt, Summe")
    headcount = [s + t for s, t in zip(staff, trainees)]
    result["beschaeftigte_durchschnitt_inkl_azubis"] = metric(
        "Personen (Jahresdurchschnitt)", "beschaeftigte_durchschnitt_inkl_azubis",
        pts(headcount, src_k, derived=f"'{label}' + 'Auszubildende im Jahresdurchschnitt, Summe'"))

    result = {k: v for k, v in result.items() if v is not None}
    entity = {
        "id": spec["id"], "name": spec["name"], "kind": spec["kind"], "scope_note": spec["scope"],
        "sources": {"bilanz_guv_page": bilanz, "kennzahlen_page": kenn, "zahlenspiegel_page": zs["page"]},
        "status_by_year": {str(y): status[y] for y in YEARS},
        "stadt_anteil": {
            "unmittelbar_pct": zs["unmittelbar_pct"], "mittelbar_pct": zs["mittelbar_pct"],
            "fiscal_year": LATEST, "source": src_z,
            "note": "Wie gedruckt; unmittelbar und mittelbar werden nicht addiert. Bei Eigenbetrieben steht "
                    "die Quote im Zahlenspiegel in der Spalte 'mittelbar'." if spec["kind"] == "eigenbetrieb"
                    else "Wie gedruckt; unmittelbar und mittelbar werden nicht addiert. '-' = nicht ausgewiesen.",
        },
        "metrics": result,
    }
    checks = cross_checks(spec["id"], result, zs, src_z)
    return entity, checks


def cross_checks(entity_id: str, metrics: dict, zs: dict, source: str) -> list[dict]:
    """Zahlenspiegel (Seite 33–38) gegen Einzelseiten. Toleranz 2 TEUR wegen Rundung im Bericht."""
    pairs = [("bilanzsumme", "bilanzsumme"), ("eigenkapital", "eigenkapital"),
             ("investitionen", "investitionen"), ("beschaeftigte_durchschnitt_inkl_azubis", "beschaeftigte_inkl_azubis")]
    checks = []
    for metric_key, zs_key in pairs:
        single, spiegel = metrics[metric_key]["value"], zs[zs_key]
        ok = single is not None and spiegel is not None and abs(single - spiegel) <= 2
        checks.append({"entity": entity_id, "metric": metric_key, "einzelseite": single,
                       "zahlenspiegel": spiegel, "ok": ok})
    guv = metrics["jahresergebnis_guv"]["value"] - metrics["ergebnisuebernahme"]["value"]
    spiegel = zs["jahresergebnis_vor_uebernahme"]
    checks.append({"entity": entity_id, "metric": "jahresergebnis_vor_ergebnisuebernahme",
                   "einzelseite": guv, "zahlenspiegel": spiegel,
                   "ok": spiegel is not None and abs(guv - spiegel) <= 2})
    return checks


# ----------------------------------------------------------------------------- Stadtkonzern, Seite 20
GESCHAEFTSFELDER = ["Energie & Wasser", "Immobilien", "Mobilität", "Gesundheit & Teilhabe", "Kultur & Freizeit",
                    "Digitalisierung & Telekommunikation", "Entsorgung & Abwasser", "Strategie, Finanzen & Innovationen"]
PAGE20_ROWS = {
    "investitionen": ("Investitionen in Mio. EUR (teilkonsolidiert)", "Mio. EUR", 2),
    "bilanzsumme": ("Bilanzsumme in Mio. EUR (teilkonsolidiert)", "Mio. EUR", 2),
    "gesamtleistung": ("Gesamtleistung in Mio. EUR (teilkonsolidiert)", "Mio. EUR", 2),
    "jahresergebnis": ("Jahresergebnis in Mio. EUR (teilkonsolidiert)", "Mio. EUR", 2),
    "anzahl_beteiligungen_ab_20pct": ("Anzahl Beteiligungen ≥ 20% (Sicht der Stadt)", "Anzahl", 0),
    "beschaeftigte": ("Anzahl der Beschäftigten", "Personen", 0),
}


def page20_values(block: str, label: str, tolerance: int = 0) -> list[int]:
    """Neun Werte (8 Geschäftsfelder + Summe). pdftotext trennt dort Ziffern teils durch ein einzelnes
    Leerzeichen ('6 4 .035', '6.4 65'); Spaltenabstände sind dagegen ≥ 2 Leerzeichen. Einzelne
    Leerzeichen werden daher probeweise verschmolzen; gültig ist nur die Gruppierung mit genau neun
    Werten, deren acht erste Werte die neunte (Summe) ergeben. Mehrdeutigkeit ist ein Fehler."""
    line = next((ln for ln in block.splitlines() if ln.strip().startswith(label)), None)
    if line is None:
        raise ParseError(f"Seite 20: Zeile '{label}' fehlt")
    parts = re.split(r"(\s+)", line.strip()[len(label):].strip())
    fragments, gaps = parts[0::2], parts[1::2]
    single = [i for i, gap in enumerate(gaps) if gap == " "]
    found = []
    for choice in itertools.product((False, True), repeat=len(single)):
        merge = {i for i, take in zip(single, choice) if take}
        values, current = [], fragments[0]
        for i, fragment in enumerate(fragments[1:]):
            if i in merge:
                current += fragment
            else:
                values.append(current)
                current = fragment
        values.append(current)
        if len(values) != 9 or not all(re.fullmatch(r"-?\d[\d.]*", v) for v in values):
            continue
        numbers = [int(v.replace(".", "")) for v in values]
        if abs(sum(numbers[:8]) - numbers[8]) <= tolerance:
            found.append(numbers)
    if len(found) != 1:
        raise ParseError(f"Seite 20 '{label}': {len(found)} gültige Gruppierungen statt 1")
    return found[0]


def parse_stadtkonzern(pages: list[str]) -> dict:
    number = next((i + 1 for i, t in enumerate(pages)
                   if "Entwicklung ausgewählte Kerngrößen des Stadtkonzerns" in t), None)
    if number is None:
        raise ParseError("Seite mit 'Kerngrößen des Stadtkonzerns' nicht gefunden")
    text = pages[number - 1]
    blocks = {}
    for year, nxt in ((2024, 2023), (2023, 2022), (2022, None)):
        start = text.index(f"Geschäftsjahr {year}")
        end = text.index(f"Geschäftsjahr {nxt}") if nxt else len(text)
        blocks[year] = text[start:end]
    source = f"{BB}, S. {number}"
    out = {"source": source, "label": "Kerngrößen des Stadtkonzerns, 'teilkonsolidiert' (Bericht S. 20, "
           "Fußnote 1: Werte aus den Konzern- bzw. Unternehmensangaben der jeweiligen Geschäftsjahre)",
           "metrics": {}, "checks": []}
    for key, (label, unit, tolerance) in PAGE20_ROWS.items():
        series, by_field = [], {}
        for year in YEARS:
            values = page20_values(blocks[year], label, tolerance)
            parts, total = values[:8], values[8]
            ok = abs(sum(parts) - total) <= tolerance
            out["checks"].append({"metric": key, "fiscal_year": year, "summe_geschaeftsfelder": sum(parts),
                                  "ausgewiesene_summe": total, "ok": ok})
            series.append(point(year, total, source))
            by_field[str(year)] = dict(zip(GESCHAEFTSFELDER, parts))
        out["metrics"][key] = {"unit": unit, "fiscal_year": LATEST, "value": series[-1]["value"],
                               "source": source, "history": series[:-1], "by_geschaeftsfeld": by_field}
    return out


def parse_vorlage(text: str) -> dict:
    flat = norm(text).replace("−", "-")

    def pair(pattern):
        m = re.search(pattern, flat)
        if not m:
            raise ParseError(f"Vorlage: Muster nicht gefunden: {pattern}")
        return [int(g.replace(".", "")) for g in m.groups()]

    gl = pair(r"Gesamtleistung von ([\d.]+) Mio\. EUR \(Vorjahr: ([\d.]+) Mio")
    bs = pair(r"Bilanzsumme von ([\d.]+) Mio\. EUR \(Vorjahr: ([\d.]+) Mio")
    inv = pair(r"Investitionen in Höhe von ([\d.]+) Mio\. EUR \(Vorjahr: ([\d.]+) Mio")
    staff = pair(r"([\d.]+) \(Vorjahr: ([\d.]+)\) Personen beschäftigt")
    count = pair(r"Berichtsumfang (\d+) Unternehmen \(Vorjahr: (\d+)\)")
    def block(pair, unit):
        return {"unit": unit, "fiscal_year": LATEST, "value": pair[0],
                "history": [{"fiscal_year": LATEST - 1, "value": pair[1]}]}

    return {"gesamtleistung": block(gl, "Mio. EUR"), "bilanzsumme": block(bs, "Mio. EUR"),
            "investitionen": block(inv, "Mio. EUR"), "beschaeftigte": block(staff, "Personen"),
            "anzahl_unternehmen": block(count, "Anzahl")}


# ----------------------------------------------------------------------------- Stadt <-> Beteiligungen
def parse_beziehungen(pages: list[str]) -> dict:
    p28 = next((i + 1 for i, t in enumerate(pages) if "Bürgschaftsübernahmen der Wissenschaftsstadt" in t), None)
    p29 = next((i + 1 for i, t in enumerate(pages) if "Zuschüsse / Verlustausgleiche" in t), None)
    if not (p28 and p29):
        raise ParseError("Leistungsbeziehungen (S. 28/29) nicht gefunden")
    t28, t29 = pages[p28 - 1], pages[p29 - 1]
    s28, s29 = f"{BB}, S. {p28}", f"{BB}, S. {p29}"
    guarantee = re.search(r"verbürgten Darlehen an ver-\s*bundene Unternehmen bei ([\d.]+) TEUR", t28)
    if not guarantee:
        raise ParseError("Bürgschaftssumme nicht gefunden")
    concession = series_row(t28, "Summe der Abgaben der ENTEGA")
    recipients = {}
    for label, key in [("Eigenbetrieb Bäder", "baeder"), ("Eigenbetrieb für kommunale Aufgaben und Dienstleistungen (EAD)", "ead"),
                       ("HEAG mobilo GmbH", "heag_mobilo"), ("Institut Wohnen und Umwelt GmbH", "iwu"),
                       ("Wissenschaftsstadt Darmstadt Marketing GmbH", "marketing")]:
        line = next((ln for ln in t29.splitlines() if ln.strip().startswith(label)), None)
        if line is None:
            raise ParseError(f"Zuschüsse: Zeile '{label}' fehlt")
        values = re.findall(r"-?\d[\d.]*", line.strip()[len(label):])
        recipients[key] = to_number(values[-1]) if values else None
    # Zeile des WKZ umbricht auf zwei Zeilen: Werte stehen in der Folgezeile.
    wkz = next((ln for ln in t29.splitlines() if re.match(r"\s+2\.825\s+3\.040", ln)), None)
    recipients["wkz_darmstadtium"] = to_number(wkz.split()[-1]) if wkz else None
    summe = series_row(t29, "Summe")
    total_2024 = summe[2]
    recipients_sum = sum(v for v in recipients.values() if v is not None)
    payouts = {}
    for label, key in [("bauverein AG", "bauverein_ag"), ("HEAG Holding AG", "heag_holding"),
                       ("Stadt- und Kreis-Sparkasse Darmstadt2", "sparkasse")]:
        line = next((ln for ln in t28.splitlines() if ln.strip().startswith(label)), None)
        if line is None:
            raise ParseError(f"Ausschüttungen: Zeile '{label}' fehlt")
        values = [to_number(v) for v in re.findall(r"-?\d[\d.]*", line.strip()[len(label):])][-3:]
        payouts[key] = [point(y, v, s28) for y, v in zip(YEARS, values)]
    return {
        "buergschaften": {"fiscal_year": LATEST, "stichtag": "31.12.2024", "unit": "TEUR",
                          "value": to_number(guarantee.group(1)), "source": s28,
                          "definition": "Von der Stadt insgesamt verbürgte Darlehen an verbundene Unternehmen.",
                          "beguenstigte": ["bauverein AG", "BVD Gewerbe GmbH", "HEAG Holding AG", "HEAG mobilo GmbH",
                                          "Klinikum Darmstadt GmbH",
                                          "Wissenschafts- und Kongresszentrum Darmstadt GmbH & Co. KG"]},
        "zuschuesse_verlustausgleiche": {
            "unit": "TEUR", "source": s29,
            "definition": "Zweckgebundene Zuweisungen/Zuschüsse der Stadt inkl. Verlustausgleiche an verbundene Unternehmen.",
            "summe": [point(y, v, s29) for y, v in zip(YEARS, summe)],
            "empfaenger_2024": {"fiscal_year": LATEST, "values": recipients, "source": s29,
                                "check_summe_empfaenger": recipients_sum, "check_ausgewiesene_summe": total_2024,
                                "check_ok": recipients_sum == total_2024},
        },
        "ausschuettungen_an_stadt": {
            "unit": "TEUR", "source": s28,
            "definition": "Ausschüttungen an die Stadt für die Geschäftsjahre 2022–2024 (Sparkasse nach Kapitalertragsteuer-Fußnote 2 im Bericht).",
            "values": payouts},
        "konzessionsabgaben_entega": {"unit": "TEUR", "source": s28,
                                       "points": [point(y, v, s28) for y, v in zip(YEARS, concession)]},
        "kapitalzufuehrungen": {"fiscal_year": LATEST, "source": s29,
                                 "value": 0 if "keine Kapitalzuführungen oder -entnahmen" in norm(t29) else None,
                                 "note": "Bericht: 'In 2024 gab es keine Kapitalzuführungen oder -entnahmen.'"},
    }


# ----------------------------------------------------------------------------- Konsolidierung
def entity_value(entities: dict, entity_id: str, key: str, year: int):
    m = entities[entity_id]["metrics"][key]
    for p in [{"fiscal_year": m["fiscal_year"], "value": m["value"]}, *m["history"]]:
        if p["fiscal_year"] == year:
            return p["value"]
    return None


PAGE_KIND = {"bankverbindlichkeiten": "kennzahlen_page", "investitionen": "kennzahlen_page",
             "verbindlichkeiten_gesamt": "bilanz_guv_page"}


def derived_source(entities: dict, key: str, ids: list[str]) -> str:
    pages = ", ".join(str(entities[i]["sources"][PAGE_KIND[key]]) for i in ids)
    return f"abgeleitet (Summe) aus {BB}, S. {pages}"


def consolidation(entities: dict) -> dict:
    overlap = []
    for key in ("bilanzsumme", "eigenkapital", "verbindlichkeiten_gesamt", "bankverbindlichkeiten", "investitionen"):
        parts = {i: entity_value(entities, i, key, LATEST) for i in HEAG_PARTS}
        naive = sum(parts.values())
        konzern = entity_value(entities, "heag_konzern", key, LATEST)
        overlap.append({"metric": key, "unit": "TEUR", "fiscal_year": LATEST, "heag_konzern_reported": konzern,
                        "summe_teilkonzerne_und_holding": naive, "differenz": naive - konzern,
                        "teile": parts, "pages": {i: [entities[i]["sources"]["bilanz_guv_page"], entities[i]["sources"]["kennzahlen_page"]]
                                  for i in ["heag_konzern", *HEAG_PARTS]},
                        "source": f"{BB}, Bilanz-/Kennzahlenseiten (pages)"})
    disjoint = {}
    for key in ("bankverbindlichkeiten", "investitionen", "verbindlichkeiten_gesamt"):
        source = derived_source(entities, key, DISJOINT_IDS)
        series = []
        for year in YEARS:
            parts = {i: entity_value(entities, i, key, year) for i in DISJOINT_IDS}
            series.append({"fiscal_year": year, "value": sum(parts.values()), "source": source, "parts": parts,
                           "parts_status": {i: entities[i]["status_by_year"][str(year)] for i in DISJOINT_IDS}})
        disjoint[key] = {"unit": "TEUR", "members": DISJOINT_IDS, "series": series,
                         "latest": {"fiscal_year": LATEST, "value": series[-1]["value"], "source": source},
                         "source": source, "derived": "Summe der Einzelwerte der Mitglieder (je Einzelseite im Bericht)",
                         "completeness": "unvollständig – nur ausgewählte Einheiten, nicht alle 126 Beteiligungen"}
    return {
        "rule": "Summen nur über Einheiten, die (a) gleichartig definiert sind und (b) einander nicht enthalten.",
        "gesamtsumme_stadtkonzern": None,
        "no_total_reason": (
            "Der Bericht enthält keinen Gesamtabschluss der Stadt. Seine eigenen 'teilkonsolidierten' Summen (S. 20) "
            "sind nur als Berichtswerte übernommen (stadtkonzern_reported); eine Überleitung legt er nicht offen. "
            "Die Einzelseiten sind nicht überschneidungsfrei: Der HEAG-Konzern enthält die Teilkonzerne ENTEGA, "
            "bauverein und HEAG mobilo; die HEAG Holding AG hält deren Anteile (Finanzanlagen 618.081 TEUR von "
            "689.774 TEUR Bilanzsumme, S. 485), sodass ihr Eigenkapital Beteiligungswerte enthält. Die Differenzen "
            "im overlap_check (2024: Bilanzsumme +703.700, Eigenkapital +716.902 TEUR) zeigen, dass Addieren "
            "doppelt zählt; sie setzen sich aus Konsolidierungseffekten und Gesellschaften außerhalb der drei "
            "Teilkonzerne zusammen und lassen sich aus den PDFs nicht aufteilen. Teilkonzernwerte und "
            "Einzelabschlüsse (Teilkonzern bauverein vs. bauverein AG; Klinikum GmbH vs. Teilkonzern) dürfen nie "
            "addiert werden."),
        "overlap_check": overlap,
        "disjoint_sums": disjoint,
        "disjoint_basis": (
            "Überschneidungsfrei sind: HEAG-Konzern (enthält seine Teilkonzerne bereits), Teilkonzern Klinikum "
            "(Gesellschafter der Klinikum Darmstadt GmbH ist ausschließlich die Stadt, S. 349 – daher nicht im "
            "HEAG-Konzern) und die vier Eigenbetriebe (Sondervermögen der Stadt, keine Konzerngesellschaften). "
            "Gleichartig sind Bankverbindlichkeiten (Kreditinstitute, extern) und Investitionen (Anlagenzugänge). "
            "'Verbindlichkeiten gesamt' (alle Gläubiger) ist nur bedingt summierbar: Der HEAG-Konzernwert ist "
            "konsolidiert, aber zwischen den sechs Mitgliedern und gegenüber der Stadt selbst (z. B. Eigenbetriebe "
            "gegenüber der Gemeinde, Cash-Management mit der HEAG) bleiben Verbindlichkeiten unkonsolidiert. "
            "Diese Summe darf deshalb nie neben einen Schuldenstand des Kernhaushalts gestellt werden."),
        "excluded": {
            "stadt_und_kreis_sparkasse": "Träger-, keine Beteiligungsstellung; der Bericht schließt sie aus den "
                                         "Grafiken aus (S. 18).",
        },
    }


# ----------------------------------------------------------------------------- Vergleich Kernhaushalt
def haushalt_point(series: list[dict], year: int) -> dict:
    point_ = next((p for p in series if p["year"] == year), None)
    if point_ is None:
        raise ParseError(f"Kernhaushalt-Reihe ohne Jahr {year}")
    return point_


def compare_kernhaushalt(haushalt: dict, cons: dict, entities: dict) -> dict:
    invest_series = haushalt["series"]["investitionsauszahlungen"]
    finance_series = haushalt["series"]["finanzierungssaldo"]
    ist = haushalt_point(invest_series, 2023)
    plan = haushalt_point(invest_series, 2024)
    saldo = haushalt_point(finance_series, 2023)

    def kern(p, name):
        return {"metric": name, "value_eur": p["value"], "fiscal_year": p["year"], "stage": p["stage"],
                "version": p["version"], "source": f"{HAUSHALT_SRC}#series.{name}"}

    invest = {m["fiscal_year"]: m["value"] for m in cons["disjoint_sums"]["investitionen"]["series"]}
    members = {i: entity_value(entities, i, "investitionen", 2023) * 1000 for i in DISJOINT_IDS}
    selection_2023 = invest[2023] * 1000
    selection_2024 = invest[2024] * 1000
    return {
        "status": "eingeschränkt vergleichbar (Investitionen); nicht vergleichbar (Schulden)",
        "year_alignment": (
            "Der Kernhaushalt hat als jüngstes Ist nur 2023 (vorläufiges Ist); 2024 ist dort 'Ansatz'. "
            "Verglichen wird deshalb Geschäftsjahr 2023. Die Beteiligungswerte 2024 stehen daneben, "
            "ein Verhältnis zum Ansatz 2024 wird nicht gebildet."),
        "investitionen": {
            "kernhaushalt_2023": kern(ist, "investitionsauszahlungen"),
            "ausgewaehlte_beteiligungen_2023": {
                "metric": "investitionen", "value_eur": selection_2023, "fiscal_year": 2023,
                "members": DISJOINT_IDS, "member_values_eur": members,
                "member_status": {i: entities[i]["status_by_year"]["2023"] for i in DISJOINT_IDS},
                "source": derived_source(entities, "investitionen", DISJOINT_IDS) + " (Spalte 2023)",
                "completeness": "ausgewählte Einheiten, nicht alle Beteiligungen"},
            "kernhaushalt_ansatz_2024": kern(plan, "investitionsauszahlungen"),
            "ausgewaehlte_beteiligungen_2024": {
                "metric": "investitionen", "value_eur": selection_2024, "fiscal_year": 2024, "members": DISJOINT_IDS,
                "source": derived_source(entities, "investitionen", DISJOINT_IDS) + " (Spalte 2024)",
                "stage": "Jahresabschluss laut Bericht; Eigenbetriebe teils vorläufig (member_status)",
                "member_status": {i: entities[i]["status_by_year"]["2024"] for i in DISJOINT_IDS}},
            "kein_verhaeltnis": "Zwischen Kernhaushalt und Beteiligungen wird absichtlich kein Verhältnis gebildet: "
                                "die Größen sind nicht gleichartig definiert und die Auswahl ist unvollständig.",
        },
        "schulden": {
            "vergleichbar": False,
            "kernhaushalt_bestand": None,
            "kernhaushalt_bestand_reason": (
                f"{HAUSHALT_SRC} enthält keinen Schuldenstand, nur den Saldo aus Finanzierungstätigkeit und die "
                "Kreditfinanzierungsquote (beides Stromgrößen). Ein Schuldenstand der Stadt wird hier nicht "
                "ergänzt oder geschätzt; er müsste aus Bilanz/Jahresabschluss der Stadt stammen."),
            "kernhaushalt_saldo_finanzierungstaetigkeit_2023": kern(saldo, "finanzierungssaldo"),
            "beteiligungen_bankverbindlichkeiten_2024": {
                "value_teur": cons["disjoint_sums"]["bankverbindlichkeiten"]["latest"]["value"],
                "fiscal_year": LATEST, "members": DISJOINT_IDS, "unit": "TEUR",
                "source": derived_source(entities, "bankverbindlichkeiten", DISJOINT_IDS),
                "completeness": "ausgewählte Einheiten, nicht alle Beteiligungen"},
            "stadt_buergschaften_2024": {"value_teur": None, "see": "stadt_beziehungen.buergschaften"},
        },
        "method_note": (
            "Investitionen Beteiligungen: Zugänge zu immateriellen Vermögensgegenständen, Sachanlagen und "
            "Finanzanlagen laut Jahresabschluss (HGB, Bericht S. 559), brutto vor Zuschüssen und Fördermitteln. "
            "Investitionen Kernhaushalt: 'Auszahlungen aus Investitionstätigkeit' im Finanzhaushalt des IKVS "
            "(Zahlungsgröße; hier das vorläufige Ist 2023, die Zusammensetzung ist im Datensatz nicht aufgeschlüsselt). "
            "Beide sind Bruttogrößen, aber bilanzieller Zugang vs. Zahlung: Zeitpunkt (Bauzeit, Anzahlungen) und "
            "Umfang (z. B. Finanzanlagen, aktivierte Eigenleistungen) können abweichen. Die Eigenbetriebe führen als "
            "Sondervermögen Sonderrechnungen (§ 115 Abs. 1 Nr. 3 HGO); die IKVS-Quelldateien enthalten keine Zeilen "
            "zu Eigenbetrieben. Zuschüsse der Stadt an Beteiligungen (S. 29: 34.192 TEUR in 2024) stammen aus dem "
            "Kernhaushalt; ob und wie weit sie in den Investitionen der Beteiligungen stecken, weist der Bericht nicht "
            "aus. Beide Werte stehen deshalb nebeneinander; ein Verhältnis wird nicht gebildet. "
            "Schulden: Die Kernhaushalt-Datei hat keinen Bestand. Bankverbindlichkeiten der Beteiligungen "
            "(Kreditinstitute) und 'Veränderung Verschuldung' (alle Verbindlichkeiten) sind mit dem Saldo aus "
            "Finanzierungstätigkeit (Netto-Zahlungsgröße) nicht gleichartig. Stadtbürgschaften (357.253 TEUR, "
            "Stand 31.12.2024) sind Eventual-, keine Bilanzverbindlichkeiten und überschneiden sich mit den "
            "Bankverbindlichkeiten der verbürgten Unternehmen; sie dürfen nicht addiert werden. Die Werte der "
            "Eigenbetriebe sind teils als 'vorl.' (vorläufig) gekennzeichnet; siehe member_status."),
    }


# ----------------------------------------------------------------------------- Kontext
def parse_klinikum_holding(text: str) -> dict:
    flat = norm(text)
    needed = {"vorlage_nr": r"Vorlage-Nr\. (\d{4}/\d{4})", "vorlage_vom": r"Vorlage vom: (\d{2}\.\d{2}\.\d{4})",
              "zusammenschluss_vorlage": r"Nr\. (2025/0251)", "magistrat_beschluss": r"Magistrat hat mit Beschluss vom (\d{2}\.\d{2}\.\d{4})",
              "stavo_beschluss": r"Stadtverordnetenversammlung mit Be-?\s*schluss vom (\d{2}\.\d{2}\.\d{4})",
              "aufsichtsrat_mitglieder": r"Aufsichtsrat besteht aus insgesamt (\d+) Mitgliedern"}
    out = {}
    for key, pattern in needed.items():
        m = re.search(pattern, flat.replace("Be- schluss", "Beschluss"))
        out[key] = m.group(1) if m else None
    gesellschafter = ('„Wissenschaftsstadt Darmstadt“' in flat and "AGAPLESION gemeinnützige AG" in flat)
    return {
        "source": f"{KLINIKUM_DOC}, PDF-S. 1–4", **out,
        "gesellschafter": ["Wissenschaftsstadt Darmstadt", "AGAPLESION gemeinnützige AG"] if gesellschafter else None,
        "stadt_anteil_pct": None,
        "stadt_anteil_note": "Die Vorlage nennt keine Beteiligungsquote (nur: zwei Gesellschafter, je ein Drittel "
                             "der Aufsichtsratsmitglieder entsandt). Keine Quote abgeleitet.",
        "kpi_effekt": "Geplanter Zusammenschluss der Klinikum Darmstadt GmbH mit der Agaplesion Elisabethenstift gGmbH "
                      "in einer Holding (Beschluss 2025). Die Kennzahlen im Bericht (GJ 2024) betreffen die Klinikum "
                      "Darmstadt GmbH vor dem Zusammenschluss; Zahlen der Holding liegen in den lokalen PDFs nicht vor.",
    }


def parse_strategie_check(pages: list[str]) -> dict:
    flat = norm(" ".join(pages))
    ok_gl = "Gesamtleistung von 4.035 Mio. EUR" in flat
    ok_bs = "Bilanzsumme von 6.465 Mio. EUR" in flat
    page = next((i + 1 for i, t in enumerate(pages) if "6.465 Mio" in norm(t)), None)
    return {"source": f"{STRATEGIE}, PDF-S. {page}", "fiscal_year": LATEST, "gesamtleistung_2024_mio_eur": 4035 if ok_gl else None,
            "bilanzsumme_2024_mio_eur": 6465 if ok_bs else None,
            "note": "Bestätigt die Berichtssummen (S. 20); kein eigener Datenstand."}


# ----------------------------------------------------------------------------- Gesamtlauf
def build(haushalt: dict | None = None) -> dict:
    pages = pdf_pages(REPORT_PDF)
    zs_lines, zs_pages = parse_zahlenspiegel(pages)
    entities, checks = {}, []
    for spec in ENTITIES:
        entity, entity_checks = extract_entity(pages, spec, zs_lines)
        entities[spec["id"]] = entity
        checks.extend(entity_checks)
    failed = [c for c in checks if not c["ok"]]
    if failed:
        raise ParseError(f"Querprüfung Zahlenspiegel ↔ Einzelseite fehlgeschlagen: {failed}")

    stadtkonzern = parse_stadtkonzern(pages)
    bad = [c for c in stadtkonzern["checks"] if not c["ok"]]
    if bad:
        raise ParseError(f"Seite 20: Summe der Geschäftsfelder ≠ ausgewiesene Summe: {bad}")
    vorlage_pages = pdf_pages(VORLAGE_PDF)
    vorlage = parse_vorlage("\n".join(vorlage_pages))
    vorlage_page = next(i + 1 for i, t in enumerate(vorlage_pages) if "Gesamtleistung von" in norm(t))
    vorlage_source = f"{VORLAGE}, PDF-S. {vorlage_page}"
    for entry in vorlage.values():
        entry["source"] = vorlage_source
        entry["history"][0]["source"] = vorlage_source
    relations = parse_beziehungen(pages)
    if not relations["zuschuesse_verlustausgleiche"]["empfaenger_2024"]["check_ok"]:
        raise ParseError("Zuschüsse 2024: Summe der Empfänger ≠ ausgewiesene Summe (S. 29)")
    cons = consolidation(entities)
    haushalt = haushalt if haushalt is not None else json.loads(HAUSHALT_KPI.read_text(encoding="utf-8"))
    comparison = compare_kernhaushalt(haushalt, cons, entities)
    comparison["schulden"]["stadt_buergschaften_2024"] = {
        "value_teur": relations["buergschaften"]["value"], "fiscal_year": LATEST,
        "source": relations["buergschaften"]["source"], "note": "Eventualverbindlichkeit, kein Bilanzposten."}

    reported_2023 = stadtkonzern["metrics"]["investitionen"]["history"][1]["value"]
    notes = [
        {"id": "Q1", "topic": "Investitionen Vorjahr",
         "text": f"Die Magistratsvorlage nennt für das Vorjahr Investitionen von {vorlage['investitionen']['history'][0]['value']} Mio. EUR; "
                 f"die Tabelle auf S. 20 weist für 2023 {reported_2023} Mio. EUR aus. Beide Werte stehen im selben "
                 "Berichtspaket; der Unterschied ist im Bericht nicht erklärt. Für 2023 werden die Einzelseiten "
                 "verwendet, die Konzernsumme von S. 20 nur als Berichtswert.",
         "conflict": vorlage["investitionen"]["history"][0]["value"] != reported_2023,
         "sources": [vorlage_source, stadtkonzern["source"]]},
        {"id": "Q2", "topic": "Jahresergebnis",
         "text": "Der Zahlenspiegel weist das Jahresergebnis vor Ergebnisübernahme aus, die GuV der Einzelseiten nach "
                 "Ergebnisübernahme (z. B. HEAG mobilo: −44.522 vs. 0 TEUR). Diese Datei führt beide getrennt; für "
                 "Vergleiche gilt 'jahresergebnis_vor_ergebnisuebernahme'."},
        {"id": "Q3", "topic": "Rundungsdifferenzen",
         "text": "Bilanz- und Kennzahlenseiten weichen vereinzelt um 1 TEUR ab (z. B. Eigenkapital bauverein AG 343.511 "
                 "vs. 343.510). Jede Metrik nutzt die in `source` genannte Seite; die Querprüfung toleriert 2 TEUR."},
        {"id": "Q4", "topic": "Beschäftigte",
         "text": "Der Bericht nennt 'Beschäftigte' = Arbeitnehmer + Auszubildende (S. 563), die Kennzahlenzeile "
                 "'Beschäftigte im Jahresdurchschnitt, Summe' enthält aber nur Arbeitnehmer. Diese Datei addiert "
                 "Arbeitnehmer und Auszubildende und prüft gegen den Zahlenspiegel. Es sind Jahresdurchschnitte, "
                 "keine Vollzeitäquivalente."},
        {"id": "Q5", "topic": "Stadt- und Kreis-Sparkasse",
         "text": "Bilanzsumme laut Zahlenspiegel (S. 38: 5.758.730 TEUR) und Bilanzseite (S. 495: 6.515.387 TEUR) "
                 "weichen im Bericht voneinander ab. Die Sparkasse ist nicht Teil der Konzernsummen und wird hier nicht "
                 "geführt."},
        {"id": "Q6", "topic": "Teilkonsolidierung",
         "text": "Die Konzernsummen auf S. 20 sind 'teilkonsolidiert'. Der Bericht erläutert nicht, welche "
                 "Konsolidierungsschritte angewandt wurden; sie sind aus den lokalen PDFs nicht nachvollziehbar."},
    ]

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "schema_version": 1,
        "fiscal_year_latest": LATEST,
        "units": "TEUR, sofern nicht anders angegeben; Prozentwerte als Zahl (z. B. 12.3 = 12,3 %)",
        "definitions": DEFINITIONS,
        "status_legend": "ausgewiesen = ohne Zusatz im Bericht; vorläufig = Spaltenkopf 'vorl.' (nur Eigenbetriebe)",
        "source_summary": {
            "primary": f"{BB} ({REPORT_PDF.name}, {len(pages)} Seiten)",
            "page_convention": ("Anlage 1: gedruckte Seitenzahl = PDF-Seite (für jede zitierte Einzelseite geprüft). "
                            "Übrige Dokumente: 'PDF-S.' = Seite im PDF, nicht die gedruckte Seitenzahl."),
            "documents": [
                {"id": "beteiligungsbericht_anlage_1", "file": f"Stadtwirtschaft/{REPORT_PDF.name}",
                 "used_for": "Zahlenspiegel, Einzelseiten, Konzernsummen, Leistungsbeziehungen, Kennzahlendefinitionen"},
                {"id": "beteiligungsbericht_anlage_2", "file": f"Stadtwirtschaft/{POSTER_PDF.name}",
                 "used_for": "Beteiligungsstruktur (Poster); nur zur Prüfung der Konzernzugehörigkeit, keine Zahlen übernommen"},
                {"id": "beteiligungsbericht_vorlage", "file": f"Stadtwirtschaft/{VORLAGE_PDF.name}",
                 "used_for": "Berichtssummen und Vorjahreswerte (Querprüfung)"},
                {"id": "klinikum_holding", "file": f"Stadtwirtschaft/{KLINIKUM_PDF.name}",
                 "used_for": "Kontext Holding-Gründung; keine Kennzahlen"},
                {"id": "stadtwirtschaftsstrategie_2030", "file": f"Stadtwirtschaft/{STRATEGIE_PDF.name}",
                 "used_for": "Bestätigung der Berichtssummen 2024; keine eigenen Kennzahlen"},
                {"id": "beteiligungskodex", "file": f"Stadtwirtschaft/{KODEX_PDF.name}",
                 "used_for": "keine Kennzahlen (Governance-Regeln)"}],
            "zahlenspiegel_pages": zs_pages,
        },
        "stadtkonzern_reported": {k: v for k, v in stadtkonzern.items() if k != "checks"},
        "vorlage_reported": vorlage,
        "entities": list(entities.values()),
        "stadt_beziehungen": relations,
        "consolidation": cons,
        "comparison_kernhaushalt": comparison,
        "context": {"klinikum_holding": parse_klinikum_holding("\n".join(pdf_pages(KLINIKUM_PDF))),
                    "strategie_check": parse_strategie_check(pdf_pages(STRATEGIE_PDF))},
        "cross_checks": {"zahlenspiegel_vs_einzelseite": checks,
                         "geschaeftsfelder_summe_vs_gesamt": stadtkonzern["checks"]},
        "data_quality_notes": notes,
    }


def write_json(payload: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        tmp_path = Path(tmp) / path.name
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                            encoding="utf-8")
        tmp_path.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    write_json(build(), args.out)
    print(f"geschrieben: {args.out}")


if __name__ == "__main__":
    main()
