# Beteiligungsberichte 2008–2024 als Datenquelle

Quelle: [Mediathek der HEAG](https://www.heag.de/mediathek/beteiligungsberichte/). 17 Beteiligungsberichte der Wissenschaftsstadt Darmstadt (Geschäftsjahre 2008 bis 2024) samt Beilagen, zusammen 60 PDFs.

## Abfragen

```bash
python3 scripts/search.py --beteiligung                                   # alle Gesellschaften
python3 scripts/search.py --beteiligung "Klinikum Darmstadt GmbH" --kennzahl Jahresergebnis
python3 scripts/search.py --beteiligung "bauverein AG" --art organe --von 2024
python3 scripts/search.py --beteiligung mobilo --art stadtbeziehungen --kennzahl Zuschüsse
python3 scripts/search.py "Lichtwiesenbahn" --category beteiligungsbericht   # Volltext
```

Im MCP-Server `darmstadt-data` heißt das Werkzeug `get_beteiligung_data`. Frühere Namen funktionieren („HSE" führt zur ENTEGA AG). Bei den Finanzdaten zählt je Geschäftsjahr der jüngste Bericht; abweichende ältere Angaben stehen daneben. Die anderen Tabellen (`--art`) zeigen jeden Bericht einzeln. In der allgemeinen Volltextsuche erscheinen die Berichte erst nach allen anderen Quellen, damit alte Jahrgänge nichts Aktuelles verdrängen.

**Zitieren:** Bericht und PDF-Seite angeben, zum Beispiel „Beteiligungsbericht 2024, PDF-S. 351". Die gedruckte Seitenzahl weicht in vielen Jahrgängen ab (`seite_gedruckt`).

## Aktualisieren

```bash
python3 scripts/sync_beteiligungsberichte.py      # lädt nur Neues (--force: alles)
python3 scripts/extract_beteiligungsberichte.py   # liest alle Jahrgänge neu aus
python3 -m unittest scripts/test_beteiligungsberichte.py
python3 scripts/build_index.py
python3 scripts/export_beteiligungen_zeitreihen.py   # Verläufe für das Dashboard
```

Der letzte Schritt schreibt `data/stadtwirtschaft/zeitreihen.json` für den Dashboard-Tab „Stadtwirtschaft & Beteiligungen" (Klinikum, HEAG mobilo, HEAG-Konzern). Die „sonstige Eigenkapitalveränderung" des Klinikums ist berechnet: Veränderung des Eigenkapitals minus Jahresergebnis. Die Begleittexte stehen im Skript; bei einem neuen Bericht müssen Zeitraum und Texte dort und in `site/app.js` geprüft werden.

Die PDFs (244 MB) liegen unter `data/beteiligungsberichte/pdf/` und sind nicht im Git. `manifest.json` nennt Adresse, Prüfsumme und Abrufdatum jeder Datei.

## Dateien in `data/beteiligungsberichte/`

| Datei | Inhalt |
| :--- | :--- |
| `finanzdaten/<Jahr>.csv` | Bilanz, GuV und Kennzahlen je Gesellschaft, jeweils drei Jahre pro Zeile |
| `gesellschaften.csv` | Stammdaten je Bericht; `einheit_id` verbindet eine Gesellschaft über Umbenennungen hinweg |
| `eigentum.csv` | Gesellschafter und eigene Beteiligungen mit Anteil |
| `organe.csv` | Geschäftsführung, Vorstand, Aufsichtsgremien mit Funktion und Vergütung wie gedruckt |
| `zahlenspiegel.csv` | Übersichtstabelle des Berichts |
| `stadtbeziehungen.csv` | Zuschüsse, Ausschüttungen, Konzessionsabgaben, Bürgschaften |
| `kerngroessen_stadtkonzern.csv` | Summen je Geschäftsfeld (nur in den Berichten 2023 und 2024 abgedruckt) |
| `texte/*.md` | Unternehmenszweck, Lageberichte und allgemeiner Teil mit Seitenangabe |
| `pruefung.csv` | Stellen, an denen eine Rechen- oder Querprüfung nicht aufgeht |
| `korrekturen_folgeberichte.csv` | gleiches Geschäftsjahr, anderer Wert in einem späteren Bericht |
| `zusammenfassung.json` | Umfang und Prüfergebnisse |

`bereich` in den Finanzdaten: `aktiva`, `passiva`, `guv`, `kennzahlen_*` und `kurzuebersicht` (kleine Gesellschaften ohne eigene Bilanzseite). Zahlen stehen mit Dezimalpunkt. Geldbeträge sind TEUR, wenn `einheit` nichts anderes sagt; Piecki (Polen) berichtet in tausend Złoty (`TPLN`). `status` nennt „vorläufig", „Plan" oder „Ansatz", wenn der Spaltenkopf das sagt. `k.A.`, `-` und Druckfehler wie `590:966` bleiben als Originaltext stehen.

## Vorsicht bei Zeitreihen

Die Erläuterungen in den Berichten haben sich geändert. Diese Reihen sind nicht durchgehend vergleichbar:

| Kennzahl | Bruch |
| :--- | :--- |
| Umsatz-, Eigenkapital-, Gesamtkapitalrentabilität, ROCE | ab 2014 vor Ergebnisübernahme und -abführung |
| Gesamtkapitalrentabilität | ab 2011 einschließlich Fremdkapitalzinsen |
| Verschuldungsgrad | bis 2016 mit anteiligem Sonderposten, ab 2017 Fremdkapital durch Eigenkapital |
| EBIT | Definition 2017 angepasst (Abschreibungen auf Finanzanlagen) |
| Beschäftigte | bis 2012 Gesamtzahl einschließlich Auszubildender, ab 2013 Auszubildende getrennt; daher zwei Kennzahl-IDs |
| Ältere Beschäftigte | 2015/2016 „über 55", ab 2017 „über 50" |
| Prozentwerte | 2008/2009 auf ganze Zahlen gerundet |

Maßgeblich ist das Berichtsjahr, nicht das Geschäftsjahr: Ein Bericht rechnet auch seine beiden Vorjahre nach seiner eigenen Definition. Jahresergebnisse von Gesellschaften mit Ergebnisabführung sind regelmäßig 0; aussagekräftiger ist dann `jahresergebnis_vor_ergebnisuebernahme_teur` im Zahlenspiegel.

## Auffälligkeiten in den Berichten selbst

Nichts davon wurde korrigiert, die Daten geben den Druck wieder.

- **2015, Zahlenspiegel:** Investitionen stehen offenbar in Mio. EUR, der Spaltenkopf sagt TEUR (HEAG Konzern: 134 statt 134.443 auf der Einzelseite).
- **Zuschüsse, Berichte 2023 und 2024 (je S. 29):** Bei EAD und Kongresszentrum wiederholt die mittlere Spalte (Vorjahr) die Werte von 2021, die erste Spalte ist leer. Die Spalte des Berichtsjahrs stimmt mit der gedruckten Summe überein. Für 2022 deshalb Bericht 2022 nehmen (1.358 und 2.800 TEUR), für 2023 Bericht 2023 (1.450 und 3.041 TEUR).
- **Zuschüsse, Berichte 2016 und 2017:** Die gedruckte „Summe" umfasst nur den zweiten Tabellenteil, ohne die Eigenbetriebe.
- **Konzessionsabgaben 2012 im Bericht 2013:** Die Einzelwerte ergeben 9.603, gedruckt ist 8.988.
- **Sparkasse, Zahlenspiegel 2022 und 2024:** beide Male 5.758.730 TEUR Bilanzsumme, auf den Einzelseiten stehen 5.986.731 und 6.515.387. Die Einzelseite nehmen.
- **WEO 2014, Gesundheitsamt 2021/2022, Werkstätten 2018:** Summe Aktiva und Summe Passiva sind verschieden gedruckt.
- **2012, Zahlenspiegel (WEO, HSE NATURpur Energie):** Bericht und Beilage nennen verschiedene Werte. Übernommen ist der im Bericht sichtbare.
- **Alle weiteren Fälle:** `pruefung.csv`.

## Prüfung und Grenzen

- Jede Zeile der Finanzdaten mit drei lesbaren Zahlen (112.044) wurde mit einem zweiten Textauszug derselben PDF-Seite verglichen (anderer Modus von `pdftotext`): keine Abweichung. Das bestätigt die Zahlen, nicht jede Beschriftung.
- 359 Werte decken sich mit dem früher erstellten `data/stadtwirtschaft/kpi_summary.json`.
- Zahlenspiegel und separate Beilage stimmen überein, soweit die Namen gleich geschrieben sind (Ausnahme 2012, siehe oben). Die Beilage 2023 enthält keinen lesbaren Text.
- Am Seitenbild geprüft wurden nur Stichproben.
- **Nicht als Tabelle erfasst:** Diagramme der Geschäftsfelder, An- und Verkäufe von Anteilen, Bürgschaften ab 2011, HEAG-Dividenden 2004–2014 und Frauenanteile 2013. Der Text dazu steht in `texte/`. Poster und Geschäftsfeld-Beilagen sind heruntergeladen, aber nicht ausgelesen.
- `organe.csv` enthält Namen und Vergütungen von Mandats- und Funktionsträgern, so wie sie in den öffentlichen Berichten stehen. Wer dieselbe Person ist, wird nicht abgeglichen.
