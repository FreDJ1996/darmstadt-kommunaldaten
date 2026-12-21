# Dashboard-Audit (Stand 19.12.2026)

Belegbarkeit der Kennzahlen, Lücken in den Legenden und Neutralität des KPI-Dashboards (`site/`).
Jeder Befund nennt die Fundstelle. **Verifiziert** bedeutet: gegen Rohdaten bzw. Quellcode in diesem Repository geprüft. **Offen** bedeutet: nicht abschließend prüfbar, braucht eine externe Quelle.

Schweregrad: **A** = Zahl oder Etikett ist irreführend/falsch · **B** = Zahl ist korrekt berechnet, aber die Aussage trägt nicht ohne Vorbehalt · **C** = Legende/Hygiene.

## 1. Zahlen, die nicht (oder nur eingeschränkt) belegt sind

### Bürgertermine (TEVIS) – `data/termine/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| T1 | A | **Nur 5 gültige Messläufe in 4 Tagen** (14.–18.12.2026; 7 Läufe, die letzten zwei zu 100 % `error`). Der Workflow läuft laut Cron 4× täglich Mo–Fr, die Roadmap behauptet „Mo–Fr 4× täglich“. Median/P90 und „Zeitverlauf“ sind kein Trend, sondern eine Momentaufnahme. | verifiziert |
| T2 | A | **`no_slots` = 0 in allen 679 Snapshots.** Der Parser wertet nur eine *ausdrückliche* Ausbuchungsmeldung als „Keine Termine“ (`explicitly_empty`). Alles andere ohne Datum wird `error`. In den Daten stehen 90 (Fahrerlaubnis) + 4 (Zulassung) Fälle „Standortvorschau ohne Datum und ohne ausdrückliche Ausbuchungsmeldung“. Die **0-Termine-Quote von 0 %** ist daher „nicht beobachtet“, nicht „belegt“. Ausgebuchte Dienste könnten systematisch als „nicht messbar“ aussortiert sein (besonders Fahrerlaubnisbehörde). | verifiziert (Code+Daten); Ursache offen |
| T3 | A | **„24 technisch blockierte Dienste“** (Synthese-Karte). Tatsächlich: 18 Dienste Fahrerlaubnis = Status `error`, 6 Dienste Standesamt = Status `blocked`. | verifiziert |
| T4 | B | Der Median „4 Tage“ pools 73 Dienste. Meldewesen (27 Dienste) 0 Tage, Zulassung (29) 5 Tage, Sicherheitswesen (17) 4 Tage. Der Pool-Median hängt von der **Anzahl Dienste je Amt**, nicht von der Nachfrage. | verifiziert |
| T5 | B | „Wartezeit“ = Tage bis zum *frühesten freien* Termin je Dienst am Messtag, nicht die Wartezeit realer Buchungen. | Definition |
| T6 | A | **Richtwert „≤ 14 Tage im Median“ ohne Quelle**; die Ampel („im Ziel“) bewertet damit eine eigene Setzung. | verifiziert (nirgends belegt) |
| T7 | B | Nach Fehlerursache: 182 der 276 `error` sind „unerwartete Weiterleitung auf error_path“ (Portal/Wartung/Abwehr), keine fachliche Aussage. | verifiziert |

### Mängelmelder – `data/maengelmelder/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| M1 | A | **Bearbeitungsdauer-Median 6,3 Tage stammt aus 398 von 2.279 Erledigungen (17 %).** Ein Abschlussdatum existiert nur nach Detailabruf (709 Fälle) bzw. aus beobachteten Statuswechseln; Beobachtung läuft erst seit 14.12.2026 (4 Läufe). Die Stichprobe ist nicht zufällig gezogen; vermutlich verzerrt sie zu kurzen Dauern (nur Fälle mit sichtbarer Historie). Die Ampel „im Ziel / über Ziel“ auf dieser Basis ist nicht haltbar. | verifiziert |
| M2 | A | **„311-Benchmark ≤ 5 Tage / ≤ 3 Tage“ ohne Quelle.** | verifiziert (nirgends belegt) |
| M3 | B | Status `other` (238 Fälle, 6,6 %) = Portalstatus „Ungelöst Abgeschlossen“, Ursache offen (laut Docstring `sync_maengelmelder.py`); `rejected` („Abgelehnt“) ist ein eigener Status (0 Fälle). Wurde nirgends erklärt. | verifiziert |
| M4 | B | 71 % der Meldungen ohne Stadtteil (2.566 von 3.632). Der Wert stand hart im HTML/JS. | verifiziert |
| M5 | B | „Aktiver Rückstand > 90 Tage“ (825) ist größer als „offen“ (768), weil „in Bearbeitung“ (347) mitzählt; Karte sagt „Aktuell offen / in Arbeit 1.115“. Konsistent, aber nicht erklärt. | verifiziert |
| M6 | C | Einwohnerzahl `DARMSTADT_POP = 169948` (Stand 30.09.2026) steht fest im Code; Datum nur im HTML-Fußtext. | verifiziert |

### Haushalt – `data/haushalt/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| H1 | A | **Zins-Steuer-Quote 4,69 % → 5,67 % („steigt“)** vergleicht Ungleiches: 2023 nutzt die *Steuerertragsquote aus dem Jahrescontrolling*, 2026 die *Steuerquote aus IKVS*, 2025 fehlt (`method_note`). Sie ist zudem eine **vom Projekt abgeleitete Typ-II-Größe** (SDG-Katalog Nr. 94), keine amtliche Zahl. | verifiziert |
| H2 | A | Karte „Personalaufwand & SDG 16“ trägt das Etikett **„CONTROLLING 2024“**, zeigt aber die Zins-Steuer-Quote **2023 (vorl.)** – Etikett und Wert passen nicht. | verifiziert |
| H3 | B | „Ist 2023“ ist das jüngste Ist, obwohl Dezember 2026 ist; Ist 2024/2025 fehlen. Controlling 2024 liegt vor, wird aber nicht ins Ist übernommen. Die Legende nennt Ist „geprüfter Jahresabschluss“ – ob Vorlage 2026/0267 geprüft oder nur aufgestellt ist, ist **offen**. | offen |
| H4 | B | „Plan-Ist“ vergleicht die *eingebrachte Planvorlage* mit dem Ist, nicht den beschlossenen Haushalt inkl. Änderungsliste. Abweichungen (z. B. 2021: +73 Mio. €) sind teils Folge von Änderungen/Corona-Ausgleich. | Definition |
| H5 | B | Ampel „Defizit = Handlungsbedarf (rot)“ allein aufgrund des Vorzeichens; kein belegtes Ziel. | verifiziert |
| H6 | C | Doppelhaushalt 2025/2026 ist Datengrundlage; Haushalt 2027 (Entwurf) fehlt. | offen (Recherche) |

### SDG / Städtevergleich – `data/sdg/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| S1 | A | **„26× Top 2 in Hessen“ ist falsch etikettiert.** Der Rang bezieht sich auf **5 Großstädte** (Darmstadt, Frankfurt, Wiesbaden, Kassel, Offenbach), nicht auf Hessen. Gezählt werden nur Indikatoren mit allen 5 Städten (`len(city_vals) == len(HESSIAN_CITIES)`); darum 26 statt 29 (29 = alle mit Rang ≤ 2 inkl. Fälle mit n < 5). `hessian_cities_ranked_count: 52` ist derselbe Zähler (Anzahl gerankter Indikatoren), kein Städtezähler. | verifiziert |
| S2 | B | „20 besser / 20 schlechter als Hessen“ lässt 15 Indikatoren ohne Hessen-Wert und 3 neutrale/gleiche außen vor (58 gesamt). Außerdem vergleicht es eine Großstadt mit dem Flächenland (z. B. PKW-Dichte, Flächeninanspruchnahme = strukturell). | verifiziert |
| S3 | B | „Stabil“-Schwelle ist **relativ 1 % vom Vorwert** (`sync_sdg_kpi.py`). Bei kleinen Werten (Landschaftsqualität 4,0; Δ 0,1 = 2,5 %) ergibt das „verschlechtert“, bei großen „stabil“. Bei Rundungswerten 0,0 → 0,0 (Flächenneuinanspruchnahme) ist „stabil“ bedeutungslos. Nicht in der Legende. | verifiziert |
| S4 | B | Zählung „27 von 48 verbessert“ gewichtet alle Indikatoren gleich (Ladesäulen = Altersarmut). Zur Steuerung ungeeignet. | Definition |
| S5 | B | Plausibilitätsverdacht Reihenbrüche: Existenzgründungen 8,5 → 1,8; Stickstoffüberschuss 77,1 → 28,5. | offen (Quelle prüfen) |
| S6 | C | `darmstadt_latest_year = 2026` entsteht nur durch *Beteiligung an Kommunalwahlen* (Zusatzquelle); Zeitraum-Label „2006–2024“ passt nicht. Gemischte Stichjahre 2021–2026 werden nicht je Karte ausgewiesen. | verifiziert |
| S7 | C | Typ II: „38 Lücken“, aber 2 sind lokal befüllt (Nr. 93, 94 = Haushalt-Ableitung) → **36 offen**. | verifiziert |
| S8 | C | BNK-Filter nennt „(19)/(41)/(60)“, live sind 18 Kern + 25 empfohlen. | verifiziert |

### Klima & Luft – `data/klima/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| K1 | A | **O₃-„WHO überschritten“** stützte sich auf „> 3 Tage über 120 µg/m³“ – die Datei selbst nennt das „Näherung“; die Schwelle entspricht keinem Jahreswert der WHO-Richtwerte. Das darf nicht in „WHO überschritten“ einfließen (behoben: keine O₃-Bewertung). | verifiziert (`method`-Feld) |
| K2 | B | O₃ nur für DEHE001 vorhanden; Verkehrsstation ohne O₃ (normal, aber nicht erklärt). | verifiziert |
| K3 | B | Möglicherweise gelten ab 2030 verschärfte EU-Jahresgrenzwerte (neue Luftqualitätsrichtlinie). Die Legende kennt nur die heutigen Werte. Nicht belegt – vor einer Aussage auf EUR-Lex prüfen. | offen |
| K4 | C | Temperaturreferenz: Mittel 1961–1990 = 9,99 °C (30 Jahre), 2016–2025 = 11,09 °C → +1,10 °C – rechnerisch korrekt (nachgerechnet). | **bestätigt** |
| K5 | C | O₃-3-Jahresmittel 12,7 Tage = (13+5+20)/3 – korrekt. | **bestätigt** |

### RIS / Stavo – `data/ris/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| R1 | A | **Frist-Quote 0 % bei 11 beantworteten Anfragen:** 5 von 11 (3 von 6 Kleinen, 2 von 5 Großen) nutzen als „Antwortdatum“ das **Sitzungsdatum der Kenntnisnahme** (`answer_source = consultation_meeting`) statt der schriftlichen Magistratsantwort. Das verlängert die Antwortdauer systematisch. Die Aussage „alle Anfragen verspätet“ ist so nicht belegt; die RIS-Karten werden deshalb nicht farblich bewertet. | verifiziert |
| R2 | A | **Status „Unklar“ = 149 von 328 Anträgen (45 %).** Die Karte „5 offene Vorlagen“ verschweigt das; „offen: 2“ im Status-Chart vs. „5 offener Rückstand“ (= inkl. angenommene Prüfaufträge ohne Folgebericht) – zwei Definitionen. | verifiziert |
| R3 | B | Stichprobe n = 14 Anfragen seit 2021 (`by_year` ohne 2024). Jahres-Median bei n = 1–5 ist kein Trend. | verifiziert |
| R4 | B | Die Ebene-1-Karte war immer `warn`, unabhängig von Daten. | verifiziert |
| R5 | C | Legende „§ 50 Abs. 3 HGO“ für „Rückstand ohne Folgebericht“: § 50 Abs. 3 HGO regelt die Unterrichtungspflicht des Gemeindevorstands, **§ 50 Abs. 2 HGO** die Überwachung/Anfragen. Die Zuordnung ist lose; mit `pdftotext Hessen_Gesetze/GemO_HE_2005.pdf` geprüft. | verifiziert |
| R6 | C | Wiedervorlage „§ 19 Abs. 3 GO Stavo – 3 Monate“, Antwortfristen 21 / 28 Tage (§§ 23, 21): stimmen mit `docs/parlamentsrecht-darmstadt.md` überein. | **bestätigt** |

### Presse / Medien – `data/presse_kpi/`

| ID | Sev. | Befund | Status |
| --- | --- | --- | --- |
| P1 | A | **Pressespiegel-Statistik (6.794 Artikel / 951 PDFs) liest aus einem externen, nicht öffentlichen Verzeichnis** (`PDF_DIR` in `sync_pressespiegel_kpi.py`). Nicht reproduzierbar in der CI, Lizenz/Herkunft der Zeitungs-PDFs ungeklärt, thematisch auf einzelne Fraktionen/Personen zugeschnitten. → Aus dem neutralen Dashboard entfernt (Skript, Test und Summary ins Volt-Repository verschoben). | verifiziert |
| P2 | B | Presseportal: nur Feb–Dez 2026; Instagram ab 2019; Pressespiegel ab 2023 – Prozentwerte nur innerhalb eines Kanals vergleichbar (steht in der Legende). | bestätigt |
| P3 | B | Konsistenz Presseportal: 177 + 398 − 63 = 512 = `articles_with_any_dezernent` ✔. | **bestätigt** |
| P4 | B | Framing: „OB vs. übrige Dezernent:innen“ als Hauptachse, „Amtszeit-Vergleich Benz/Partsch“ – wertend. → neutralisiert (alle Magistratsmitglieder gleichrangig). | behoben |

## 2. Legenden-Lücken

| ID | Befund | Maßnahme |
| --- | --- | --- |
| L1 | `warn` hatte zwei Bedeutungen: „eingeschränkte Basis“ (Lesehilfe) und „≤ 1,5 × Ziel“ (`targetBadge`). | Ampel nur bei belegtem Ziel; sonst **„ohne Richtwert“ (neutral)**. Eingeschränkte Datenbasis wird als eigenes Kennzeichen „Basis begrenzt“ dargestellt. |
| L2 | Diagrammachsen nennen nur 0 und Maximum, keine Einheit. | Einheit in Untertitel/Y-Achsenbeschriftung. |
| L3 | RIS-Status „Unklar“ nicht erklärt. | Legende ergänzt. |
| L4 | Karten ohne Stand-Datum und n. | Kartenfuß „Stand · n“ auf Ebene 1. |
| L5 | „Stabil“-Schwelle SDG, `other`-Status Mängelmelder, Proxy-Antwortdatum RIS, O₃-Näherung. | Je in die zugehörige Legende aufgenommen. |
| L6 | Harte Zahlen im Text (3 Ämter, 71 %, 58/38/4/6/81, 19/41/60, 6/8 Anfragen, 97/73/58/62/14). | aus den JSONs berechnet. |

## 3. Neutralität

* Parteispezifische Felder und Diagramme sind aus dem öffentlichen Dashboard entfernt (Details: separate Umzugsliste, nicht Teil des Commits).
* Bleibt (neutral): alle sechs Magistratsmitglieder in Personentabellen, alle Fraktionen gleichrangig, RIS-Titel (öffentliche Quelle), Partei-Regexe in `sync_livestream_vtt.py`.
* Ampelfarben nur noch bei belegtem Ziel.

## 4. Umsetzungsstand dieses Durchgangs (19.12.2026)

| Bereich | Umgesetzt |
| --- | --- |
| Neutralität | parteispezifische Felder/Diagramme entfernt, Pressespiegel aus Dashboard und Pages-Build genommen, neutrale Titel, wertender Amtszeitvergleich aus dem Export genommen |
| Ampel | `targetBadge` färbt nur noch bei amtlichem Wert (Fristen GO Stavo, EU-Grenzwerte); 14-Tage-/5-Tage-/3-Tage-Werte als „eigene Setzung“ grau; Ebene-1-Karten neutral, Hinweis „Basis begrenzt“ als eigenes Kennzeichen |
| Falsche Etiketten | SDG „Top 2 in Hessen“ → „Platz 1–2 unter 5 Großstädten“; „24 blockierte Dienste“ → error/blocked getrennt; Haushaltskarte „Controlling 2024“ ↔ Zins-Steuer-Quote 2023; Synthese „Zinslast steigt“ → nur gleichartige Zinsaufwendungen |
| Klima | O₃ ohne WHO-Bewertung (Skript, Test, JSON, Anzeige); Klima-Synthese aus `eu_ok`/`who_ok` abgeleitet |
| Hartcodierte Zahlen | 3 Ämter, 71 %, 58/38/4, 6/8 Anfragen, BNK-Zahlen aus den JSONs; Synthese-Fallbacks 97/73/58/62/14 entfernt |
| Legenden | globale Lesehilfe neu; ergänzt: Termine (Messreihe, 0-Quote, Median-Pooling), Mängelmelder (Stichprobe, Status „Sonstige“), Haushalt (abgeleitete SDG-16-Größen, Planvorlage), SDG (Stabil-Schwelle, 5er-Rang, Hessen-Vergleich), Klima (O₃ ohne WHO-Bewertung), RIS (Status „Unklar“, Antwortdatum-Proxy, § 50 Abs. 2/3 HGO) |
| Noch offen | T2 (Parser für „keine Termine“ gegen echte Portalseite prüfen), H3/H6 (Ist 2024/2025, Haushalt 2027), S5 (Reihenbrüche), K3 (Richtlinie 2024/2881 prüfen), Achsen-Einheiten in allen Diagrammen (L2) |

## 5. Umsetzungsstand Durchgang 21.12.2026

| Bereich | Umgesetzt |
| --- | --- |
| Mängelmelder – Stadtteil (M4) | Bereits im Commit `ec08bd4` per Point-in-Polygon gelöst. Koordinaten stammen **nur aus dem Detailabruf** (1.104 Meldungen mit Koordinaten, 1.105 mit Detailabruf – eine davon ohne Koordinaten; Stand 21.12.2026). „Unbekannt“ (2.186 von 3.632) sinkt daher nur über den Backfill (Workflow „Öffentlichen Mängelmelder aktualisieren“, `max_details`, derzeit 400 je Lauf). Gleiche Stellschraube wie die Abschlussdatum-Quote (M1: 642 von 2.279 = 28,2 %). |
| TEVIS-Wartung (T7) | Status `maintenance` getrennt von `error` bereits umgesetzt (`sync_termine.py`, Tests grün). |
| CI-Guardrail | `pages.yml` führt vor dem Build `node --check site/app.js` und `scripts/check_kpi_schema.py` aus. **Grenze:** Auf `*.github.io` lädt das Dashboard die Daten live von `raw.githubusercontent.com/…/main/data/`; defekte KPI-Dateien sind also schon mit dem Daten-Commit sichtbar. Der Check macht den Fehler im Pages-Lauf sichtbar (roter Lauf, kein Deploy der Seite), verhindert ihn aber nicht. Der Schema-Check prüft die Felder, die Ebene 1 und die Kartenköpfe lesen (fehlende Felder erschienen bisher stumm als „–“). Negativtest: fehlendes Feld → Exit 1. |
| Herkunft des Maßstabs | Ebene-1-Karten zeigen „Rechtliche Frist / Grenzwert“ (EU-Grenzwerte Klima; GO Stavo §§ 21, 23 RIS), „Wissenschaftliche Empfehlung“ (WHO 2021, ohne Farbwertung), „Eigene Setzung“ (14/5/3 Tage; M2/T6 bleiben ohne Quelle, **nicht** als „311-Benchmark“ etikettiert) und „Kein Richtwert“. |
| Verläufe auf Ebene 1 | Nur wo eine gleichartige Reihe existiert: Mängelmelder neue Meldungen/Monat (12 volle Monate, ohne laufenden), Haushalt ordentliches Ergebnis Ist 2019–2023, Klima Jahresmitteltemperatur (20 Jahre); bei Mängelmelder und Klima ohne Anfang-Ende-Differenz (saisonal bzw. Einzeljahr-Rauschen, Klima-Kopfzahl bleibt +1,1 °C ggü. 1961–1990). **Bewusst kein Vormonatsvergleich** für TEVIS (T1), RIS (R3) und die Bearbeitungsdauer (M1): dort fehlt die belastbare Reihe. Keine Farbwertung. |
| Druckansicht | `@media print` für „Überblick“: 2 Seiten A4 (geprüft mit Chromium-PDF), Navigation, Details-Buttons und Dezernats-Matrix ausgeblendet, Druckkopf mit Datum, Button „Lagebild drucken“. |
| RIS-Lücke (R3) | Siehe `docs/ris-anfragen-luecke.md`: mandari Insight liefert keinen Zusatzbestand; Hinweis auf der RIS-Karte ergänzt. |
| Stadtwirtschaft & Beteiligungen | Branch `claude/stadtwirtschaft-kpi-175ca7` gemergt (`data/stadtwirtschaft/kpi_summary.json`, Extraktionsskript, Test, `docs/verwaltung-kpi-stadtwirtschaft.md`). Dashboard: neuer Unterbereich „Stadtwirtschaft & Beteiligungen“ (Finanzen) und siebte Karte auf Ebene 1. Nur überschneidungsfreie Summen (6 Einheiten), keine Gesamtsumme, kein Verhältnis zum Kernhaushalt, keine Ampel; Schuldenvergleich fehlt, weil `data/haushalt` keinen Kernhaushalt-Schuldenstand enthält. Schema-Check und Pages-Kopie erweitert. |
