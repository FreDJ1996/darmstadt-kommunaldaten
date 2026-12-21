# Stadtwirtschaft: Kernhaushalt und Beteiligungen

`data/stadtwirtschaft/kpi_summary.json` stellt Kennzahlen der Darmstädter Beteiligungen neben den Kernhaushalt. Ein großer Teil der Investitionen und Schulden liegt außerhalb des städtischen Haushalts, bei HEAG-Konzern, Klinikum, bauverein und den Eigenbetrieben. Die Datei macht das sichtbar, ohne die Größen zu vermischen.

Erzeugt wird die Datei von [`scripts/extract_beteiligungen.py`](../scripts/extract_beteiligungen.py) aus den lokalen PDFs. Der Offline-Test ist [`scripts/test_beteiligungen.py`](../scripts/test_beteiligungen.py).

```bash
python3 scripts/extract_beteiligungen.py
python3 -m unittest scripts/test_beteiligungen.py
```

## Quellen

Alle Quellen liegen in `Stadtwirtschaft/`. Zitiert wird als „Dokument, S. n“. In Anlage 1 ist die Seitenzahl die gedruckte Seitenzahl und zugleich die PDF-Seite; das Skript prüft das für jede zitierte Einzelseite. Bei den übrigen Dokumenten steht „PDF-S. n“ für die Seite im PDF. Bei der Stadtwirtschaftsstrategie weicht sie von der gedruckten Seitenzahl ab (PDF-S. 6 trägt die gedruckte Zahl 1).

| Dokument | Verwendung |
| --- | --- |
| 27. Beteiligungsbericht 2024, Anlage 1 (576 S.) | alle Kennzahlen: Zahlenspiegel S. 33–38, Einzelseiten, Konzernsummen S. 20, Bürgschaften und Zuschüsse S. 28–29, Kennzahlendefinitionen S. 558–563 |
| Magistratsvorlage 2025/0263 | Berichtssummen mit Vorjahr (Querprüfung) |
| Anlage 2 (Beteiligungsposter) | nur zur Prüfung der Konzernzugehörigkeit, keine Zahlen übernommen |
| Magistratsvorlage 2025/0325 (Aufsichtsrat Klinikum Holding GmbH) | Kontext zur geplanten Holding, keine Kennzahlen |
| Stadtwirtschaftsstrategie 2030 | bestätigt die Berichtssummen 2024 (Gesamtleistung 4.035 Mio. €, Bilanzsumme 6.465 Mio. €) |
| Darmstädter Beteiligungskodex | keine Kennzahlen |

Berichtsjahr ist 2024 (Stichtag 31.12.2024). Jede Einzelseite enthält auch 2022 und 2023; diese stehen unter `history`.

## Aufbau der JSON-Datei

| Block | Inhalt |
| --- | --- |
| `entities[]` | je Einheit `id`, `name`, `kind`, `scope_note`, `status_by_year`, `stadt_anteil`, `metrics` |
| `entities[].metrics.<name>` | `unit`, `fiscal_year`, `value`, `source` für 2024, dazu `history[]` mit 2022 und 2023 (je `fiscal_year`, `value`, `source`, `status`) |
| `stadtkonzern_reported` | die „teilkonsolidierten“ Summen des Berichts (S. 20) einschließlich Aufteilung nach acht Geschäftsfeldern |
| `stadt_beziehungen` | Bürgschaften, Zuschüsse/Verlustausgleiche, Ausschüttungen, Konzessionsabgaben, Kapitalzuführungen |
| `consolidation` | Regel, Überlappungsnachweis, überschneidungsfreie Summen, Grund für die fehlende Gesamtsumme |
| `comparison_kernhaushalt` | Vergleich mit `data/haushalt/kpi_summary.json` samt `method_note` |
| `cross_checks`, `data_quality_notes` | Querprüfungen und im Bericht selbst widersprüchliche Angaben |
| `definitions` | Definition jeder Kennzahl nach dem Bericht |

Metriken je Einheit: `bilanzsumme`, `eigenkapital`, `eigenkapitalquote_pct`, `verbindlichkeiten_gesamt`, `bankverbindlichkeiten`, `kreditaufnahmen`, `veraenderung_verschuldung`, `investitionen`, `jahresergebnis_vor_ergebnisuebernahme`, `jahresergebnis_guv`, `ergebnisuebernahme`, `beschaeftigte_durchschnitt_inkl_azubis`. Beträge stehen in TEUR. `stadt_anteil` enthält `unmittelbar_pct` und `mittelbar_pct` wie gedruckt.

Einheiten: HEAG-Konzern, Teilkonzerne ENTEGA, bauverein, HEAG mobilo und Klinikum, HEAG Holding AG, Klinikum Darmstadt GmbH, bauverein AG sowie die Eigenbetriebe EAD, IDA, Bäder und Darmstädter Werkstätten. Was der Bericht nicht ausweist, ist `null`. Das betrifft die Beteiligungsquote der Teilkonzerne („-“) und die Quote der Stadt an der künftigen Klinikum Holding (die Vorlage nennt keine).

## Ausgewählte Werte 2024

Aus dem Bericht übernommen, gerundet auf Mio. €. Eigenbetrieb IDA ist als „vorl.“ gekennzeichnet.

| Einheit | Bilanzsumme | Eigenkapital (Quote) | Verbindlichkeiten, davon Banken | Investitionen | Jahresergebnis vor Ergebnisübernahme | Beschäftigte Ø |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HEAG-Konzern | 3.925 | 483 (12,3 %) | 2.342, davon 1.375 | 367 | 29,6 | 3.502 |
| Teilkonzern bauverein | 1.392 | 424 (30,5 %) | 846, davon 624 | 149 | 20,8 | 336 |
| Teilkonzern Klinikum | 398 | 22 (5,6 %) | 207, davon 123 | 10 | −7,4 | 3.008 |
| EAD | 92 | 20 (21,8 %) | 65, davon 55 | 8 | 0,7 | 846 |
| IDA (vorl.) | 696 | 216 (31,1 %) | 404, davon 357 | 51 | −4,0 | 217 |

Die Beteiligungsquote der Stadt steht je Einheit unter `stadt_anteil`: HEAG Holding AG 94,99 % unmittelbar, Klinikum Darmstadt GmbH 100 % unmittelbar, bauverein AG 5,86 % unmittelbar und 88,89 % mittelbar (nicht addiert).

## Kennzahlendefinitionen

Der Bericht definiert seine Kennzahlen selbst (S. 558–563):

- **Bankverbindlichkeit:** Verbindlichkeiten gegenüber Kreditinstituten.
- **Investitionen:** Summe der Zugänge zu immateriellen Vermögensgegenständen, Sachanlagen und Finanzanlagen. Das sind bilanzielle Zugänge, keine Zahlungen.
- **Veränderung der Verschuldung:** Verbindlichkeiten des Geschäftsjahres minus Vorjahr, bezogen auf alle Verbindlichkeiten.
- **Beschäftigte:** Arbeitnehmer plus Auszubildende. Die Zeile „Beschäftigte im Jahresdurchschnitt, Summe“ enthält tatsächlich nur Arbeitnehmer. Die Datei addiert beide und prüft gegen den Zahlenspiegel (HEAG-Konzern 3.338 + 164 = 3.502). Es sind Jahresdurchschnitte, keine Vollzeitäquivalente.

### Jahresergebnis: zwei Definitionen

Der Zahlenspiegel weist das Jahresergebnis **vor** Ergebnisübernahme aus, die GuV der Einzelseiten **nach** Ergebnisübernahme. Wo die Stadt oder die Muttergesellschaft Verluste ausgleicht, unterscheiden sich beide stark. Beim Teilkonzern HEAG mobilo sind es −44.522 gegenüber 0 TEUR, bei den Bädern −8.241 gegenüber −3.391 TEUR.

Die Datei führt beide getrennt. Für Vergleiche gilt `jahresergebnis_vor_ergebnisuebernahme`. Für 2022 und 2023 ist es abgeleitet (Jahresergebnis minus Ergebnisübernahme) und als `derived` markiert. Für 2024 wurde die Ableitung gegen den Zahlenspiegel geprüft und stimmt bei allen Einheiten. Die Vorzeichenkonvention der Ergebnisabführung geht aus den PDFs nicht hervor. Bei allen ausgewählten Einheiten ist sie 0; bei einem Wert ungleich 0 bricht das Skript ab, statt zu raten.

## Summenbildung und Doppelzählung

Eine Gesamtsumme der Stadtwirtschaft (`gesamtsumme_stadtkonzern`) gibt es in der Datei nicht, aus zwei Gründen:

1. Der Bericht enthält keinen Gesamtabschluss. Seine eigenen Summen auf S. 20 heißen „teilkonsolidiert“ (6.465 Mio. € Bilanzsumme, 592 Mio. € Investitionen, 9.513 Beschäftigte). Welche Konsolidierungsschritte angewandt wurden, erläutert er nicht. Die Datei übernimmt diese Werte nur als Berichtswerte (`stadtkonzern_reported`). Dabei wurde geprüft, dass die Summe der acht Geschäftsfelder die ausgewiesene Gesamtsumme ergibt (Rundungstoleranz 2 Mio. €).
2. Die Einzelseiten überschneiden sich. Der HEAG-Konzern enthält die Teilkonzerne ENTEGA, bauverein und HEAG mobilo. Die HEAG Holding AG hält deren Anteile; ihre Finanzanlagen sind 618.081 von 689.774 TEUR Bilanzsumme (S. 485). Der Block `overlap_check` zeigt für 2024: Summe aus drei Teilkonzernen plus Holding gegenüber dem HEAG-Konzern ergibt bei der Bilanzsumme +703.700 TEUR und beim Eigenkapital +716.902 TEUR. Teilkonzern und Einzelabschluss derselben Gesellschaft (bauverein, Klinikum) dürfen ebenfalls nie addiert werden.

Eine eigene Summe bildet die Datei nur über überschneidungsfreie Einheiten und nur für gleichartige Größen:

- **Mitglieder:** HEAG-Konzern (enthält seine Teilkonzerne schon), Teilkonzern Klinikum und die vier Eigenbetriebe EAD, IDA, Bäder, Werkstätten.
- **Warum überschneidungsfrei:** Gesellschafter der Klinikum Darmstadt GmbH ist ausschließlich die Stadt (S. 349). Das Klinikum gehört deshalb nicht zum HEAG-Konzern. Die Eigenbetriebe sind Sondervermögen der Stadt, keine Konzerngesellschaften.
- **Größen:** Bankverbindlichkeiten (Kreditinstitute, extern) und Investitionen sind gleichartig definiert. „Verbindlichkeiten gesamt“ ist nur bedingt summierbar: Der HEAG-Konzernwert ist konsolidiert, aber zwischen den sechs Mitgliedern und gegenüber der Stadt selbst (etwa Eigenbetriebe gegenüber der Gemeinde, Cash-Management mit der HEAG) bleiben Verbindlichkeiten unkonsolidiert. Diese Summe gehört nie neben einen Schuldenstand des Kernhaushalts.
- **Ergebnis:** Bankverbindlichkeiten 1.976 Mio. € (2022: 1.742; 2023: 1.784), Investitionen 440 Mio. € (2022: 326; 2023: 350).
- **Grenze:** Die Summen sind unvollständig. Sie decken nicht alle 126 Beteiligungen ab, zum Beispiel fehlen Wissenschafts- und Kongresszentrum, ZAS und DADINA. Jede Summe trägt ein `completeness`-Feld.

Nicht summiert werden Eigenkapital, Bilanzsumme und Jahresergebnis. Die Jahresergebnisse hängen von der Ergebnisübernahme ab. Die Stadt- und Kreis-Sparkasse ist Träger-, keine Beteiligungsstellung und fehlt in den Konzernsummen des Berichts (S. 18). Ihre Bilanzsumme weicht im Bericht selbst ab (S. 38: 5,76 Mrd. €, S. 495: 6,52 Mrd. €).

## Vergleich mit dem Kernhaushalt

`comparison_kernhaushalt` liest `data/haushalt/kpi_summary.json` und ändert sie nicht.

**Investitionen, eingeschränkt vergleichbar.** Verglichen wird Geschäftsjahr 2023, weil der Kernhaushalt nur dort ein Ist hat (vorläufig); 2024 ist im Kernhaushalt ein Ansatz und wird nicht ins Verhältnis gesetzt. Kernhaushalt 2023: 119,0 Mio. € Auszahlungen aus Investitionstätigkeit. Ausgewählte Beteiligungen 2023: 349,6 Mio. € Zugänge zum Anlagevermögen (2024: 440,3 Mio. €). Beide Werte stehen nebeneinander. Ein Verhältnis bildet die Datei bewusst nicht: Die Größen sind unterschiedlich definiert und die Beteiligungsauswahl ist unvollständig.

**Definitionsunterschiede** (Kurzfassung des `method_note`):

- Zugang laut Jahresabschluss gegenüber Auszahlung im Finanzhaushalt: Zeitpunkt (Bauzeit, Anzahlungen) und Umfang (Finanzanlagen, aktivierte Eigenleistungen) können abweichen.
- Beide Größen sind brutto, die Zusammensetzung der Kernhaushaltszahl ist im Datensatz nicht aufgeschlüsselt.
- Die Eigenbetriebe führen Sonderrechnungen nach § 115 Abs. 1 Nr. 3 HGO. Die IKVS-Quelldateien enthalten keine Zeilen zu Eigenbetrieben.
- Die Stadt zahlte 2024 Zuschüsse und Verlustausgleiche von 34.192 TEUR an Beteiligungen (S. 29). Ob sie in deren Investitionen stecken, weist der Bericht nicht aus.

**Schulden, nicht vergleichbar (`null`).** Die Kernhaushalt-Datei enthält keinen Schuldenstand, nur den Saldo aus Finanzierungstätigkeit (2023: 82,3 Mio. €) und die Kreditfinanzierungsquote. Beides sind Stromgrößen. Die Datei ergänzt keinen Stadtbestand und schätzt keinen. Er müsste aus Bilanz oder Jahresabschluss der Stadt stammen. Auf der Beteiligungsseite stehen Bankverbindlichkeiten (Bestand). Die Stadtbürgschaften von 357.253 TEUR (31.12.2024; begünstigt sind bauverein AG, BVD Gewerbe, HEAG Holding, HEAG mobilo, Klinikum und das Wissenschafts- und Kongresszentrum) sind Eventualverbindlichkeiten. Sie überschneiden sich mit den Bankverbindlichkeiten der verbürgten Unternehmen und dürfen nicht dazugerechnet werden.

## Grenzen und Auffälligkeiten im Bericht

- **Vorjahreswert Investitionen:** Die Vorlage nennt für 2023 451 Mio. €, die Tabelle auf S. 20 522 Mio. €. Der Bericht erklärt das nicht (`data_quality_notes` Q1). Für 2023 gelten die Einzelseiten; die Konzernsumme steht nur als Berichtswert.
- **Vorläufige Werte:** Bei den Eigenbetrieben IDA (2024), Bäder (2023, 2024) und Werkstätten (2022–2024) trägt die Spalte „vorl.“. Das steht je Wert unter `status`.
- **Rundung:** Bilanz- und Kennzahlenseiten weichen vereinzelt um 1 TEUR ab (bauverein AG Eigenkapital 343.511 gegenüber 343.510). Jede Metrik nutzt die unter `source` genannte Seite; die Querprüfung toleriert 2 TEUR.
- **Quelle:** Die Zahlen sind Selbstauskünfte der Gesellschaften im Beteiligungsbericht (Erstellung durch die HEAG), nicht ein Jahresabschluss der Stadt. Der Bericht nennt je Gesellschaft Wirtschaftsprüfer und Bestätigungsvermerk (Übersicht S. 566–568); die „vorl.“-Werte der Eigenbetriebe sind nicht abschließend.
- **Zeitabstand:** Der Bericht gilt für 2024. Die Klinikum Holding mit der Agaplesion Elisabethenstift gGmbH (Beschlüsse im September 2025, Aufsichtsratsbesetzung Dezember 2025) ist darin nicht abgebildet.
- **Zuschusszeilen:** Bei EAD und Wissenschafts- und Kongresszentrum (S. 29) passen die Zellen für 2022 und 2023 nicht zu den Summen. Verlässlich ist nur 2024 (Summe der Empfänger = 34.192 TEUR); nur dafür weist die Datei Einzelwerte aus.
- **Pflegestand:** Das Skript ist auf das Layout des 27. Berichts ausgelegt. Titel, Seitenmuster und Spalten sind fest hinterlegt. Bei einem neuen Bericht schlägt es lieber mit `ParseError` fehl, als falsche Zahlen zu liefern.

## Qualitätssicherung

`extract_beteiligungen.py` bricht ab, wenn eine Prüfung fehlschlägt:

- Eine Zeile muss je Seite genau einmal vorkommen und genau drei Werte haben (2022–2024).
- Zahlenspiegel gegenüber Einzelseite stimmen für Bilanzsumme, Eigenkapital, Investitionen, Beschäftigte und Jahresergebnis überein (Toleranz 2).
- Seite 20: acht Geschäftsfelder ergeben die ausgewiesene Summe. Dort trennt `pdftotext` einzelne Ziffern („6 4 .035“); das Skript probiert alle Gruppierungen und akzeptiert nur eine eindeutige.
- Zuschüsse 2024: Summe der Empfänger entspricht der ausgewiesenen Summe (34.192 TEUR).

Der Test enthält zusätzlich bekannte Einzelwerte (zum Beispiel HEAG-Konzern Bilanzsumme 3.924.840 TEUR, Klinikum Bankverbindlichkeiten 122.887 TEUR) und vergleicht die veröffentlichte JSON-Datei mit einer frischen Extraktion.

## Vorschlag für die Darstellung

Für das Dashboard bieten sich zwei Bausteine an. Beide sollten Stand (Geschäftsjahr 2024, Kernhaushalt-Vergleich 2023) und Quelle zeigen.

1. **Karte „Investitionen 2023: Kernhaushalt und ausgewählte Beteiligungen“** mit zwei Werten (119,0 und 349,6 Mio. €), ohne Quotient, und der Unterzeile „Zugang laut Jahresabschluss gegenüber Zahlung im Finanzhaushalt, unvollständige Auswahl“. Darunter die Aufteilung nach `member_values_eur`.
2. **Tabelle „Verschuldung der Beteiligungen 2024“** mit je Einheit Bilanzsumme, Eigenkapitalquote, Bankverbindlichkeiten, Investitionen und Spalte Beteiligungsquote. Ein Hinweis nennt, dass Kernhaushalt-Schulden hier nicht vorliegen, und weist die Stadtbürgschaften als Eventualverbindlichkeit separat aus.

Nicht verwenden: eine „Konzern-Gesamtschuld“, ein Verhältnis Beteiligungen zu Kernhaushalt, Ampeln oder Zielwerte. Der Bericht nennt zwar Zielbereiche für einzelne Kennzahlen (zum Beispiel Eigenkapitalquote über 15 %), sie sind aber allgemein und branchenabhängig, kein beschlossenes Ziel der Stadt.
