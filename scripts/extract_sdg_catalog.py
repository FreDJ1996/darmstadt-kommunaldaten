#!/usr/bin/env python3
"""Extrahiert den kommunalen SDG-Katalog aus der lokalen vierten Auflage."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / 'SDG/SDG-Indikatoren_f_Kommunen_4Auflage_2025-08-12.pdf'
JSON = ROOT / 'data/sdg/catalog_v4.json'
DOC = ROOT / 'docs/sdg-katalog-v4.md'

# Katalognummer -> Wegweiser-ID. Die Reihenfolge beider Quellen unterscheidet sich.
MAPPING = {
    1:212, 2:96, 3:97, 4:98, 5:263, 8:272, 9:256, 11:297, 12:305, 13:295,
    14:210, 15:201, 16:259, 17:296, 18:275, 19:233, 23:299, 24:70, 25:258,
    28:203, 31:273, 32:260, 33:302, 34:261, 35:68, 36:62, 37:31, 38:253,
    39:67, 40:294, 41:215, 42:293, 44:220, 45:262, 47:230, 48:298, 50:209,
    51:204, 54:216, 55:207, 56:205, 57:206, 58:208, 60:255, 62:254, 66:271,
    73:213, 84:301, 85:304, 88:214, 90:316, 91:232, 92:318,
}


SDG_META = {
    1: ("Keine Armut", "#e5243b"),
    2: ("Kein Hunger", "#dda63a"),
    3: ("Gesundheit & Wohlergehen", "#4c9f38"),
    4: ("Hochwertige Bildung", "#c5192d"),
    5: ("Geschlechtergleichheit", "#ff3a21"),
    6: ("Sauberes Wasser & Sanitär", "#26bde2"),
    7: ("Bezahlbare & saubere Energie", "#fcc30b"),
    8: ("Menschenwürdige Arbeit & Wirtschaft", "#a21942"),
    9: ("Industrie, Innovation & Infrastruktur", "#fd6925"),
    10: ("Weniger Ungleichheiten", "#dd1367"),
    11: ("Nachhaltige Städte & Gemeinden", "#fd9d24"),
    12: ("Nachhaltiger Konsum & Produktion", "#bf8b2e"),
    13: ("Maßnahmen zum Klimaschutz", "#3f7e44"),
    14: ("Leben unter Wasser", "#0a97d9"),
    15: ("Leben an Land", "#56c02b"),
    16: ("Frieden, Gerechtigkeit & Institutionen", "#00689d"),
    17: ("Partnerschaften für die Ziele", "#19486a"),
}

BETTER = {
    212: "lower",    # SGB II-/SGB XII-Quote (%)
    96: "lower",     # Kinderarmut (%)
    97: "lower",     # Jugendarmut (%)
    98: "lower",     # Altersarmut (%)
    263: "lower",    # Wohnungslosigkeit (%)
    272: "lower",    # Stickstoffüberschuss der Landwirtschaft (kg/ha)
    256: "lower",    # Vorzeitige Sterblichkeit
    295: "lower",    # Wohnungsnahe Grundversorgung - Apotheke (m)
    297: "lower",    # Wohnungsnahe Grundversorgung - Hausarzt (m)
    305: "lower",    # Wohnungsnahe Grundversorgung - Krankenhaus (min)
    210: "higher",   # Personal in Pflegediensten
    201: "higher",   # Plätze in Pflegeheimen
    259: "lower",    # Luftschadstoffbelastung (µg/m³)
    296: "lower",    # Wohnungsnahe Grundversorgung - Grundschule (m)
    275: "lower",    # Schulabgänger:innen ohne Hauptschulabschluss (%)
    233: "higher",   # Unter 3-Jährige in Tageseinrichtungen (%)
    299: "higher",   # Integrative Kindertageseinrichtungen (%)
    70: "higher",    # Verhältnis Beschäftigungsquote Frauen/Männer (%)
    258: "higher",   # Frauenanteil in Stadtrat/Gemeinderat (%)
    203: "higher",   # Abwasserbehandlung (%)
    273: "higher",   # Strom aus erneuerbaren Quellen (kW/EW)
    260: "higher",   # Ladesäuleninfrastruktur (Ladepunkte je 1.000 EW)
    302: "higher",   # Bruttoinlandsprodukt (EUR/EW)
    261: "lower",    # Langzeitarbeitslosenquote (%)
    68: "higher",    # Beschäftigungsquote (%)
    62: "higher",    # Beschäftigungsquote 55-64 (%)
    31: "lower",     # Erwerbstätige Aufstocker:innen (%)
    253: "higher",   # Existenzgründungen (je 1.000 EW)
    67: "higher",    # Hochqualifizierte am Arbeitsort (%)
    294: "higher",   # Breitbandversorgung - Private Haushalte (%)
    215: "higher",  # Verhältnis Beschäftigungsquote Ausländer:innen/gesamt (%)
    293: "lower",   # Verhältnis Schulabbrecherquote Ausländer:innen/gesamt (%)
    220: "higher",  # Eingebürgerte im Jahr (%)
    262: "lower",   # Mietpreise (EUR/m²)
    230: "neutral", # Wohnfläche pro Person (m²)
    298: "lower",   # Wohnungsnahe Grundversorgung - Supermarkt (m)
    209: "lower",   # PKW-Dichte (Pkw je 1.000 EW)
    204: "higher",  # PKW mit Elektroantrieb (%)
    216: "lower",   # Verunglückte im Verkehr (je 1.000 EW)
    207: "lower",   # Flächeninanspruchnahme (%)
    205: "lower",   # Flächenneuinanspruchnahme (%)
    206: "lower",   # Flächennutzungsintensität (qm/EW)
    208: "higher",  # Naherholungsflächen (m²/EW)
    255: "higher",  # Fertiggestellte Wohngebäude mit erneuerbarer Energie (%)
    254: "lower",   # Trinkwasserverbrauch (l/EW/Tag)
    271: "lower",   # Abfallmenge (t/EW)
    213: "lower",   # Siedlungslast im Überschwemmungsgebiet (%)
    301: "higher",  # Naturschutzflächen (%)
    304: "lower",   # Landschaftsqualität (Hemerobiewert, 1=naturnah bis 7=naturfern)
    214: "lower",   # Straftaten (je 1.000 EW)
    316: "higher",  # Finanzmittelsaldo (EUR/EW)
    232: "neutral", # Steuereinnahmen pro EW (EUR/EW)
    318: "lower",   # Liquiditätskredite (EUR/EW)
}


def page_streams():
    """Die gezeichneten Tabellenlinien liefern auch bei verbundenen Zellen exakte Grenzen.

    Die vorliegende Ausgabe verwendet direkte Seitenobjekte und je einen
    Flate-Inhaltsstrom. Die Textdekodierung übernimmt ausschließlich Poppler.
    """
    objects = {int(m[1]): m[2] for m in re.finditer(
        rb'(\d+) 0 obj\s*(.*?)\s*endobj', PDF.read_bytes(), re.S)}

    def leaves(i):
        kids = re.search(rb'/Kids\s*\[([^]]+)\]', objects[i])
        if kids:
            for child in re.findall(rb'(\d+) 0 R', kids[1]):
                yield from leaves(int(child))
        else:
            yield objects[i]

    root = int(re.search(rb'/Pages (\d+) 0 R', objects[1])[1])
    streams = {}
    for page, obj in enumerate(leaves(root), 1):
        if 44 <= page <= 56 or 60 <= page <= 78:
            ref = int(re.search(rb'/Contents\s*\[?(\d+)', obj)[1])
            streams[page] = zlib.decompress(objects[ref].split(b'stream\r\n', 1)[1]).decode('latin1')
    return streams


class Page:
    def __init__(self, xml, stream):
        self.height = float(xml.get('height'))
        self.words = [(float(w.get('xMin')), (float(w.get('yMin')) + float(w.get('yMax'))) / 2,
                       w.text) for w in xml.iterfind('.//{*}word')]
        self.lines = []
        for x, y, width, height in re.findall(r'([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re\s+f\*', stream):
            if float(height) < 1:
                self.lines.append((float(x), float(x)+float(width), self.height-float(y)))

    def rows(self, x):
        boundaries = sorted({y for left, right, y in self.lines if left < x < right})
        for top, bottom in zip(boundaries, boundaries[1:]):
            yield [(xx, y, t) for xx, y, t in self.words if top <= y < bottom]


def cell(row, left, right):
    words = sorted((round(y, 1), x, t) for x, y, t in row if left <= x < right)
    lines = {}
    for y, _, word in words:
        lines.setdefault(y, []).append(word)
    return join_lines([' '.join(parts) for parts in lines.values()])


def join_lines(lines):
    # Trennstriche vor kleingeschriebenen Fortsetzungen am Zeilenende auflösen.
    return re.sub(r'(\w)-\n(?!und\b|oder\b|bis\b|bzw\.)(?=[a-zäöüß])', r'\1',
                  '\n'.join(lines)).replace('\n', ' ')


def extract():
    xml = ET.fromstring(subprocess.check_output(['pdftotext', '-bbox', PDF, '-']))
    streams = page_streams()
    pages = {n: Page(p, streams.get(n, "")) for n, p in enumerate(xml.findall('.//{*}page'), 1) if n in streams or 12 <= n <= 16}
    indicators = {}
    for n in range(12, 17):
        page = pages[n]
        name_start = 181 if n == 14 else 185
        anchors = sorted((y, int(t)) for x, y, t in page.words
                         if 155 <= x < name_start and t.isdigit())
        # Die höchste Lücke zwischen zwei Nummern trennt ihre mehrzeiligen Zellen.
        body = [(x, y, t) for x, y, t in page.words if x >= name_start]
        header = next(y for x, y, t in body if t == 'Definition')
        bounds = [header + 5]
        for (start, _), (end, _) in zip(anchors, anchors[1:]):
            levels = sorted({y for x, y, t in body if start <= y <= end} | {start, end})
            left, right = max(zip(levels, levels[1:]), key=lambda pair: pair[1]-pair[0])
            bounds.append((left + right) / 2)
        bounds.append(800)
        for (_, nr), top, bottom in zip(anchors, bounds, bounds[1:]):
            row = [w for w in body if top < w[1] < bottom]
            indicators[nr] = dict(nr=nr, name=cell(row, name_start, 300),
                                  definition=cell(row, 300, 510), typ=cell(row, 510, 540))
    for n in range(44, 57):
        page = pages[n]
        for group in page.rows(136):
            target = cell(group, 120, 149)
            if not re.fullmatch(r'\d+\.[\w.]+', target):
                continue
            for row in page.rows(245):
                nr = cell(row, 226, 265)
                if nr.isdigit() and any(w in group for w in row if 226 <= w[0] < 265):
                    label = cell(row, 448, 482)
                    indicators[int(nr)].update(sdg=int(target.split('.')[0]), unterziel=target,
                        bnk_status='kern' if 'Kern' in label else 'empfohlen' if label else 'none',
                        funktion=cell(row, 714, 744), berechnung=cell(row, 482, 596))
    return pages, indicators


def changes(pages, indicators):
    deprecated = []
    active = iter(indicators.values())
    old_targets = {}
    for page in range(60, 68):
        for row in pages[page].rows(710):
            target = cell(row, 114, 145)
            previous = cell(row, 431, 515)
            old_type = cell(row, 516, 543).removeprefix('Typ ')
            current = cell(row, 689, 716)
            note = cell(row, 717, 780)
            if target:
                old_targets[cell(row, 258, 342)] = target
            if note == 'gestrichen' and old_type in {'I', 'II'}:
                target = target or old_targets[previous]
                reason = 'Gestrichen; Tabelle 9 nennt keinen Einzelgrund.'
                if previous == 'Verhältnis der Medianeinkommen von Frauen und Männern':
                    reason = 'Die Kommune kann den Verdienstabstand nur geringfügig steuern (S. 32).'
                if previous == 'Vorzeitige Sterblichkeit - Männer':
                    reason = indicators[9]['v4_change_note']
                deprecated.append(dict(sdg=int(target.split('.')[0]), unterziel=target,
                                       name=previous, previous_typ=old_type, reason=reason))
            elif current in {'Typ I', 'Typ II'}:
                d = next(active)
                assert current == 'Typ ' + d['typ']
                if note == 'neu':
                    change = 'neu'
                elif old_type and old_type != d['typ']:
                    change = 'aufstieg' if d['typ'] == 'I' else 'abstieg'
                elif not note or note.startswith('gleich'):
                    change = 'unveraendert'
                else:
                    change = 'angepasst'
                d.update(v4_change=change, v4_change_note=note or 'Keine Angabe in der Änderungsspalte.')
    assert next(active, None) is None
    return deprecated


def sources(pages, indicators):
    for n in range(68, 72):
        for row in pages[n].rows(700):
            ids = cell(row, 29, 56).split()
            if not ids or not re.fullmatch(r'\d+(?:-\d+)?', ids[0]):
                continue
            nr = int(ids[0].split('-')[0])
            # Bezugsquellen pro Basisdatum lesen und Wiederholungen zusammenführen.
            institutions = []
            for part in pages[n].rows(390):
                overlap = [w for w in part if w in row]
                institution = cell(overlap, 361, 422)
                if institution and institution not in institutions:
                    institutions.append(institution)
            # Bei 8-2 ragt die erste Textzeile der Bezugsquelle in Zelle 8-1.
            if nr == 8:
                institutions = [cell(row, 361, 426).replace('Umweltbundesamt ', 'Umweltbundesamt; ', 1)]
            indicators[nr].update(source_institution='; '.join(institutions),
                                  source_period=cell(row, 748, 800),
                                  source_spatial_level=cell(row, 683, 748).replace('- freie', '-freie'))


def secondary(pages, indicators):
    for n in range(72, 79):
        for row in pages[n].rows(67):
            nr = cell(row, 52, 80)
            if nr.isdigit():
                d = indicators[int(nr)]
                targets = re.findall(r'\d+\.[\da-z]+(?:\.\d+)?', cell(row, 264, 800))
                # Nr. 43 verkürzt das Primärziel 10.2.2 in Tabelle 11 zu 10.2.
                d['secondary_sdgs'] = [dict(sdg=int(t.split('.')[0]), unterziel=t)
                                       for t in sorted(targets, key=lambda t: int(t.split('.')[0]))
                                       if t != d['unterziel'] and not (nr == '43' and t == '10.2')]


def questionnaires(indicators):
    layout = subprocess.check_output(['pdftotext', '-f', '80', '-l', '88', '-layout', PDF, '-'],
                                     encoding='utf-8')
    result = []
    for page in layout.split('\f'):
        if not page.strip():
            continue
        heading = re.search(r'\d+\. SDG (\d+): Index „(.*?)“', page)
        if heading:
            title = f'Index "{heading[2]}"'
            d = next(d for d in indicators.values() if d['name'] == title)
            items = []
            result.append(dict(nr=d['nr'], sdg=int(heading[1]), title=title,
                               bnk_status=d['bnk_status'], items=items))
        body = re.split(r'^\s*relevant\s*$', page, flags=re.M)[1]
        for block in body.split('ggf. Kommentar:')[:-1]:
            number = re.search(r'^\s*(\d+)\s+', block, re.M)
            assert int(number[1]) == len(items) + 1
            lines = (block[:number.start()] + '\n' + block[number.end():]).splitlines()
            items.append(dict(item_nr=int(number[1]), text=join_lines([l.strip() for l in lines if l.strip()])))
    for q in result:
        q['item_count'] = len(q['items'])
    return result


def catalog():
    pages, indicators = extract()
    deprecated = changes(pages, indicators)
    sources(pages, indicators)
    secondary(pages, indicators)
    counts = Counter((d['sdg'], d['typ']) for d in indicators.values())
    sdgs = [dict(sdg=n, title=title, color=color, type_i_count=counts[n, 'I'],
                 type_ii_count=counts[n, 'II']) for n, (title, color) in SDG_META.items()]
    for nr, d in indicators.items():
        wid = MAPPING.get(nr)
        d.update(wegweiser_id=wid, better=BETTER[wid] if wid is not None else None)
    bnk = Counter(d['bnk_status'] for d in indicators.values())
    meta = dict(source=str(PDF.relative_to(ROOT)), edition='4. Auflage (Dezember 2024)',
                doi='10.11586/2025065', total_indicators=len(indicators),
                type_i_count=sum(s['type_i_count'] for s in sdgs),
                type_ii_count=sum(s['type_ii_count'] for s in sdgs),
                bnk_core_count=bnk['kern'], bnk_recommended_count=bnk['empfohlen'],
                deprecated_count=len(deprecated))
    return dict(meta=meta, sdgs=sdgs, indicators=list(indicators.values()), deprecated=deprecated,
                index_questionnaires=questionnaires(indicators))


CHANGE = dict(neu='Neu', aufstieg='Aufstieg zu Typ I', abstieg='Abstieg zu Typ II',
              angepasst='Angepasst', unveraendert='Unverändert')
BNK = dict(kern='Kernindikator', empfohlen='Empfohlen', none='—')


def markdown(data):
    ds = data['indicators']
    lines = ['# SDG-Indikatoren für Kommunen', '',
             f"[{data['meta']['edition']}](../{data['meta']['source']}) · DOI 10.11586/2025065", '',
             '## Änderungen gegenüber der dritten Auflage', '']
    counts = Counter(d['v4_change'] for d in ds)
    lines += [f'- {label}: {counts[key]}' for key, label in CHANGE.items()]
    lines += [f"- Gestrichen: {len(data['deprecated'])}", '',
              'Damit sind 49 Indikatoren neu, geändert oder gestrichen (Tabelle 9). '
              'Die Nr. 5, 30 und 37 führt die Quelle als „gleich“ mit redaktioneller Änderung. '
              'Bei Nr. 25 und 26 bleibt der Änderungsvermerk leer. Name und Typ stimmen mit der dritten Auflage überein.',
              '', '## Aktive Indikatoren']
    for s in data['sdgs']:
        lines += ['', f"### SDG {s['sdg']} – {s['title']}", '',
                  '| Nr. | Indikator | Typ | BNK 2.0 | Wegweiser-ID | Änderung |',
                  '|---:|---|:---:|---|---:|---|']
        for d in ds:
            if d['sdg'] == s['sdg']:
                lines.append(f"| {d['nr']} | {d['name']} | {d['typ']} | {BNK[d['bnk_status']]} | "
                             f"{d['wegweiser_id'] or '—'} | {CHANGE[d['v4_change']]} |")
    lines += ['', '## Typ-I-Indikatoren ohne Wegweiser-ID', '',
              '| Nr. | Indikator | Bezugsquellen | Datenzeitraum | Räumliche Ebene |',
              '|---:|---|---|---|---|']
    for d in ds:
        if d['typ'] == 'I' and d['wegweiser_id'] is None:
            lines.append('| {nr} | {name} | {source_institution} | {source_period} | {source_spatial_level} |'.format(**d))
    lines += ['', '## Gestrichene Indikatoren', '',
              '| SDG | Unterziel | Indikator der dritten Auflage | Bisheriger Typ | Änderungsvermerk |',
              '|---:|---|---|:---:|---|']
    for d in data['deprecated']:
        lines.append('| {sdg} | {unterziel} | {name} | {previous_typ} | {reason} |'.format(**d))
    lines += ['', '## Standardisierte Typ-II-Index-Fragebögen', '',
              'Antwortmöglichkeiten je Berichtsjahr sind „Ja“, „Nein“ und „Nicht relevant“.']
    for q in data['index_questionnaires']:
        lines += ['', '### Nr. {nr} – {title}'.format(**q), '',
                  f"SDG {q['sdg']} · BNK 2.0: {BNK[q['bnk_status']]} · {q['item_count']} Fragen", '']
        lines += ['{item_nr}. {text}'.format(**item) for item in q['items']]
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    data = catalog()
    document = markdown(data)
    JSON.parent.mkdir(parents=True, exist_ok=True)
    JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    DOC.write_text(document, encoding='utf-8')
    print(f"{JSON.relative_to(ROOT)} und {DOC.relative_to(ROOT)} geschrieben.")
