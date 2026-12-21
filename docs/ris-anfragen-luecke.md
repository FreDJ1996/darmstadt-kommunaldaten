# RIS: Lücke bei Anfragen (Stand 21.12.2026)

**Befund.** Im OParl-Bestand (`data/ris/papers_current.json`) liegen 14 Anfragen seit 2021 (6 Kleine, 8 Große; je Jahr 2021: 2, 2022: 2, 2023: 5, 2024: 0, 2025: 4, 2026: 1). Eine Gegenprüfung über mandari Insight (`kommune: darmstadt`) fand **keinen Zusatzbestand**: Anfragen sind dort keine Vorgangsart, sondern nur Sitzungsdokumente. Der lokale MCP `darmstadt-data` enthält keine Anfragen.

**Ursache (strukturell).** Nach § 23 GO Stavo (`Satzungen_Darmstadt/I_Allgemeine_Verwaltung/130_Geschäftsordnung_Stadtverordnetenversammlung.pdf`) werden Kleine Anfragen außerhalb von Sitzungen gestellt und innerhalb von 3 Wochen schriftlich über das Büro der Stadtverordnetenversammlung beantwortet (Abs. 1). Auf die Tagesordnung kommen sie nur auf Antrag bei Unzufriedenheit (Abs. 2). Die Antworten werden „im Parlamentsinformationssystem für Recherchezwecke öffentlich hinterlegt“ (Abs. 3, im Original geprüft). Der Bestand ist daher vermutlich auf Anfragen verzerrt, die auf der Tagesordnung landeten (Selektionsbias; aus den Daten nicht beweisbar).

**Nachweislich existierende, im Bestand fehlende Kleine Anfragen** (nur in Fragestunden/Transkripten erwähnt; Recherche per mandari/Transkripte, nicht einzeln im Original geprüft): 07.06.2022 (Bahnübergang Judenteich), 22.06.2023 (Fiktionsbescheinigungen), 14.06.2024 (Amt für Vielfalt), 16.10.2026 (Ludwigshöhviertel). Die „0“ für 2024 ist damit ein Erfassungsartefakt.

**Grenze der Prüfung.** `dokumente_suchen`/`vorgaenge_suchen` liefern je Abfrage nur 6–8 Treffer, der Datumsfilter greift bei Dokumenten nicht. Aussage daher: „kein Zusatzbestand gefunden“, nicht „vollständig ausgeschlossen“.

**Konsequenz.** Kein zusätzlicher Scraper (`sync_ris_kpi.py` liest Papers und Tagesordnungspunkte bereits). Stattdessen Hinweis im Dashboard und folgender Entwurf (nicht versendet; Absender/Fraktion offen).

## Entwurf an den Magistrat

> Betreff: Vollständige öffentliche Hinterlegung von Kleinen und Großen Anfragen samt Magistratsantworten
>
> Sehr geehrte Damen und Herren des Magistrats der Wissenschaftsstadt Darmstadt,
>
> nach § 23 Abs. 3 der Geschäftsordnung der Stadtverordnetenversammlung werden die Antworten auf Kleine Anfragen im Parlamentsinformationssystem öffentlich hinterlegt. Über das RIS bzw. die OParl-Schnittstelle sind seit 2021 jedoch nur 14 Anfragen (6 Kleine, 8 Große) auffindbar; mehrere Kleine Anfragen, auf die in Fragestunden Bezug genommen wird (z. B. vom 07.06.2022, 22.06.2023 und 14.06.2024), sind dort nicht zu finden.
>
> Wir bitten den Magistrat,
> 1. Anfragen und Antworten künftig vollständig mit Eingangs- und Antwortdatum im RIS und über OParl zu veröffentlichen,
> 2. den Bestand seit 2021 nachträglich zu ergänzen,
> 3. mitzuteilen, wie viele Anfragen seit 2021 gestellt und fristgerecht beantwortet wurden.
>
> Mit freundlichen Grüßen
