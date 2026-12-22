#!/usr/bin/env python3
"""Liest alle HEAG-Beteiligungsberichte (ab 2008) in strukturierte, zitierfähige Dateien aus.

Eingabe: data/beteiligungsberichte/pdf/<Jahr>_bericht.pdf (siehe sync_beteiligungsberichte.py)
Ausgabe: data/beteiligungsberichte/  – Aufbau siehe docs/beteiligungsberichte.md

Arbeitsweise: `pdftotext -bbox` liefert jedes Wort mit Koordinaten. Werte werden über die x-Position
der Jahresspalte zugeordnet, nicht über ihre Reihenfolge. Es wird nichts geschätzt und nichts
korrigiert: Unlesbares bleibt als Originaltext stehen, Widersprüche landen in pruefung.csv.

Aufruf:  python3 scripts/extract_beteiligungsberichte.py [--jahr 2024 ...]   (--jahr: nur Vorschau)
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from difflib import SequenceMatcher
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data/beteiligungsberichte"
PDF_DIR = BASE / "pdf"

WORD_RE = re.compile(r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>')
NUMBER_RE = re.compile(r"[-+]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?%?")
YEAR_RE = re.compile(r"(?:\d\d\.\d\d\.1?)?20\d\d\*{0,2}|\d\d\.\d\d\.\d\d\*{0,2}")
STATUS_RE = re.compile(r"\(?(vorl\.|vorläufig|Ansatz|Plan)\)?")
MISSING = {"", "-", "–", "k.A.", "k.A", "k.a.", "n.a.", "n.v.", "-/-", "n/a"}
RUNNING_HEADER = "Beteiligungsbericht der Wissenschaftsstadt Darmstadt für das Geschäftsjahr".split()


# ------------------------------------------------------------------------------- Zahlen und Namen
def to_number(token: str) -> int | float | None:
    """Deutsche Zahl -> int/float. Alles andere (auch Tippfehler wie '590:966') -> None."""
    token = token.strip().replace("−", "-")
    if not NUMBER_RE.fullmatch(token):
        return None
    value = token.rstrip("%").replace(".", "").replace(",", ".")
    return float(value) if "." in value else int(value)


def slug(text: str) -> str:
    text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# Vereinheitlichte Kennzahl-IDs. Links: slug der gedruckten Bezeichnung ohne Einheit.
# Reihen mit geänderter Definition werden bewusst NICHT zusammengelegt (siehe Doku).
ALIASES = {
    "kapitalruecklagen": "kapitalruecklage", "gewinnruecklagen": "gewinnruecklage",
    "ruecklage": "ruecklagen",
    "forderungen_und_sonst_vermoegensgegenstaende": "forderungen_sonstige_vermoegensgegenstaende",
    "ergebnis_der_gewoehnl_geschaeftstaetigkeit": "ergebnis_gewoehnliche_geschaeftstaetigkeit",
    "ergebnis_der_gewoehnlichen_geschaeftstaetigkeit": "ergebnis_gewoehnliche_geschaeftstaetigkeit",
    "steuern_vom_einkommen_und_ertrag": "steuern_einkommen_ertrag",
    "steuern_vom_einkommen_und_vom_ertrag": "steuern_einkommen_ertrag",
    "abschreibungquote": "abschreibungsquote",
    "personalaufwand_je_beschaeftigte": "personalaufwand_je_beschaeftigte",
    "personalaufwand_je_beschaeftigte_r": "personalaufwand_je_beschaeftigte",
    "return_on_investment_roi": "roi",
    # Seit 2019 steht in der Zeile teils „Arbeitnehmer", teils „Beschäftigte"; beide ohne Azubis.
    "arbeitnehmer_im_jahresdurchschnitt_summe": "beschaeftigte_im_jahresdurchschnitt_summe",
    "arbeitnehmer_im_jahresdurchschnitt_maennlich": "beschaeftigte_im_jahresdurchschnitt_maennlich",
    "arbeitnehmer_im_jahresdurchschnitt_weiblich": "beschaeftigte_im_jahresdurchschnitt_weiblich",
    # 2008–2012: Gesamtzahl mit „davon Auszubildende"
    "beschaeftigte_im_jahresdurchschnitt": "beschaeftigte_im_jahresdurchschnitt_mit_davon_azubis",
    "bezug_oekostrom": "bezug_oekostrom",
}
PERSON_METRICS = re.compile(
    r"^(beschaeftigte|arbeitnehmer|mitarbeiter|auszubildende|davon_auszubildende|befristete)")
AGE_METRICS = {"altersdurchschnitt_beschaeftigte"}
PERCENT_METRICS = re.compile(
    r"(quote|intensitaet|rentabilitaet|grad|grades|grad_2|anteil.*|^roi|^roce)$|^frauenanteil|^kostendeckungsgrad")


def metric_id(label: str) -> str:
    base = slug(re.sub(r"\((TEUR|TPLN|PLN in tsd\.)\)", "", label))
    return ALIASES.get(base, base)


# ------------------------------------------------------------------------------- PDF -> Zeilen
class Word:
    __slots__ = ("x0", "y0", "x1", "y1", "t")

    def __init__(self, x0, y0, x1, y1, t):
        self.x0, self.y0, self.x1, self.y1, self.t = x0, y0, x1, y1, t

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2

    @property
    def yc(self):
        return (self.y0 + self.y1) / 2

    @property
    def rotated(self):
        return len(self.t) >= 3 and (self.y1 - self.y0) > 1.6 * (self.x1 - self.x0)


class Row(list):
    @property
    def y(self):
        return sum(w.yc for w in self) / len(self)

    def text(self) -> str:
        return " ".join(w.t for w in self)

    def cells(self, gap: float = 7.0) -> list[tuple[float, str]]:
        """Textblöcke, getrennt durch Lücken ab `gap` Punkten: [(x0, Text)]."""
        out: list[list] = []
        last = None
        for w in self:
            if last is None or w.x0 - last > gap:
                out.append([w.x0, w.t])
            else:
                out[-1][1] += " " + w.t
            last = w.x1
        return [(x, t) for x, t in out]


class Page:
    def __init__(self, number: int, words: list[Word]):
        self.number = number
        self.raw = words
        words = join_spaced(upright(drop_running_header(words)))
        self.rows = make_rows([w for w in words if not w.rotated])
        self.printed: int | None = None

    @property
    def lines(self) -> list[str]:
        return [r.text() for r in self.rows]


def drop_running_header(words: list[Word]) -> list[Word]:
    """Entfernt die gedrehte Kolumnenzeile am Seitenrand (sonst landen 'das', 'für', 'der' in Tabellen)."""
    anchors = [w for w in words if w.rotated and w.t in ("Beteiligungsbericht", "Wissenschaftsstadt", "Geschäftsjahr")]
    if len(anchors) < 3:
        return words
    x = sorted(w.x0 for w in anchors)[len(anchors) // 2]
    return [w for w in words if not (abs(w.x0 - x) < 2.5 and (w.t in RUNNING_HEADER or YEAR_RE.fullmatch(w.t)))]


def upright(words: list[Word]) -> list[Word]:
    """Dreht Querformatseiten, deren Text von unten nach oben läuft (Zahlenspiegel), in Leserichtung."""
    long = [w for w in words if len(w.t) >= 5]
    if not long or sum(w.rotated for w in long) < 0.7 * len(long):
        return words
    top = max(w.y1 for w in words) + 20
    return [Word(top - w.y1, w.x0, top - w.y0, w.x1, w.t) for w in words]


def join_spaced(words: list[Word]) -> list[Word]:
    """Fügt gesperrt gesetzten Text zusammen ('K onzes s ions abgaben'), nur auf betroffenen Seiten."""
    letters = sum(len(w.t) == 1 and w.t.isalpha() for w in words)
    if len(words) < 20 or letters < 0.12 * len(words):
        return words
    out: list[Word] = []
    for row in make_rows(words):
        for i, w in enumerate(row):
            if i and w.x0 - row[i - 1].x1 < 0.18 * (w.y1 - w.y0) and not w.rotated:
                last = out[-1]
                out[-1] = Word(last.x0, last.y0, w.x1, last.y1, last.t + w.t)
            else:
                out.append(w)
    return out


def make_rows(words: list[Word], tolerance: float = 3.2) -> list[Row]:
    rows: list[Row] = []
    for w in sorted(words, key=lambda w: w.yc):
        if rows and w.yc - rows[-1].y <= tolerance:
            rows[-1].append(w)
        else:
            rows.append(Row([w]))
    for row in rows:
        row.sort(key=lambda w: w.x0)
    return rows


def read_pdf(path: Path) -> list[Page]:
    text = subprocess.run(["pdftotext", "-bbox", str(path), "-"], check=True, capture_output=True).stdout
    pages = []
    for number, chunk in enumerate(text.decode("utf-8", errors="replace").split("<page ")[1:], 1):
        words = [Word(float(a), float(b), float(c), float(d),
                      html.unescape(t).replace("−", "-").replace("\u00ad", "-"))
                 for a, b, c, d, t in WORD_RE.findall(chunk)]
        pages.append(Page(number, [w for w in words if w.t.strip()]))
    # Gedruckte Seitenzahl: alleinstehende Zahl; der häufigste Versatz zur PDF-Seite gilt für Lücken.
    explicit = {}
    for page in pages:
        for row in page.rows[-3:] + page.rows[:2]:
            m = re.fullmatch(r"-?\s*(\d{1,3})\s*-?", row.text())
            if m and 0 <= page.number - int(m[1]) <= 40:
                explicit[page.number] = int(m[1])
                page.rows.remove(row)
                break
    offsets = Counter(n - p for n, p in explicit.items())
    common = offsets.most_common(1)[0][0] if offsets else 0
    for page in pages:
        value = page.number - common
        page.printed = value if value > 0 else None
    pages[0].offset_share = offsets[common] / max(1, len(explicit)) if offsets else 0  # type: ignore
    return pages


# ------------------------------------------------------------------------------- Jahrestabellen
class Header:
    """Kopfzeile mit Jahresspalten."""

    def __init__(self, row: Row):
        row = Header.visible(row)
        first = next(i for i, w in enumerate(row) if YEAR_RE.fullmatch(w.t))
        start = first
        while start > 0 and STATUS_RE.fullmatch(row[start - 1].t):
            start -= 1
        self.label = " ".join(w.t for w in row[:start])
        tokens = row[start:]
        years = [w for w in tokens if YEAR_RE.fullmatch(w.t)]
        self.years, self.heads = [], []
        for w in years:
            bare = w.t.rstrip("*")
            self.years.append(int(bare[-4:]) if re.search(r"20\d\d$", bare) else 2000 + int(bare[-2:]))
            self.heads.append(w.t)
        self.printed_years = list(self.years)
        if len(set(self.years)) < len(self.years):  # Druckfehler wie „2019 2020 2020": Spalten sind fortlaufend
            last = max(self.years) + (1 if self.years[-1] == self.years[-2] else 0)
            self.years = [last - len(years) + 1 + i for i in range(len(years))]
        self.status = [""] * len(years)
        after = bool(STATUS_RE.fullmatch(tokens[-1].t))  # „2008 (Ansatz)" statt „vorl. 2008"
        position = -1
        for w in tokens:
            if YEAR_RE.fullmatch(w.t):
                position += 1
            elif m := STATUS_RE.fullmatch(w.t):
                target = position if after else position + 1
                if 0 <= target < len(years):
                    self.status[target] = {"vorl.": "vorläufig"}.get(m[1], m[1])
        self.x = [w.x1 for w in years]
        spacing = min((b - a for a, b in zip(self.x, self.x[1:])), default=90)
        self.spacing = spacing
        self.left = years[0].x1 - 0.72 * spacing
        self.centers = [w.xc for w in years]

    @staticmethod
    def visible(row: Row) -> Row:
        """Ohne Jahreszahlen, die unter einem anderen Wort liegen (unsichtbarer Doppeltext, z. B. 2010 S. 307)."""
        def covered(w: Word) -> bool:
            return bool(YEAR_RE.fullmatch(w.t)) and any(
                o is not w and STATUS_RE.fullmatch(o.t) and min(w.x1, o.x1) - max(w.x0, o.x0) > 0.5 * (w.x1 - w.x0)
                for o in row)
        row = Row([w for w in row if not covered(w)])
        years = [i for i, w in enumerate(row) if YEAR_RE.fullmatch(w.t)]
        if len(years) < 2:
            return row
        # Fußnotenzeichen an der letzten Jahreszahl: „2015 ¹" oder zusammengezogen „2018¹"
        last = row[-1]
        if re.fullmatch(r"\d", last.t):
            row = Row(row[:-1])
        elif re.fullmatch(r"20\d\d\d", last.t) and years[-1] == len(row) - 2:
            row = Row([*row[:-1], Word(last.x0, last.y0, last.x1, last.y1, last.t[:4])])
        return row

    @staticmethod
    def matches(row: Row) -> bool:
        row = Header.visible(row)
        years = [i for i, w in enumerate(row) if YEAR_RE.fullmatch(w.t)]
        if not years:
            return False
        tail = row[years[0]:]
        return all(YEAR_RE.fullmatch(w.t) or STATUS_RE.fullmatch(w.t) for w in tail)

    def column(self, w: Word) -> int:
        return min(range(len(self.x)), key=lambda i: min(abs(self.x[i] - w.x1), abs(self.centers[i] - w.xc)))


def value_like(token: str) -> bool:
    return bool(re.search(r"\d", token)) or token in MISSING or token in ("k.", "A.", "a.", "n.", "ja", "nein", "<", ">", "<=", ">=", "#DIV/0!")


def split_row(row: Row, header: Header) -> tuple[str, list[str]]:
    label, cells = [], [[] for _ in header.x]
    heights = sorted(w.y1 - w.y0 for w in row)
    normal = heights[len(heights) // 2]
    for w in row:
        if re.fullmatch(r"\d", w.t) and w.y1 - w.y0 < 0.8 * normal:
            continue  # Fußnotenzeichen, sonst würde aus „2.045¹" der Wert „2.0451"
        if w.x0 >= header.left - 25 and w.x1 >= header.left and value_like(w.t):
            cells[header.column(w)].append(w.t)
        else:
            label.append(w.t)
    return " ".join(label), ["".join(c) for c in cells]


KENN_SECTIONS = {"Bilanz": "kennzahlen_bilanz", "Gewinn- und Verlustrechnung": "kennzahlen_guv",
                 "Personal": "kennzahlen_personal", "Nachhaltigkeit": "kennzahlen_nachhaltigkeit"}


GROUP_LABELS = ("Verbindlichkeiten", "Forderungen", "Eigenkapital")


def is_table_header(row: Row) -> bool:
    return bool(re.match(r"(Bilanz\s*\(|Gewinn- und Verlustrechnung\s*\(|Kennzahlen\s*\*?\s*im|Personal 20)", row.text())
                and Header.matches(row))


def parse_statement(page: Page) -> list[dict]:
    """Bilanz-/GuV-/Kennzahlenseite -> Zeilen mit bereich, bezeichnung, werte je Jahr."""
    out: list[dict] = []
    header, section, currency = None, "", "TEUR"
    pending: tuple[str, float] | None = None   # Beschriftung ohne Werte (Gruppe oder Umbruch)
    orphan: dict | None = None                 # Wertezeile ohne Beschriftung
    last_label, pending_x = "", 0.0
    for index, row in enumerate(page.rows):
        text = norm(row.text())
        if is_table_header(row):
            header = Header(row)
            if m := re.search(r"\((TEUR|TPLN|PLN in tsd\.)\)", header.label):
                currency = "TPLN" if "PLN" in m[1] else "TEUR"
            section = ("guv" if header.label.startswith("Gewinn") else "bilanz" if header.label.startswith("Bilanz")
                       else "kennzahlen_personal" if header.label.startswith("Personal") else "kennzahlen")
            pending = orphan = None
            continue
        if header is None:
            continue
        if text in ("Aktiva", "Passiva"):
            section = text.lower()
            continue
        if section.startswith("kennzahlen") and text in KENN_SECTIONS:
            section = KENN_SECTIONS[text]
            if section == "kennzahlen_nachhaltigkeit":
                out += parse_sustainability(page.rows[index + 1:], header, page)
                break
            continue
        if text.startswith(("* Erläuter", "*Erläuter", "** ", "* ", "Erläuterungen zu der")):
            break
        if text.startswith("Unternehmensspezifische"):
            section, pending, orphan = "kennzahlen_betrieb", None, None
            continue
        if section == "kennzahlen_betrieb" and (re.match(r"\d\)? [A-ZÄÖÜ].{45,}", text) or len(text) > 100):
            break  # Fußnoten unter der Tabelle
        label, values = split_row(row, header)
        label = norm(label)
        if section == "kennzahlen_betrieb":
            label = re.sub(r"(?<=[a-zA-Z)])\s?\d$", "", label)
        if not any(values):
            if orphan is not None and row.y - orphan["_y"] < 9 and label:
                orphan["bezeichnung"] = norm(orphan["bezeichnung"] + " " + label)
                orphan = None
            elif label:
                joined = pending and section in ("aktiva", "passiva") and row.y - pending[1] < 12.5 \
                    and pending[0] not in GROUP_LABELS
                pending = (norm(f"{pending[0]} {label}") if joined else label, row.y)
                pending_x = row[0].x0
            continue
        entry = {"bereich": section, "bezeichnung": label, "werte": values, "waehrung": currency,
                 "header": header, "seite": page.number, "_y": row.y}
        orphan = None
        if not label:
            entry["bezeichnung"] = pending[0] if pending and row.y - pending[1] < 9 else ""
            orphan = entry
            pending = None
        elif label.startswith("davon ") and section == "kennzahlen_personal" and re.match("davon (männ|weib)", label):
            entry["bezeichnung"] = f"{last_label} {label}"
        elif pending and pending[0] not in GROUP_LABELS and section in ("aktiva", "passiva") \
                and row.y - pending[1] < 12.5 and abs(row[0].x0 - pending_x) < 2:
            entry["bezeichnung"] = f"{pending[0]} {label}"
        elif pending and (label[0].islower() and not label.startswith("davon ")
                          or pending[0] in GROUP_LABELS
                          and row[0].x0 > 0 and pending[0] != label and section in ("aktiva", "passiva")
                          and indent_of(page, pending[0]) < row[0].x0 - 3):
            entry["bezeichnung"] = f"{pending[0]}: {label}"
        if label and not label.startswith("davon"):
            last_label = label
        out.append(entry)
    return out


def close_gaps(text: str) -> str:
    """Gesperrt gesetzte Tabellen (2024 S. 503/505): „A nlagev ermögen" -> „Anlagevermögen"."""
    text = re.sub(r"\b([A-ZÄÖÜ]) (?=[a-zäöü]{3})", r"\1", text)
    return re.sub(r"(?<=\w)(v|w) (?=(?:er|ählt)[a-zäöü]*)", r"\1", text)


def parse_brief(page: Page) -> list[dict]:
    """Kurzübersicht (Gesamtleistung, Ergebnis, Bilanzsumme ...) auf Stammseiten ohne eigene Bilanz."""
    out, header, currency, selected = [], None, "TEUR", False
    for row in page.rows:
        if Header.matches(row) and close_gaps(row.text()).startswith("Ausgewählte Kennzahlen"):
            header, selected = Header(row), True
            continue
        if selected and re.match(r"\*|Da die ", row.text()):
            break
        if Header.matches(row) and norm(Header(row).label) in ("TEUR", "Übersicht", "TPLN", "", "Übersicht (TEUR)"):
            header = Header(row)
            currency = "TPLN" if "PLN" in header.label else "TEUR"
            continue
        if header is None:
            continue
        label, values = split_row(row, header)
        label = close_gaps(label) if selected else label
        if not any(values) or not selected and not re.match(r"(Gesamtl|Jahreserg|Eigenk|Bilanzs|Invest|Kredit|Besch|Mitarb|Umsatz|Verbind|"
                                           r"Bank|Arbeitn|Ausz)", label):
            continue
        out.append({"bereich": "kurzuebersicht", "bezeichnung": norm(label), "werte": values,
                    "waehrung": currency, "header": header, "seite": page.number, "_y": row.y})
    return out


def indent_of(page: Page, label: str) -> float:
    return next((r[0].x0 for r in page.rows if norm(r.text()) == label), 0.0)


def parse_sustainability(rows: list[Row], header: Header, page: Page) -> list[dict]:
    """Nachhaltigkeit: mehrzeilige Zellen; jede Zellzeile gehört zur nächstgelegenen Beschriftung."""
    labels, pieces = [], []
    left = header.left - 10
    for row in rows:
        if re.match(r"\*+ ?Erläuter|Erläuterungen zu", row.text()):
            break
        # Zellgrenze zwischen Beschriftung und Antwort: Antworten sind um die Spaltenmitte gesetzt.
        texts = [w for w in row if w.xc < left]
        if texts:
            labels.append([row.y, norm(" ".join(w.t for w in texts))])
        for w in row:
            if w.xc >= left:
                pieces.append((row.y, min(range(len(header.centers)), key=lambda i: abs(header.centers[i] - w.xc)), w))
    merged = []
    for y, text in labels:
        if merged and (text[0].islower() or merged[-1][1].endswith("-")) and y - merged[-1][0] < 14:
            merged[-1][1] = norm(merged[-1][1] + " " + text)
        else:
            merged.append([y, text])
    out = []
    grid = defaultdict(list)
    for y, col, w in pieces:
        if merged:
            nearest = min(range(len(merged)), key=lambda i: abs(merged[i][0] - y))
            grid[nearest, col].append((y, w.x0, w.t))
    for i, (y, text) in enumerate(merged):
        values = []
        for col in range(len(header.x)):
            value = " ".join(t for *_, t in sorted(grid[i, col], key=lambda p: (round(p[0]), p[1])))
            values.append(norm(re.sub(r"(\w)- (\w)", r"\1-\2", value)))
        if any(values):
            out.append({"bereich": "kennzahlen_nachhaltigkeit", "bezeichnung": text, "werte": values,
                        "waehrung": "", "header": header, "seite": page.number, "_y": y})
    return out


# ------------------------------------------------------------------------------- Seiten -> Einheiten
ORGANS = ("Geschäftsführung", "Vorstand", "Aufsichtsrat", "Beirat", "Betriebskommission", "Betriebsleitung",
          "Verwaltungsrat", "Zweckverbandsvorstand", "Verbandsversammlung", "Verbandsvorstand", "Werkleitung",
          "Werkskommission", "Kuratorium", "Stiftungsrat", "Institutsleitung", "Vorstandschaft",
          "Gesellschafterausschuss", "Betriebsausschuss")
ORGANS_WITHOUT_LIST = ("Gesellschafterversammlung", "Hauptversammlung", "Stadtverordnetenversammlung", "Magistrat")
HEADINGS = ("Darstellung Unternehmenszweck", "Erfüllung öffentlicher Zweck", "Beteiligungsverhältnisse",
            "Organe der Gesellschaft", "Bericht zur wirtschaftlichen Lage", "Unternehmenszweck")
TABLE_PAGES = ("bilanz", "guv", "kennzahlen")
STAMM_KEYS = ("Anschrift", "Kontakt", "Gründung", "Handelsregister")


def page_kind(page: Page) -> str:
    lines = [norm(x) for x in page.lines]
    if any("Summe Aktiva" in x for x in lines) and any(is_table_header(r) for r in page.rows):
        return "bilanz"
    if any(re.match(r"Kennzahlen\s*\*?\s*im Überblick", x) for x in lines):
        return "kennzahlen"
    if any(is_table_header(r) and r.text().startswith("Gewinn") for r in page.rows):
        return "guv"
    if any(x.startswith("Anschrift:") for x in lines):
        return "stamm"
    if any(x.lower().startswith("zahlenspiegel für das geschäftsjahr") for x in lines):
        return "zahlenspiegel"
    return "text"


def page_title(page: Page, kind: str) -> str:
    stop = {"bilanz": r"(Bilanz|Gewinn- und Verlust).*\(|Aktiva$", "guv": r"Gewinn- und Verlust.*\(", "kennzahlen": r"Kennzahlen\s*\*?\s*im",
            "stamm": r"Anschrift:"}.get(kind)
    title = []
    for line in page.lines[:6]:
        if stop and re.match(stop, line):
            break
        title.append(line)
        if not stop:
            break
    return re.sub(r"^Ausgewählte Beteiligungen mit städtischer Anteilsquote unter 20 ?% ", "", norm(" ".join(title)))


def same_title(a: str, b: str) -> bool:
    a, b = (re.sub(r"[^a-z0-9]", "", slug(x)) for x in (a, b))
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))))


def continues_title(text: str, title: str, already: int) -> bool:
    """Gehört die (already+1)-te Zeile noch zum Titel? Ab der zweiten muss der Titel selbst weitergehen."""
    return same_title(text, title) if not already else slug(title).startswith(slug(text))


def group_entities(pages: list[Page]) -> tuple[list[dict], list[Page]]:
    entities: list[dict] = []
    general: list[Page] = []
    current: dict | None = None
    for page in pages:
        page.kind = page_kind(page)  # type: ignore[attr-defined]
        if not page.rows:
            continue
        kind, title = page.kind, page_title(page, page.kind)  # type: ignore[attr-defined]
        if kind == "zahlenspiegel":
            current = None
            continue
        if kind == "stamm":
            current = {"titles": [title], "pages": [page], "has": {"stamm"}}
            entities.append(current)
            continue
        if kind in TABLE_PAGES:
            fits = current is not None and kind not in current["has"] and (
                not title or same_title(title, current["titles"][-1]) or same_title(title, current["titles"][0])
                or (kind == "kennzahlen" and current["pages"][-1].number == page.number - 1
                    and "bilanz" in current["has"]))
            if not fits:
                if current is not None and "stamm" in current["has"] and "bilanz" not in current["has"] \
                        and kind == "bilanz" and page.number - current["pages"][-1].number <= 1 \
                        and title and not title.startswith("Teilkonzern"):
                    fits = True  # abweichend gedruckter Titel direkt nach der Stammseite
                    current["title_conflict"] = (current["titles"][0], title)
                else:
                    current = {"titles": [], "pages": [], "has": set()}
                    entities.append(current)
            current["has"].add(kind)
            if title:
                current["titles"].append(title)
            current["pages"].append(page)
            continue
        if current is not None and page.number == current["pages"][-1].number + 1 \
                and re.match(r"Übersicht 20\d\d", title):
            current["pages"].append(page)
            continue
        first_two = norm(" ".join(page.lines[:2]))
        if current is not None and any(same_title(t, x) for t in current["titles"] for x in (title, first_two)):
            current["pages"].append(page)
        elif current is not None and page.number == current["pages"][-1].number + 1 and \
                not re.match(r"(Geschäftsfeld|Überblick|GESCHÄFTSFELD|Teilkonzern|LEISTUNGS|ERLÄUTER|BETEILIGUNGS|Beteiligungsübersicht)",
                             title) and re.search(
                    r"wirtschaftlichen Lage|Bezüge de|Vergütung|Bestätigungsvermerk|Beteiligungskodex|Geschäftsjahr",
                    " ".join(page.lines)):
            current["pages"].append(page)
        else:
            current = None
            general.append(page)
    for e in entities:
        names = Counter(e["titles"])
        e["name"] = max(names, key=lambda t: (names[t] >= 2, len(t))) if names else "?"
    return entities, general


def entity_kind(name: str) -> str:
    if re.search(r"\(Teilkonzern\)|^Teilkonzern", name):
        return "teilkonzern"
    if re.fullmatch(r"HEAG[ -]Konzern", name):
        return "konzern"
    if "Eigenbetrieb" in name or re.search(r"\((EAD|IDA)\)", name):
        return "eigenbetrieb"
    if "weckverband" in name or "DADINA" in name:
        return "zweckverband"
    if "Sparkasse" in name:
        return "sparkasse"
    return "gesellschaft"


# ------------------------------------------------------------------------------- Stammseiten
def parse_master(entity: dict) -> dict:
    """Stammdaten, Eigentümer, Beteiligungen, Organe und Texte aus den Nicht-Tabellenseiten."""
    info = {k.lower(): "" for k in STAMM_KEYS}
    owners, organs, sections = [], [], []
    mode, key, name_buffer = "titel", None, ""
    organ, columns, listed, group = "", {}, False, ""
    heading, buffer, start_page = "", [], 0

    def flush():
        if heading and buffer:
            sections.append({"ueberschrift": heading, "seite": start_page, "text": join_lines(buffer)})

    for page in entity["pages"]:
        if page.kind in TABLE_PAGES:
            continue
        rows = page.rows
        skip = 0
        while skip < min(3, len(rows)) and page.kind != "stamm" \
                and norm(rows[skip].text()).rstrip(":") not in HEADINGS + ORGANS and any(
                continues_title(norm(" ".join(r.text() for r in rows[:skip + 1])), t, skip) for t in entity["titles"]):
            skip += 1
        for row in rows[skip:]:
            text = norm(row.text())
            m = re.match(r"(Anschrift|Kontakt|Gründung|Handelsregister):\s*(.*)", text)
            if m and mode in ("titel", "stamm"):
                mode, key = "stamm", m[1].lower()
                info[key] = m[2]
                continue
            bare = text.rstrip(":")
            if bare in HEADINGS:
                flush()
                heading, buffer, start_page = bare, [], page.number
                mode = {"Beteiligungsverhältnisse": "eigentum", "Organe der Gesellschaft": "organliste"}.get(bare, "text")
                key, name_buffer = None, ""
                continue
            if mode == "titel":
                continue
            if mode == "stamm" and (m := re.match(r"(Anteilsbesitz|Vertreter(?:in)?) der Stadt[^:]*:\s*(.*)", text)):
                key = None
                if m[1] == "Anteilsbesitz" and (share := re.match(r"([\d,]+) ?%", m[2])):
                    owners.append({"art": "gesellschafter", "name": "Wissenschaftsstadt Darmstadt",
                                   "anteil_pct": float(share[1].replace(",", ".")), "seite": page.number})
                sections.append({"ueberschrift": text.split(":")[0], "seite": page.number, "text": m[2]})
                continue
            if mode == "stamm":
                if key:
                    info[key] = norm(info[key] + " " + text)
                continue
            if re.match(r"(Bezüge|Vergütung) (de[sr]|für) ", text) and len(text) < 60:
                flush()
                heading, buffer, start_page = bare, [], page.number
                mode, columns = "bezuege", {}
                continue
            if mode in ("organliste", "organ", "bezuege") and bare in ORGANS:
                # Zuerst werden nur die Organe aufgezählt; die Wiederholung leitet die Namensliste ein.
                if listed_before(entity, bare) or mode != "organliste":
                    if mode == "bezuege":
                        flush()
                        heading, buffer = "", []
                    mode, organ, columns, group = "organ", bare, {}, ""
                else:
                    entity.setdefault("_organs", set()).add(bare)
                continue
            if mode == "organ" and bare in ORGANS_WITHOUT_LIST:
                continue
            if mode == "eigentum":
                buffer.append(text)
                if bare in ("Gesellschafter", "Träger", "Beteiligungen", "Mitglieder", "Verbandsmitglieder"):
                    key, name_buffer = ("beteiligung" if bare == "Beteiligungen" else "gesellschafter"), ""
                    continue
                m = re.match(r"(.*?)\s*(?:(\d{1,3}(?:,\d+)?)\s*%)$", text)
                if m and key:
                    label = norm(name_buffer + " " + m[1])
                    owners.append({"art": key, "name": label, "anteil_pct": float(m[2].replace(",", ".")),
                                   "seite": page.number})
                    name_buffer = ""
                elif key:
                    name_buffer = norm(name_buffer + " " + text)
                continue
            if mode == "organ":
                if re.match(r"Name, ?Vorname", text):
                    columns = {t: x for x, t in row.cells(5) for t in [t]}
                    continue
                parse_person(row, text, organ, columns, group, organs, page)
                if m := re.match(r"(.+?),? vertreten( durch:?)?$", text):
                    group = m[1]
                continue
            if mode in ("text", "bezuege"):
                buffer.append(text)
    flush()
    return {"stamm": {k: norm(v) for k, v in info.items()}, "eigentum": owners, "organe": organs,
            "texte": sections}


def listed_before(entity: dict, organ: str) -> bool:
    return organ in entity.get("_organs", set())


PAY_RE = re.compile(r"(k\. ?A\.|n\. ?a\.|-|[\d.,]+ ?(TEUR|EUR|€)( .*)?|[\d.]+,\d+)$")


def parse_person(row: Row, text: str, organ: str, columns: dict, group: str, organs: list, page: Page) -> None:
    if text.endswith((":", "vertreten")) or len(text) > 130 or text in ("sowie", "durch", "und"):
        return
    cells = row.cells(6)
    if not columns:  # 2008/2009: „Vorname   Nachname   Funktion" ohne Kopfzeile
        # „Förster-Heldmann Stadtverordnete": Amtsbezeichnung ohne Spaltenabstand hinter dem Nachnamen
        if len(cells) >= 2 and (m := re.fullmatch(r"(.+?) (Stadtverordneter?|Stadtr[aä]t(?:in)?)", cells[1][1])):
            cells = [cells[0], (cells[1][0], m[1]), (cells[1][0] + 1, m[2]), *cells[2:]]
        if len(cells) >= 2 and " " in cells[0][1] and re.search(r"Vorsitz|meister|[Ss]tadtr[aä]t|Stadtverordnet", cells[1][1]):
            first, last = cells[0][1].rsplit(" ", 1)  # Vor- und Nachname ohne Spaltenabstand gedruckt
            cells = [(cells[0][0], first), (cells[0][0], last), *cells[1:]]
        if 2 <= len(cells) <= 4 and all(len(t) < 60 for _, t in cells):
            person = {"organ": organ, "name": f"{cells[1][1]}, {cells[0][1]}", "titel": "",
                      "position": " ".join(t for _, t in cells[2:]), "verguetung": "", "vertritt": group,
                      "seite": page.number}
            organs.append(person)
        return
    name_x = min(columns.values())
    position_x = columns.get("Position", 1e9)
    if cells[0][0] > name_x + 25:  # Fortsetzungszeile eines umbrochenen Titels
        if organs and organs[-1]["organ"] == organ:
            for x, t in cells:
                field = "position" if x >= position_x - 8 else "titel"
                organs[-1][field] = norm(re.sub(r"(\w)- (?=[a-zäöü])", r"\1", organs[-1][field] + " " + t))
        return
    if len(cells) == 1 and re.fullmatch(r"[A-ZÄÖÜ][a-zäöüß]+", text) and organs and organs[-1]["organ"] == organ:
        organs[-1]["name"] += " " + text  # umbrochener Vorname (2024 S. 105)
        return
    if "," not in cells[0][1] and "," in text[:25]:  # „Leme , Dr. Zijad"
        cells = [(cells[0][0], norm(cells[0][1] + " " + cells[1][1]).replace(" ,", ",")), *cells[2:]]
    person = {"organ": organ, "name": cells[0][1], "titel": "", "position": "", "verguetung": "",
              "vertritt": group, "seite": page.number}
    rest = cells[1:]
    if rest and "Vergütung" in columns and rest[-1][0] > columns["Vergütung"] - 45:
        person["verguetung"] = rest.pop()[1]
    for x, t in rest:
        field = "position" if x >= position_x - 8 else "titel"
        person[field] = norm(person[field] + " " + t)
    organs.append(person)


def join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        if out.endswith("-") and line[:1].islower() and not re.match(r"(und|oder|sowie|bzw)\b", line):
            out = out[:-1] + line
        else:
            out += ("\n" if out else "") + line
    return out


# ------------------------------------------------------------------------------- Zahlenspiegel
ZS_10 = ["anteil_unmittelbar_pct", "anteil_mittelbar_pct", "gesamtleistung_teur",
         "jahresergebnis_vor_ergebnisuebernahme_teur", "eigenkapital_teur", "bilanzsumme_teur",
         "investitionen_teur", "beschaeftigte", "roce_pct", "kostendeckungsgrad_pct"]
ZS_11 = ZS_10[:4] + ["gezeichnetes_kapital_teur"] + ZS_10[4:]


def parse_overview(pages: list[Page]) -> tuple[list[dict], list[str]]:
    rows_out, problems = [], []
    field = "Konzern/Teilkonzerne"
    for page in pages:
        if page_kind(page) != "zahlenspiegel":
            continue
        unit_index = next((i for i, r in enumerate(page.rows) if "unmittelbar" in [w.t for w in r]
                           and "mittelbar" in [w.t for w in r]), None)
        if unit_index is None:
            problems.append(f"S. {page.number}: Spaltenkopf nicht gefunden")
            continue
        unit_row = page.rows[unit_index]
        cols = [w for w in unit_row if w.t in ("unmittelbar", "mittelbar", "TEUR", "Ø", "%")]
        names = {10: ZS_10, 11: ZS_11}.get(len(cols))
        if names is None:
            problems.append(f"S. {page.number}: {len(cols)} Spalten")
            continue
        left = cols[0].x0 - 14
        name_x = next((w.x0 for w in unit_row if w.t.startswith("Gesellschaft")), 60)
        pending: tuple[str, float] | None = None
        open_row: dict | None = None
        for row in page.rows[unit_index + 1:]:
            row = Row([w for w in row if not (w.x1 < name_x and re.fullmatch(r"-|-?\s*\d+\s*-?|–", w.t))])
            if not row:
                continue
            text = norm(row.text())
            if m := re.match(r"Geschäftsfeld (.+)", text):
                field, pending, open_row = m[1], None, None
                continue
            if m := re.match(r"(Eigenbetriebe|Zweckverbände|Teilkonzern\w*|HEAG-Konzern)$", text):
                field, pending, open_row = m[1], None, None
                continue
            values = [""] * len(cols)
            label = []
            for w in row:
                if w.xc < left or not value_like(w.t):
                    label.append(w.t)
                else:
                    i = min(range(len(cols)), key=lambda i: abs(cols[i].xc - w.xc))
                    values[i] += w.t
            # Verdeckter Alttext hinter dem sichtbaren Wert (2012 S. 39/40): „-8,7%2,6%", „k.A.0"
            values = [re.sub(r"^(-?[\d.,]+%|k\.A\.)-?\d[\d.,]*%?$", r"\1", v) for v in values]
            label_text = norm(" ".join(label))
            if sum(bool(v) for v in values) < 3:
                if open_row is not None and row.y - open_row["_y"] < 8.5 and label_text:
                    open_row["gesellschaft"] = norm(open_row["gesellschaft"] + " " + label_text)
                    open_row = None
                elif label_text and len(label_text) < 110:
                    pending = (label_text, row.y)
                continue
            entry = {"geschaeftsfeld": field, "gesellschaft": label_text, "seite": page.number, "_y": row.y,
                     **dict(zip(names, values))}
            open_row = None
            if not label_text:
                entry["gesellschaft"] = pending[0] if pending and row.y - pending[1] < 8.5 else ""
                open_row = entry
            pending = None
            rows_out.append(entry)
    return rows_out, problems


# ------------------------------------------------------------------------------- Stadtweite Tabellen
def parse_city_tables(pages: list[Page]) -> list[dict]:
    """Jahrestabellen außerhalb der Einzelseiten: Zuschüsse, Ausschüttungen, Konzessionsabgaben usw."""
    out = []
    for page in pages:
        text = " ".join(page.lines)
        if not re.search(r"Konzessionsabgabe|Ausschüttung|Zuschüsse|Bürgschaft|Kapitalzuführung", text):
            continue
        header, table, caption = None, "", ""
        pending: tuple[str, float] | None = None
        orphan = None
        for row in page.rows:
            line = norm(row.text())
            if Header.matches(row) and sum(bool(YEAR_RE.fullmatch(w.t)) for w in row) >= 2:
                header = Header(row)
                unit = "TEUR" if re.search("TEUR", header.label + caption) else ""
                table = city_table(caption if header.label in ("TEUR", "", "in TEUR") else header.label)
                if not table and out and out[-1]["seite"] == page.number - 1:
                    table = out[-1]["tabelle"]  # Tabelle läuft auf der nächsten Seite weiter
                pending = orphan = None
                continue
            if re.match(r"(Konzessionsabgaben|Ausschüttungen|Bürgschafts|Zuschüsse|Kapitalzuführung|Verlustausgleich|"
                        r"Gewinnausschüttung|Bürgschaften)", line) and len(line) < 85 and not line.endswith(".") and not any(to_number(w.t) for w in row[1:]):
                caption, header = line, None
                continue
            if header is None:
                continue
            label, values = split_row(row, header)
            label = norm(label)
            if not any(values):
                if orphan is not None and row.y - orphan["_y"] < 9:
                    orphan["position"] = norm(orphan["position"] + " " + label)
                elif len(label) > 95:
                    header = None
                else:
                    pending = (label, row.y)
                orphan = None
                continue
            entry = {"tabelle": table, "position": label, "einheit": unit, "werte": values, "header": header,
                     "seite": page.number, "_y": row.y}
            orphan = None
            if not label:
                entry["position"] = pending[0] if pending and row.y - pending[1] < 9 else ""
                orphan = entry
            elif pending and row.y - pending[1] < 15 and (label[0].islower() or pending[0].endswith(("&", "-", "und"))
                                                          or pending[0].startswith(("Eigenbetrieb", "Zweckverband"))):
                entry["position"] = norm(pending[0] + " " + label)
            elif re.match(r"%.?\s?-?Anteil", label) and out:
                entry["position"] = re.sub(r": Anteil$", "", out[-1]["position"]) + ": Anteil"
            pending = None
            if any(v.endswith("%") for v in values):
                entry["einheit"] = "%"
            out.append(entry)
    return out


def city_table(text: str) -> str:
    for key, name in (("Konzession", "Konzessionsabgaben an die Stadt"), ("usschüttung", "Ausschüttungen an die Stadt"),
                      ("Darlehen", "Bürgschaften der Stadt"), ("Bürgschaft", "Bürgschaften der Stadt"),
                      ("Zusch", "Zuschüsse und Verlustausgleiche der Stadt"),
                      ("Verlustausgl", "Zuschüsse und Verlustausgleiche der Stadt"),
                      ("Kapitalzuf", "Kapitalzuführungen der Stadt")):
        if key in text:
            return name
    return text


def parse_group_figures(pages: list[Page], year: int) -> list[dict]:
    """Kerngrößen des Stadtkonzerns je Geschäftsfeld (gedrehte Spaltenköpfe, mehrere Jahresblöcke)."""
    out = []
    for page in pages:
        if "Kerngrößen des Stadtkonzerns" not in " ".join(page.lines):
            continue
        tall = [w for w in page.raw if w.rotated and w.y1 < 260]
        first = next((r for r in page.rows if re.fullmatch(r"Geschäftsjahr 20\d\d", norm(r.text()))), None)
        if first is None or not tall:
            continue
        xs: list[list[Word]] = []
        for w in sorted((w for w in page.raw if w.yc < first.y - 8 and w.x0 > 215 and w.y0 > 90
                         and (w.rotated or w.t == "&" or len(w.t) < 3)), key=lambda w: w.xc):
            if xs and w.xc - xs[-1][-1].xc <= 13.5:
                xs[-1].append(w)
            else:
                xs.append([w])
        columns = []
        for group in xs:
            lines = defaultdict(list)
            for w in group:
                lines[round(w.xc)].append(w)
            name = " ".join(" ".join(w.t for w in sorted(ws, key=lambda w: -w.yc)) for _, ws in sorted(lines.items()))
            columns.append((sum(w.xc for w in group) / len(group), norm(name)))
        current = None
        for row in page.rows:
            line = norm(row.text())
            if m := re.fullmatch(r"Geschäftsjahr (20\d\d)", line):
                current = int(m[1])
                continue
            if current is None or not re.match(r"(Investitionen|Bilanzsumme|Gesamtleistung|Jahresergebnis|Anzahl)", line):
                continue
            label = norm(" ".join(w.t for w in row if w.xc < columns[0][0] - 14))
            cells = defaultdict(str)
            for w in row:
                if w.xc >= columns[0][0] - 14:
                    cells[min(range(len(columns)), key=lambda i: abs(columns[i][0] - w.xc))] += w.t
            for i, (_, name) in enumerate(columns):
                if cells[i]:
                    out.append({"jahr": current, "kennzahl": label, "geschaeftsfeld": name, "wert": cells[i],
                                "seite": page.number})
    return out


# ------------------------------------------------------------------------------- Ein Bericht
def unit_for(metric: str, values: list[str], section: str, currency: str, label: str = "") -> str:
    if section == "kennzahlen_betrieb":
        if any(v.endswith("%") for v in values) or "quote" in metric and "je_einwohner" not in metric:
            return "%"
        m = re.search(r"\(([^)]*)\)$|\bin (Mio\. \S+|TEUR|EUR\S*|T€|€\S*|GWh|kWh|km|Tsd\.\S*|t|m²|m³)", label)
        return norm(m[1] or m[2]) if m else ""
    if section == "kennzahlen_nachhaltigkeit":
        return "Text"
    if any(v.endswith("%") for v in values) or (section.startswith("kennzahlen") and PERCENT_METRICS.search(metric)):
        return "%"
    if metric in AGE_METRICS:
        return "Jahre"
    if PERSON_METRICS.match(metric):
        return "Personen"
    return currency


def extract_year(year: int) -> dict:
    pages = read_pdf(PDF_DIR / f"{year}_bericht.pdf")
    entities, general = group_entities(pages)
    printed = {p.number: p.printed for p in pages}
    result = {"jahr": year, "seiten": len(pages), "versatz_anteil": pages[0].offset_share,  # type: ignore
              "bilanzseiten": sum(p.rows != [] and getattr(p, "kind", "") == "bilanz" for p in pages),
              "gedruckt": printed, "einheiten": [], "allgemein": [], "hinweise": []}
    for e in entities:
        rows = []
        for page in e["pages"]:
            if page.kind in TABLE_PAGES or "bilanz" not in e["has"]:
                parsed = parse_statement(page) if page.kind in TABLE_PAGES else parse_brief(page)
                if not parsed and page.kind in TABLE_PAGES:
                    result["hinweise"].append(f"S. {page.number} {e['name']}: Tabelle ohne lesbare Werte")
                for r in parsed:
                    if not r["bezeichnung"] and not any(to_number(v) for v in r["werte"]):
                        continue  # „k.A."/„0" in einer Zwischenüberschrift (2015 S. 480, 2022 S. 498)
                    h = r["header"]
                    metric = metric_id(r["bezeichnung"])
                    rows.append({"seite": r["seite"], "bereich": r["bereich"], "kennzahl": metric,
                                 "bezeichnung": r["bezeichnung"],
                                 "einheit": unit_for(metric, r["werte"], r["bereich"], r["waehrung"], r["bezeichnung"]),
                                 "jahre": h.years, "gedruckte_jahre": h.printed_years, "koepfe": h.heads, "status": h.status, "werte": r["werte"]})
        master = parse_master(e)
        if "title_conflict" in e:
            result["hinweise"].append("S. %d: Titel wechselt innerhalb des Blocks: %r / %r" % (
                e["pages"][0].number, *e["title_conflict"]))
        result["einheiten"].append({"name": e["name"], "art": entity_kind(e["name"]),
                                    "seiten": [p.number for p in e["pages"]], "teile": sorted(e["has"]),
                                    "zeilen": rows, **master})
    result["zahlenspiegel"], problems = parse_overview(pages)
    result["hinweise"] += [f"Zahlenspiegel {p}" for p in problems]
    result["stadt"] = [{**{k: v for k, v in r.items() if k not in ("header", "_y")}, "jahre": r["header"].years,
                        "gedruckte_jahre": r["header"].printed_years}
                       for r in parse_city_tables(general)]
    result["kerngroessen"] = parse_group_figures(general, year)
    for page in general:
        body = join_lines([norm(x) for x in page.lines])
        if len(body) > 60:
            result["allgemein"].append({"seite": page.number, "text": body})
    beilage = PDF_DIR / f"{year}_zahlenspiegel.pdf"
    if beilage.exists():
        result["zahlenspiegel_beilage"], _ = parse_overview(read_pdf(beilage))
    return result


def run_years(years: list[int]) -> list[dict]:
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        return list(pool.map(extract_year, years))


# ------------------------------------------------------------------------------- Verknüpfung über die Jahre
def register_number(text: str) -> str:
    """'HRB 233 200, Amtsgericht Berlin' -> 'HRB 233200 Berlin'."""
    m = re.search(r"HR\s?([AB])\s*:?\s*([\d ]+\d)", text)
    if not m:
        return ""
    court = re.search(r"(?:Amtsgericht|AG|Registergericht)\s+([A-ZÄÖÜ][\w.-]+(?: am Main| a\. ?M\.)?)", text)
    return f"HR{m[1]} {m[2].replace(' ', '')} {court[1] if court else ''}".strip()


# Von Hand geprüfte Umbenennungen, die weder Name noch Registernummer noch Zahlen verbinden.
SAME_ENTITY = (
    (r"^eigenbetrieb_baeder", "eigenbetrieb_baeder"),
    (r"^eigenbetrieb_buergerhaeuser", "eigenbetrieb_buergerhaeuser"),
    (r"^eigenbetrieb_kulturinstitute", "eigenbetrieb_kulturinstitute"),
    (r"^eigenbetrieb_(abfallwirtschaft_und_stadtreinigung|fuer_komm)", "ead"),
    (r"^(eigenbetrieb_)?immobilienmanagement_", "ida"),
    (r"gesundheitsamt_(der|fuer_die)_stadt|gesundheitsamt_der_wissenschaftsstadt", "gesundheitsamt"),
    (r"^(hse|entega)_solarpark_lauingen_verwaltungs", "solarpark_lauingen_verwaltung"),
    (r"^(hse|entega)_windpark_haiger_verwaltungs", "windpark_haiger_verwaltung"),
    (r"^arge_kilb_ded", "arge_kilb_ded"),
    (r"^darmstaedter_stadtentwicklungs_gmbh_co_kg", "dse"),
    (r"^zas_zweckverband_abfall|^zweckverband_abfallverwertung", "zas"),
)


def name_key(name: str) -> str:
    key = re.sub(r"(^|_)(i_l|in_liquidation)$", "", slug(name))
    return next((target for pattern, target in SAME_ENTITY if re.search(pattern, key)), key)


FINGERPRINT = (("aktiva", "summe_aktiva"), ("passiva", "eigenkapital"), ("passiva", "verbindlichkeiten"),
               ("guv", "gesamtleistung"), ("guv", "jahresergebnis"), ("kurzuebersicht", "bilanzsumme"),
               ("kurzuebersicht", "eigenkapital"), ("kurzuebersicht", "jahresergebnis"))


def fingerprint(entity: dict) -> dict[tuple[str, str, int], int | float]:
    out = {}
    for row in entity["zeilen"]:
        if (row["bereich"], row["kennzahl"]) in FINGERPRINT:
            for year, value in zip(row["jahre"], row["werte"]):
                number = to_number(value)
                if number:
                    out[row["bereich"], row["kennzahl"], year] = number
    return out


def link_entities(reports: list[dict]) -> dict[str, list[str]]:
    """Vergibt je Einheit eine über alle Jahre stabile `id`. Grundlage: gleicher Name, gleiche
    Registernummer oder übereinstimmende Zahlen in den zwei Jahren, die sich Folgeberichte teilen.
    Zwei Einheiten desselben Berichts werden nie zusammengelegt."""
    items = [(rep["jahr"], e) for rep in reports for e in rep["einheiten"]]
    parent = list(range(len(items)))
    years = [{y} for y, _ in items]
    reasons = defaultdict(set)

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int, reason: str) -> None:
        a, b = find(i), find(j)
        if a == b or years[a] & years[b]:
            return
        parent[b] = a
        years[a] |= years[b]
        reasons[a] |= reasons.pop(b, set()) | {reason}

    group = [("konzern" if e["art"] in ("konzern", "teilkonzern") else "einzel") for _, e in items]
    for reason, key in (("Name", lambda e: name_key(e["name"])),
                        ("Register", lambda e: register_number(e["stamm"]["handelsregister"]))):
        seen: dict[tuple[str, str], int] = {}
        for i, (_, e) in enumerate(items):
            k = key(e)
            if k:
                if (group[i], k) in seen:
                    union(seen[group[i], k], i, reason)
                seen[group[i], k] = i
    prints = [fingerprint(e) for _, e in items]
    by_year = defaultdict(list)
    for i, (y, _) in enumerate(items):
        by_year[y].append(i)
    for y in sorted(by_year):
        candidates = []
        for i in by_year[y]:
            for j in by_year.get(y + 1, []):
                if group[i] != group[j] or find(i) == find(j):
                    continue
                shared = prints[i].keys() & prints[j].keys()
                same = [k for k in shared if prints[i][k] == prints[j][k] and abs(prints[i][k]) >= 20]
                if len(same) >= 4 and len(same) >= 0.7 * len(shared) and len({prints[i][k] for k in same}) >= 3:
                    candidates.append((-len(same), i, j))
        for _, i, j in sorted(candidates):
            union(i, j, "Zahlen")
    clusters = defaultdict(list)
    for i in range(len(items)):
        clusters[find(i)].append(i)
    used, evidence = set(), {}
    for root, members in sorted(clusters.items(), key=lambda c: -max(items[i][0] for i in c[1])):
        latest = max(members, key=lambda i: items[i][0])
        base = slug(items[latest][1]["name"])[:70].strip("_")
        ident, n = base, 2
        while ident in used:
            ident, n = f"{base}_{n}", n + 1
        used.add(ident)
        evidence[ident] = sorted(reasons.get(root, set()))
        for i in members:
            items[i][1]["id"] = ident
    return evidence


def match_overview(report: dict) -> None:
    """Ordnet Zahlenspiegel-Zeilen den Einzelseiten desselben Berichts zu (Name, sonst Bilanzsumme)."""
    entities = report["einheiten"]
    totals = {}
    for e in entities:
        for row in e["zeilen"]:
            if row["kennzahl"] in ("summe_aktiva", "bilanzsumme") and row["jahre"][-1] == report["jahr"]:
                totals[e["id"]] = to_number(row["werte"][-1])
    taken = set()
    for exact in (True, False):
        for line in report["zahlenspiegel"]:
            if "id" in line:
                continue
            key, group = name_key(line["gesellschaft"]), entity_kind(line["gesellschaft"]) in ("konzern", "teilkonzern")
            total = to_number(line["bilanzsumme_teur"])
            pool = [e for e in entities if e["id"] not in taken
                    and (e["art"] in ("konzern", "teilkonzern")) == group]
            hits = [e for e in pool if name_key(e["name"]) == key]
            if not hits and not exact:
                hits = [e for e in pool if same_title(e["name"], line["gesellschaft"])]
                if len(hits) != 1:
                    words = set(key.split("_"))
                    hits = [e for e in pool if total and total > 100 and totals.get(e["id"]) == total
                            and len(words & set(name_key(e["name"]).split("_"))) >= 2]
                if len(hits) != 1:  # Schreibvarianten wie „Goethestr."/„Goethestraße"
                    hits = [e for e in pool if SequenceMatcher(None, name_key(e["name"]), key).ratio() >= 0.88]
            if len(hits) == 1:
                line["id"] = hits[0]["id"]
                taken.add(line["id"])


# ------------------------------------------------------------------------------- Prüfungen
def value_of(entity: dict, section: str, metric: str, index: int):
    for row in entity["zeilen"]:
        if row["bereich"] == section and row["kennzahl"] == metric and index < len(row["werte"]):
            return to_number(row["werte"][index])
    return None


def check_report(report: dict) -> list[dict]:
    """Rechen- und Querprüfungen. Toleranz 3 TEUR, weil jede Position einzeln gerundet gedruckt ist."""
    out = []

    def add(entity, page, year, test, expected, found, tolerance):
        if expected is None or found is None:
            return
        ok = abs(expected - found) <= tolerance
        out.append({"berichtsjahr": report["jahr"], "einheit_id": entity.get("id", ""), "name": entity.get("name", ""),
                    "seite_pdf": page, "geschaeftsjahr": year, "pruefung": test, "erwartet": expected,
                    "gefunden": found, "ok": ok})

    for e in report["einheiten"]:
        main = next((r for r in e["zeilen"] if r["kennzahl"] == "summe_aktiva"), None)
        for row in e["zeilen"]:
            for year, value in zip(row["jahre"], row["werte"]):
                plain = value.replace(" ", "")
                if (row["einheit"] != "Text" and plain and plain not in MISSING and to_number(plain) is None
                        and not re.fullmatch(r"[<>]=?-?[\d.,]+%?|ja|nein|#DIV/0!", plain)):
                    out.append({"berichtsjahr": report["jahr"], "einheit_id": e["id"], "name": e["name"],
                                "seite_pdf": row["seite"], "geschaeftsjahr": year,
                                "pruefung": f"lesbare Zahl: {row['bezeichnung']}", "erwartet": "Zahl",
                                "gefunden": value, "ok": False})
        if main is None:
            continue
        for i, year in enumerate(main["jahre"]):
            v = lambda section, metric: value_of(e, section, metric, i)  # noqa: E731
            page = main["seite"]
            add(e, page, year, "Summe Aktiva = Summe Passiva", v("aktiva", "summe_aktiva"), v("passiva", "summe_passiva"), 3)
            if e["art"] == "sparkasse":
                continue
            parts = [v("aktiva", m) for m in ("immaterielle_vermoegensgegenstaende", "sachanlagen", "finanzanlagen")]
            if None not in parts:
                add(e, page, year, "Anlagevermögen = Summe der Teile", v("aktiva", "anlagevermoegen"), sum(parts), 3)
            total = [v("guv", m) for m in ("betriebsleistung", "betriebsaufwand")]
            if None not in total:
                add(e, page, year, "Betriebsergebnis = Leistung + Aufwand", v("guv", "betriebsergebnis"), sum(total), 3)
            costs = [v("guv", m) for m in ("materialaufwand", "personalaufwand", "abschreibungen",
                                           "sonstige_betriebliche_aufwendungen")]
            if None not in costs:
                add(e, page, year, "Betriebsaufwand = Summe der Teile", v("guv", "betriebsaufwand"), sum(costs), 4)
            result = [v("guv", m) for m in ("betriebsergebnis", "finanzergebnis")]
            if None not in result:
                extra = sum(v("guv", m) or 0 for m in ("ausserordentliches_ergebnis", "steuern_einkommen_ertrag",
                                                       "sonstige_steuern", "ergebnisuebernahme", "ergebnisabfuehrung"))
                add(e, page, year, "Jahresergebnis = Betriebs-/Finanzergebnis + Steuern + Übernahme",
                    v("guv", "jahresergebnis"), sum(result) + extra, 5)
            add(e, page, year, "Eigenkapital: Bilanz = Kennzahlen", v("passiva", "eigenkapital"),
                v("kennzahlen_bilanz", "eigenkapital"), 3)
            equity, assets = v("passiva", "eigenkapital"), v("aktiva", "summe_aktiva")
            if equity is not None and assets and assets > 200:
                add(e, page, year, "Eigenkapitalquote = Eigenkapital / Bilanzsumme", round(100 * equity / assets, 1),
                    v("kennzahlen_bilanz", "eigenkapitalquote"), 0.6 if report["jahr"] <= 2009 else 0.3)
    tables = defaultdict(list)
    for r in report["stadt"]:
        if r["einheit"] != "%" and not re.search(r"Anteil|Veränderung", r["position"]):
            for year, value in zip(r["jahre"], r["werte"]):
                tables[r["tabelle"], year].append((r["position"], to_number(value), r["seite"]))
    for (table, year), lines in tables.items():
        total = next((v for label, v, _ in lines if label.startswith("Summe")), None)
        parts = sum(v or 0 for label, v, _ in lines if not label.startswith("Summe"))
        add({"name": table}, lines[0][2], year, "Stadttabelle: Summe = Summe der Zeilen", parts, total, 3)
    by_id = {e["id"]: e for e in report["einheiten"]}
    for line in report["zahlenspiegel"]:
        e = by_id.get(line.get("id", ""))
        if e is None:
            continue
        brief = not any(r["bereich"] == "aktiva" for r in e["zeilen"])
        pairs = [("bilanzsumme_teur", "kurzuebersicht" if brief else "aktiva", "bilanzsumme" if brief else "summe_aktiva"),
                 ("eigenkapital_teur", "kurzuebersicht" if brief else "passiva", "eigenkapital"),
                 ("gesamtleistung_teur", "kurzuebersicht" if brief else "guv", "gesamtleistung"),
                 ("investitionen_teur", "kurzuebersicht" if brief else "kennzahlen_bilanz", "investitionen")]
        for column, section, metric in pairs:
            row = next((r for r in e["zeilen"] if r["bereich"] == section and r["kennzahl"] == metric), None)
            if row and row["jahre"][-1] == report["jahr"] and row["einheit"] == "TEUR":
                add(e, line["seite"], report["jahr"], f"Zahlenspiegel = Einzelseite: {metric}",
                    to_number(row["werte"][-1]), to_number(line[column]), 3)
    return out


def check_restatements(reports: list[dict]) -> list[dict]:
    """Gleiche Kennzahl und gleiches Geschäftsjahr in verschiedenen Berichten: abweichende Werte auflisten."""
    seen: dict[tuple, list] = defaultdict(list)
    for rep in reports:
        for e in rep["einheiten"]:
            occurrences = Counter()
            for row in e["zeilen"]:
                base = (e["id"], row["bereich"], row["kennzahl"], row["einheit"])
                occurrences[base] += 1
                if row["einheit"] == "Text":
                    continue
                for year, value, status in zip(row["jahre"], row["werte"], row["status"]):
                    number = to_number(value)
                    if number is not None:
                        seen[(*base, occurrences[base], year)].append((rep["jahr"], number, status, row["seite"]))
    out = []
    for (ident, section, metric, unit, _, year), values in seen.items():
        first = min(values)
        for later in sorted(values)[1:]:
            tolerance = 0.6 if unit == "%" else 1
            if abs(later[1] - first[1]) > tolerance:
                out.append({"einheit_id": ident, "bereich": section, "kennzahl": metric, "einheit": unit,
                            "geschaeftsjahr": year, "bericht_alt": first[0], "wert_alt": first[1],
                            "status_alt": first[2], "seite_alt": first[3], "bericht_neu": later[0],
                            "wert_neu": later[1], "status_neu": later[2], "seite_neu": later[3]})
            first = later
    comparable = sum(len(v) - 1 for v in seen.values())
    return out, comparable


# ------------------------------------------------------------------------------- Ausgabe
def cell(token: str) -> str:
    """CSV-Zelle: Zahl mit Dezimalpunkt; was keine lesbare Zahl ist, bleibt Originaltext."""
    number = to_number(token.replace(" ", ""))
    return token if number is None else str(number)


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_text(report: dict, path: Path) -> None:
    year, printed = report["jahr"], report["gedruckt"]
    page = lambda n: f"S. {printed[n]} / PDF-S. {n}" if printed[n] and printed[n] != n else f"S. {n}"  # noqa: E731
    parts = [f"# Beteiligungsbericht {year} der Wissenschaftsstadt Darmstadt", "",
             f"Textauszug aus dem Bericht der HEAG für das Geschäftsjahr {year}. Tabellenwerte stehen in "
             f"`finanzdaten/{year}.csv`.", ""]
    for e in report["einheiten"]:
        parts += [f"## {e['name']}", ""]
        master = [f"- {k.capitalize()}: {v}" for k, v in e["stamm"].items() if v and v not in ("-", "---")]
        if master:
            parts += [f"### Stammdaten ({page(e['seiten'][0])})", "", *master, ""]
        for section in e["texte"]:
            parts += [f"### {section['ueberschrift']} ({page(section['seite'])})", "", section["text"], ""]
        if e["organe"]:
            parts += [f"### Mitglieder der Organe ({page(e['organe'][0]['seite'])})", ""]
            for p in e["organe"]:
                detail = ", ".join(x for x in (p["titel"], p["position"]) if x)
                parts.append(f"- {p['organ']}: {p['name']}" + (f" ({detail})" if detail else "")
                             + (f", Vergütung {p['verguetung']}" if p["verguetung"] else ""))
            parts.append("")
    parts += ["## Allgemeiner Teil", ""]
    for section in report["allgemein"]:
        parts += [f"### Berichtsteil {page(section['seite'])}", "", re.sub(r"(?m)^#", r"\\#", section["text"]), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


FINANCE_FIELDS = ["berichtsjahr", "einheit_id", "name", "seite_pdf", "seite_gedruckt", "bereich", "kennzahl",
                  "bezeichnung", "einheit", "jahr_1", "status_1", "wert_1", "jahr_2", "status_2", "wert_2",
                  "jahr_3", "status_3", "wert_3"]


def write_all(reports: list[dict]) -> dict:
    evidence = link_entities(reports)
    companies, owners, organs, overview, city, group_rows, checks = [], [], [], [], [], [], []
    for rep in reports:
        match_overview(rep)
        year, printed = rep["jahr"], rep["gedruckt"]
        finance = []
        fields = {z["id"]: z for z in rep["zahlenspiegel"] if "id" in z}
        for e in rep["einheiten"]:
            line = fields.get(e["id"], {})
            companies.append({
                "berichtsjahr": year, "einheit_id": e["id"], "name": e["name"], "art": e["art"],
                "geschaeftsfeld": line.get("geschaeftsfeld", ""),
                "anteil_unmittelbar_pct": cell(line.get("anteil_unmittelbar_pct", "")),
                "anteil_mittelbar_pct": cell(line.get("anteil_mittelbar_pct", "")),
                "register": register_number(e["stamm"]["handelsregister"]), "gruendung": e["stamm"]["gründung"],
                "anschrift": e["stamm"]["anschrift"], "kontakt": e["stamm"]["kontakt"],
                "seite_pdf_von": e["seiten"][0], "seite_pdf_bis": e["seiten"][-1],
                "eigene_bilanz": "ja" if "bilanz" in e["teile"] else "nein",
                "verknuepft_ueber": "+".join(evidence[e["id"]])})
            base = {"berichtsjahr": year, "einheit_id": e["id"], "name": e["name"]}
            for row in e["zeilen"]:
                record = {**base, "seite_pdf": row["seite"], "seite_gedruckt": printed[row["seite"]],
                          **{k: row[k] for k in ("bereich", "kennzahl", "bezeichnung", "einheit")}}
                offset = 3 - len(row["jahre"])
                for i, (y, s, v) in enumerate(zip(row["jahre"], row["status"], row["werte"]), offset + 1):
                    record |= {f"jahr_{i}": y, f"status_{i}": s,
                               f"wert_{i}": v if row["einheit"] == "Text" else cell(v)}
                finance.append(record)
            owners += [{**base, "art": o["art"], "partner": o["name"], "anteil_pct": o["anteil_pct"],
                        "seite_pdf": o["seite"]} for o in e["eigentum"]]
            organs += [{**base, "organ": o["organ"], "person": o["name"], "titel": o["titel"],
                        "position": o["position"], "verguetung": o["verguetung"], "vertritt": o["vertritt"],
                        "seite_pdf": o["seite"]} for o in e["organe"]]
        write_csv(BASE / f"finanzdaten/{year}.csv", FINANCE_FIELDS, finance)
        write_text(rep, BASE / f"texte/beteiligungsbericht_{year}.md")
        overview += [{"berichtsjahr": year, "einheit_id": z.get("id", ""), "gesellschaft": z["gesellschaft"],
                      "geschaeftsfeld": z["geschaeftsfeld"], "seite_pdf": z["seite"],
                      **{k: cell(z.get(k, "")) for k in ZS_11}} for z in rep["zahlenspiegel"]]
        for t in rep["stadt"]:
            for y, v in zip(t["jahre"], t["werte"]):
                if v:
                    city.append({"berichtsjahr": year, "tabelle": t["tabelle"], "position": t["position"],
                                 "geschaeftsjahr": y, "wert": cell(v.replace("+", "")), "einheit": t["einheit"],
                                 "seite_pdf": t["seite"]})
        group_rows += [{"berichtsjahr": year, "geschaeftsjahr": g["jahr"], "kennzahl": g["kennzahl"],
                        "geschaeftsfeld": g["geschaeftsfeld"], "wert": cell(g["wert"]), "seite_pdf": g["seite"]}
                       for g in rep["kerngroessen"]]
        checks += check_report(rep)
    restated, comparable = check_restatements(reports)
    write_csv(BASE / "gesellschaften.csv", list(companies[0]), companies)
    write_csv(BASE / "eigentum.csv", list(owners[0]), owners)
    write_csv(BASE / "organe.csv", list(organs[0]), organs)
    write_csv(BASE / "zahlenspiegel.csv", list(overview[0]), overview)
    write_csv(BASE / "stadtbeziehungen.csv", list(city[0]), city)
    write_csv(BASE / "kerngroessen_stadtkonzern.csv", list(group_rows[0]), group_rows)
    failed = [c for c in checks if not c["ok"]]
    write_csv(BASE / "pruefung.csv", list(checks[0])[:-1], failed)
    write_csv(BASE / "korrekturen_folgeberichte.csv", list(restated[0]), restated)
    per_test: dict[str, Counter] = defaultdict(Counter)
    for c in checks:
        per_test[c["pruefung"].split(":")[0] if c["pruefung"].startswith("lesbare") else c["pruefung"]][
            "ok" if c["ok"] else "abweichung"] += 1
    summary = {
        "berichte": [{"jahr": r["jahr"], "seiten": r["seiten"], "einheiten": len(r["einheiten"]),
                      "bilanzseiten": r["bilanzseiten"], "zahlenspiegel_zeilen": len(r["zahlenspiegel"]),
                      "zahlenspiegel_ohne_einzelseite": [z["gesellschaft"] for z in r["zahlenspiegel"] if "id" not in z],
                      "einzelseite_ohne_zahlenspiegel": sorted(
                          {e["name"] for e in r["einheiten"]}
                          - {e["name"] for e in r["einheiten"] if e["id"] in {z.get("id") for z in r["zahlenspiegel"]}}),
                      "hinweise": r["hinweise"]} for r in reports],
        "einheiten_ueber_alle_jahre": len(evidence),
        "pruefungen": {k: dict(v) for k, v in sorted(per_test.items())},
        "vergleich_folgeberichte": {"verglichen": comparable, "abweichend": len(restated)},
    }
    (BASE / "zusammenfassung.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jahr", type=int, nargs="*", help="nur diese Berichte lesen und Eckwerte zeigen (schreibt nichts)")
    args = parser.parse_args()
    available = sorted(int(p.name[:4]) for p in PDF_DIR.glob("*_bericht.pdf"))
    if not available:
        sys.exit("Keine PDFs vorhanden. Zuerst: python3 scripts/sync_beteiligungsberichte.py")
    if args.jahr:
        for r in run_years(args.jahr):
            print(r["jahr"], f"{len(r['einheiten'])} Einheiten, {len(r['zahlenspiegel'])} Zahlenspiegel-Zeilen", r["hinweise"])
        return 0
    summary = write_all(run_years(available))
    print(json.dumps({k: v for k, v in summary.items() if k != "berichte"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
