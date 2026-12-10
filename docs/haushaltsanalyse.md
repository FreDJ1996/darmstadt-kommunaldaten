# Darmstadts Haushalt auswerten

## Dateien und Abfrage

Die [Haushaltstabellen](../data/statistik/haushalt/) enthalten die sechs IKVS-Exporte und die extrahierten Mandari-Zeitreihen. Der [Quellenkatalog](../data/berichte/haushalt/mandari.json) verknüpft Vorgänge, Aktenzeichen und PDF-Anlagen. Im [Berichtsordner](../data/berichte/haushalt/) liegt auch der Jahresabschluss 2022.

```bash
python3 scripts/haushalt.py --build
python3 scripts/haushalt.py --kennzahl 'Ordentliches Ergebnis' --stand Ist
python3 scripts/haushalt.py --kennzahl 'Aufwanddeckungsgrad [%]'
```

Der Aufbau von `data/haushalt.sqlite` funktioniert offline mit der Python-Standardbibliothek. Die Tabellen heißen `vorgaenge`, `dokumente` und `messwerte`. Letztere enthält den amtlichen Gemeindeschlüssel, das Bezugsjahr, den Datenstand, den Bereich, die Kennzahl, die Einheit, die Fassung und die Quelle. Die Fundstelle ist bei CSVs die Zeile einschließlich Kopfzeile, bei PDFs die PDF-Seite ab eins. Geldbeträge sind in Cent gespeichert, Prozentwerte in Hundertstel-Prozentpunkten. Ein leeres Wertfeld steht für eine fehlende Angabe. Ein ausdrücklich ausgewiesener Nullbetrag ist 0.

Für einen neuen Quellenstand zuerst `python3 scripts/sync_haushalt.py`, dann `python3 scripts/extract_haushalt.py` und schließlich `python3 scripts/haushalt.py --build` ausführen. Der Abruf benötigt requests, die Extraktion pdftotext. Der Downloader durchsucht alle Seiten der öffentlichen Darmstädter OParl-Vorgangsliste anhand der Titel und prüft die Originaldateien gegen die von Mandari gelieferten SHA-256-Prüfsummen. Der lokale Dokumenten-Cache liegt unter `data/berichte/haushalt/mandari_pdfs/`. Katalog, Extraktion und Import lassen sich getrennt wiederholen. Neue oder abweichende Tabellenlayouts benötigen eine fachliche Prüfung, bevor Werte in die Zeitreihe gelangen.

### Abdeckung des ersten Imports am 10. Dezember 2026

Der Lauf hat alle 7.396 Darmstädter Vorgangstitel aus 74 OParl-Seiten geprüft. Die Suchbegriffe für Satzungen, Pläne, Nachträge, Investitionsprogramme, Finanzcontrolling und Jahresabschlüsse ergaben 273 Vorgänge von Januar 2006 bis November 2026 mit 1.255 unterschiedlichen Originaldateien. Ein Treffer kann auch eine Änderung, einen Antrag oder eine Genehmigung betreffen. Nur in einer Anlage erwähnte Haushalte können der Titelsuche entgehen.

Die numerische Extraktion deckt Satzungsvorlagen für 2010 und 2013–2026 ab, Ist-Ergebnisse für 2019–2023 und ausgewählte Jahrescontrolling-Quoten. Weitere Jahrgänge liegen als Originale im Cache. Ein PDF-Treffer allein ergibt noch keine vergleichbare Zahlenreihe. Die IKVS-Fassung liefert zusätzliche Produktbereiche und Investitionen. Insgesamt enthält die Datenbank 4.530 Wertfelder, davon 3.334 mit Zahlen.

## Was aus IKVS öffentlich nachvollziehbar ist

Die Stadt verlinkt den interaktiven Doppelhaushalt frei zugänglich. Die CSVs enthalten aggregierte Haushaltspositionen, Produktbereiche, Kennzahlen und benannte Investitionsmaßnahmen. Die Spalten reichen vom vorläufigen Rechnungsergebnis 2023 bis zur Finanzplanung 2029. Es handelt sich somit auch um Zukunftswerte. In den Exporten wurden keine Zugangsdaten, personenbezogenen Falllisten oder individuellen Bezüge festgestellt. Besonders die Maßnahmenliste ist detaillierter als die Satzung. Der Vergleich von Summen belegt die öffentliche Herkunft dieser Summen, eine zeilenweise Gleichheit aller sechs Exporte mit der anonymen Ansicht ist offen. [Haushalt und Finanzen der Stadt](https://www.darmstadt.de/rathaus/politik/haushalt-und-finanzen)

Die öffentliche Anlage 2 zu 2026/0036 enthält auf PDF-Seite 4 für 2026 ordentliche Erträge von 990.614.716 Euro und einen laufenden Zahlungssaldo von 11.151.563 Euro. Beide Beträge stehen auch im IKVS-Export. Die ordentlichen Aufwendungen betragen in der Anlage 1.021.416.566 Euro, in IKVS 1.021.416.219 Euro. Die Abweichung von 347 Euro ist als Versionsunterschied mit offener Ursache zu behandeln. Die Anlage trägt einen Platzhalter für das Beschlussdatum. Im Datenmodell ist sie als Planvorlage gekennzeichnet. [Änderungsvorlage und Haushaltsplan](https://mandari.de/insight/dokumente/cfaefd7c-d21b-5c6f-aec3-ed2d49a8508e/preview/)

## Kennzahlen für den Einstieg

| Kennzahl | Historische Einordnung | Frage für die Haushaltsberatung |
| --- | --- | --- |
| Ordentliches Ergebnis | Ist 2019 +23,72 Mio. €, 2020 +56,02, 2021 +4,20, 2022 +9,69 und 2023 −67,84. | Welche laufenden Erträge oder Aufwendungen erklären den Wechsel ins Defizit? |
| Laufender Zahlungssaldo | Vorläufiges Ist 2023 −36,02 Mio. €, Ansatz 2025 −2,99 und 2026 +11,15. | Welche Mittel bleiben aus dem laufenden Betrieb für Tilgung und Investitionen? |
| Zinsen und ähnliche Aufwendungen | Vorläufiges Ist 2023 16,26 Mio. €, Ansatz 2026 27,33 und Planung 2029 35,59. | Wie viel Spielraum binden die Finanzierungskosten? |
| Aufwanddeckungsgrad | IKVS weist 2026 96,83 % und 2029 100,26 % aus. Die Werte bis 2025 fehlen in der KPI-Tabelle. | Unter welchen Planannahmen wird die Deckung erreicht? |
| Transferaufwandsquote | Ansatz 2026 45,63 %, Planung 2029 47,49 %. | Welche Leistungsbereiche, Fallzahlen oder Kostenerstattungen treiben den Anteil? |
| Steuer- und Zuwendungsquote | IKVS 2026 49,83 % bzw. 27,22 %, Planung 2029 51,41 % bzw. 27,80 %. | Wie verändert sich der Finanzierungsmix? |
| Sach- und Dienstleistungsintensität | Ansatz 2026 19,23 %, Planung 2029 17,78 %. | Sinkt der absolute Aufwand oder wächst nur der Nenner? |

Das Jahrescontrolling liefert zusätzlich sieben Quoten für 2019, 2020, 2021, 2023 und 2024. Die Zinslastintensität stieg zuletzt von 1,84 % auf 2,08 %. Die Steuerertragsquote lag 2024 bei 47,10 %, die Personalaufwandsquote bei 19,91 %. Die Transferaufwandsquote des Controllings (24,66 % im Jahr 2024) und die gleichnamige IKVS-Reihe werden separat geführt. Für einen Anschluss der Reihen sind die Kontenabgrenzungen zu prüfen. [Finanzcontrolling Januar bis Dezember 2024, PDF-Seiten 12–15](https://mandari.de/insight/dokumente/f0d5ca7a-67ea-5f37-af92-f3741c5e3fd4/preview/)

Die [Ist-Werte und Satzungsvorlagen](../data/statistik/haushalt/mandari_zeitreihen.csv) sind mit PDF-Seite und Quelle belegt. Zwei Nachweise desselben Ist-Werts können aus aktuellem Abschluss und Vorjahresspalte stammen. Bei Zeitreihen je Jahr und Abschlussfassung auswählen und niemals über Versionen summieren. Der [IKVS-Datenstand](../data/statistik/haushalt/) unterscheidet sich von den Satzungsvorlagen. Prozentwerte stammen aus der jeweiligen Definition des Berichts. Eine Vergleichskommune braucht für dieselbe Kennzahl denselben Zähler und Nenner.

## Kita-Vergleich mit anderen Kommunen

1. **Mit Offenbach und Kassel beginnen.** Für einen Pilotvergleich drei hessische kreisfreie Städte im selben abgeschlossenen Jahr betrachten. Gemeindegrenze, Jugendhilfeträger, Ausgliederungen und Leistungsumfang je Stadt dokumentieren. Kommunale Rechnungsergebnisse, Jugendhilfeplanung und Betriebskostenzuschüsse an freie Träger zusammenführen. [Kommunale Finanzstatistik Hessen](https://statistik.hessen.de/unsere-zahlen/finanzen)
2. **Den kommunalen Zuschussbedarf je belegtem Platz berechnen.** Zähler ist der laufende Aufwand für die verglichenen Einrichtungen einschließlich Zahlungen an freie Träger, abzüglich zugehöriger Elternbeiträge, Landesmittel und weiterer zurechenbarer Erträge. Eigene Einrichtungen und freie Träger zunächst getrennt ausweisen. Durchlaufende Zuschüsse einmal zählen. Immobilienkosten, interne Verrechnungen, Abschreibungen und Investitionen mit derselben Regel behandeln. Der gesamte Produktbereich Kinder-, Jugend- und Familienhilfe umfasst weitere Leistungen.
3. **Den richtigen Nenner erheben.** Monatliche Belegung über das Jahr mitteln. Für einen zweiten Vergleich die vereinbarten Wochenstunden durch eine gemeinsame Referenz von 40 Stunden teilen und zu Vollzeitplatzäquivalenten summieren. U3, Ü3, Hort und Tagespflege getrennt behandeln. Die amtliche Statistik nennt zum 1. März 2025 für Darmstadt 8.532 und für Offenbach 8.068 genehmigte Plätze. Diese Kapazitätszahlen eignen sich als Plausibilitätsprüfung. Für Kosten je belegtem Jahresplatz fehlen Belegung und Jahresdurchschnitt. [Hessische Kinderbetreuungsstatistik, Tabelle 15](https://statistik.hessen.de/sites/statistik.hessen.de/files/2026-02/kv7_j25.pdf)
4. **Eine Abweichung erklären.** Neben Euro je Platz auch Auslastung, Betreuungsdauer, Personalbesetzung, Integrationsangebote und Trägermix anzeigen. Innerhalb vergleichbarer Gruppen den Median und die Spannweite über mehrere Jahre betrachten. Erst dann untersuchen, ob der Unterschied aus Leistungsumfang, Preisniveau, Auslastung oder vermeidbarem Aufwand folgt. [Hessischer Rechnungshof, Kommunalbericht 2024](https://rechnungshof.hessen.de/sites/rechnungshof.hessen.de/files/2024-10/kommunalbericht_2024.pdf#page=97)
5. **Vergleichsdaten speichern.** Pro Stadt AGS, Jahr, Trägergruppe, Altersgruppe, Aufwand, Erträge, belegte Platzmonate, Betreuungsstunden sowie Quellen und Abgrenzung erfassen. Erst nach fachlicher Freigabe den Quotienten aus den Summen berechnen. Fehlende Nenner sperren den Vergleich. In der vorliegenden Datenbank fehlen noch die kommunenscharfen Betriebs- und Belegungsdaten für einen belastbaren Eurovergleich.

## Vorschlag für die Website

**Erste Ausbaustufe:** Eine statische Website auf GitHub Pages bekommt beim Build aus SQLite kleine, versionierte JSON- oder CSV-Dateien. Die Startseite zeigt das jüngste Ist-Ergebnis samt Vorjahresänderung, den laufenden Zahlungssaldo und die Zinsentwicklung. Ein Klick öffnet Zeitreihe, Eurobetrag, Datenstand, Bezugsjahr und PDF-Seite. Plan und Ist bekommen getrennte Linien. Eine Quellenansicht erklärt Lücken, unterschiedliche Fassungen und die Herkunft der Zahlen.

**Zweite Ausbaustufe:** Ein Vergleichsformular bietet Kennzahl, Zeitraum, Kommune, Trägergruppe und Bezugsgröße an. Gespeicherte Filter erhalten teilbare URLs, Tabellen einen CSV-Download. Der Kita-Vergleich wird erst freigeschaltet, wenn für mindestens zwei Städte Zähler und Nenner mit gleicher Abgrenzung vorliegen.

**Dritte Ausbaustufe:** Eine Frage wie „Wie hat sich Darmstadts ordentliches Ergebnis seit 2019 entwickelt?“ wird in eine strukturierte Auswahl aus vorhandenen Kennzahlen, Jahren, Kommunen und Datenständen übersetzt. Ein geprüfter Abfragedienst berechnet Werte, Tabelle und Grafik aus denselben Daten wie das Formular. Bei „Kita-Kosten“ fragt die Oberfläche nach Gesamtkosten oder kommunalem Zuschuss und nach belegten oder genehmigten Plätzen. Die Antwort zeigt Filter, Datenlücken und Quellen. Für einen Sprachmodell-Dienst bleibt der API-Schlüssel serverseitig. Für die ersten beiden Stufen genügt statisches Hosting.
