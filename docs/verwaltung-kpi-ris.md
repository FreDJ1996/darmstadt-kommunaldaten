# Öffentliche RIS-Kennzahlen

Der Tab **RIS / Stavo** im GitHub-Pages-Dashboard ist über `#ris` direkt erreichbar. Er zeigt Antwortzeiten, Fristquoten und den Bearbeitungsstand der veröffentlichten Vorlagen. Die offenen Anträge und Prüfaufträge lassen sich nach Status, Typ und Suchbegriff filtern. [Dashboard öffnen](https://fredj1996.github.io/darmstadt-kommunaldaten/#ris) · [Lokale Ansicht](http://localhost:8080/site/#ris)

## Ziel und Rechtsgrundlagen

Die Kennzahlen beschreiben öffentlich im Ratsinformationssystem (RIS) erkennbare Antworten auf Anfragen sowie den dokumentierten Stand von Anträgen und Prüfaufträgen. Sie bilden keine internen Verwaltungsvorgänge ab.

Kleine Anfragen sind nach § 23 Abs. 1 GO Stavo binnen drei Wochen (21 Tagen) schriftlich zu beantworten, Große Anfragen nach § 21 Abs. 2 binnen vier Wochen (28 Tagen). Für dringliche Große Anfragen setzt die Auswertung analog 28 Tage als analytische Frist an. § 22 verweist für deren Behandlung ausdrücklich auf § 21 Abs. 3.

Nach § 19 Abs. 3 GO Stavo müssen Anträge, die in geschäftsordnungsmäßige Behandlung gegeben wurden und nach drei Monaten noch unerledigt sind, wieder auf die Tagesordnung der Stadtverordnetenversammlung gesetzt werden. § 50 Abs. 3 HGO regelt die Unterrichtungspflicht des Magistrats. Die Alterskennzahlen erlauben für sich genommen keine rechtliche Bewertung der Wiedervorlage im Einzelfall.

## Quelle, Grenzen und Datenschutz

Quelle ist die öffentliche OParl-Schnittstelle unter [`darmstadt.gremien.info/oparl`](https://darmstadt.gremien.info/oparl), insbesondere `/body/WD/paper` und `/organization/Stavo/meeting`. Abgerufen werden veröffentlichte Vorlagen und öffentliche Tagesordnungspunkte der Stadtverordnetenversammlung.

Alle über OParl abgerufenen Anfragen fließen in die Gesamtzahlen ein; für Antwortzeiten und Fristquoten zählen datierte Antworten. Im Darmstädter OParl-Bestand fehlen laufende Anfragen weitgehend. Unter `/body/WD/paper` erscheinen Vorlagen teils mehrfach auf derselben Ergebnisseite. Die Anfragen-Kennzahlen spiegeln daher nur die über OParl veröffentlichten Vorgänge wider.

Bei einer Kenntnisnahme ohne belastbares Antwortdatum verwendet `consultation_meeting` das Sitzungsdatum als Proxy für die Kenntnisnahme. Fehlt ein gültiges Sitzungsdatum, dient das Datum des Beschlussdokuments als Ersatz. Zeitstempel rechnet die Funktion `day()` vor der Datumsbestimmung in die Zeitzone `Europe/Berlin` um. Reine Kalenderdaten bleiben erhalten. Ein fehlender Nachweis belegt daher nicht, dass keine Antwort oder Behandlung stattgefunden hat.

Kontaktangaben in Titeln und Bezeichnungen werden vor der Speicherung vollständig durch `[redigiert]` ersetzt. Personenbezogene Kontaktdaten werden nicht als KPI-Merkmal ausgewertet.

## Datenmodell

- `data/ris/papers_current.json`: aktueller, bereinigter Vorlagenbestand mit Klassifikation und Antwort-/Beschlussfeldern.
- `data/ris/runs.jsonl`: append-only Laufprotokoll.
- `data/ris.sqlite`: aus den JSON-Dateien aufgebaute Tabellen `papers` und `runs` samt Suchindizes.
- `data/ris/kpi_summary.json`: exportierte Kennzahlen.

Ein vollständiger Lauf ohne Mengenlimit entfernt ausdrücklich mit `deleted: true` gekennzeichnete Vorlagen aus dem aktuellen Bestand, auch bei älterem Vorlagendatum. Bloßes Fehlen führt zu keiner Löschung. Läufe mit `--limit` tragen im Laufprotokoll `partial_limit: true` und behalten vorhandene Vorlagen bei. Ein abgebrochener Abruf schreibt keinen Snapshot. Bei Exit 3 sichert der Workflow die Diagnose als Fehlerartefakt und überspringt Aufbau, Export und Veröffentlichung.

## Kennzahlen

Der Export umfasst den gesamten gespeicherten Bestand. `since` im Laufprotokoll nennt den Beginn des Abruffensters, `last_seen_utc` an jeder Vorlage ihren letzten Beobachtungszeitpunkt. Im Export nennt `date_range` den Beginn und das Mengenlimit des jüngsten Abrufs (`last_run_since`, `last_run_limit`) sowie die älteste letzte Beobachtung einer enthaltenen Vorlage (`oldest_last_seen_utc`). Für offene Anfragen bewertet der Export die Frist zum Berliner Kalenderdatum des jüngsten Laufs. Bei datierten Antworten vergleicht er Antwort- und Vorlagendatum.

`inquiries_overview` fasst Kleine und Große Anfragen einschließlich Fallzahlen, Antwortstatus und Fristwerten zusammen; `by_year` gruppiert nach Eingangsjahr. `on_time_rate` ist der Anteil datierter Antworten innerhalb der Frist unter allen datierten Antworten. `median_answer_days` und `p90_answer_days` messen die Zeit vom Vorlagendatum bis zum erkannten Antwortdatum. Das P90 verwendet bei sortierten `n` Werten den Rang `ceil(0,9 × n)` (Rangzählung ab 1). Ohne datierte Antworten sind Dauer und Quote `null`.

`open_overdue_inquiries` listet offene, überfällige Anfragen. `motions_overview` zählt Anträge und Prüfaufträge nach erkanntem Status. `open_motions` enthält offene oder verwiesene Anträge sowie angenommene Prüfaufträge ohne verknüpften Folgebericht. `open_or_referred_gt_90d`, `open_or_referred_gt_180d` und `open_or_referred_gt_365d` zählen diese Wiedervorlage-Kandidaten nach Alter. Eindeutig zurückgezogene Anträge erhalten den Status `withdrawn` und scheiden aus diesen Zählungen aus. `open_motions` zeigt die ältesten 200 Kandidaten, sortiert nach Vorlagendatum und bei Gleichstand nach `paper_id`. `open_motions_total` und die drei Altersgruppen erfassen alle Kandidaten.

## CLI und Exit-Codes

```sh
python3 scripts/sync_ris_kpi.py --snapshot --since 2021-04-01
python3 scripts/sync_ris_kpi.py --build-db --export-kpi
python3 scripts/test_ris_kpi.py
```

| Exit-Code | Bedeutung |
| --- | --- |
| `0` | Aktion erfolgreich. |
| `1` | Unbehandelte Python-Ausnahme. |
| `2` | Fataler Fehler, ungültige Argumente, Zugriffssperre oder unvollständige Verarbeitung. |
| `3` | Snapshot wegen veränderter oder unvollständiger OParl-Abdeckung nicht vollständig; vorhandene Daten bleiben verwendbar. |
