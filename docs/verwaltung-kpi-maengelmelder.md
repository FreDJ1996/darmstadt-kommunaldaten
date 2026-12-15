# Öffentlicher Mängelmelder

## Ziel und Einordnung

Der Mängelmelder ist ein Verwaltungs-KPI-Baustein für das öffentliche Mängelmanagement in Darmstadt. Er bildet sichtbare Meldungsstände und Bearbeitungszeiten ab; daraus folgt keine Aussage über interne Ursachen oder nicht veröffentlichte Vorgänge.

## Quelle, Datenschutz und Status

Gelesen werden `da-bei.darmstadt.de/bms`, `/bms/list.ajax` und für ausgewählte Meldungen `/bms/<ID>`. Es erfolgen ausschließlich Leseabrufe. Die Datenübernahme folgt dem Prinzip der Datenminimierung: keine Melderdaten oder Freitexte, sondern öffentliche Kategorien, Status, Zeitstempel und Koordinaten; ein Stadtteil wird aus der öffentlichen Ortsangabe abgeleitet.

| Portalstatus | KPI-Status |
| --- | --- |
| `Ungeprüft` | `open` |
| `in Bearbeitung` | `in_progress` |
| `Gelöst` | `resolved` |
| `Abgelehnt` | `rejected` |
| `Ungelöst Abgeschlossen` | `other` |

Die Übernahme prüft Kategorien und Status gegen feste Listen. Neue Portalrubriken müssen vor der ersten Übernahme in `CATEGORIES` ergänzt werden.

## Datenmodell und Abruf

- `reports_current.json`: letzter bekannter Meldungsstand je Kennung, einschließlich Erst- und Letztsichtbarkeit und der aus der öffentlichen Historie abgeleiteten Zeitpunkte. `created_at` stammt vom Erstellungseintrag, `updated_at` vom jüngsten Historieneintrag und `closed_at` vom Beginn des aktuellen Abschlussstatus. Die Zeitpunkte liegen lokal und in UTC vor, soweit eindeutig bestimmbar. Bis zum Detailabruf liefert die Liste für die Erstellung nur ein lokales Datum.
- `status_events.jsonl`: append-only Ereignisse `discovered` und `status_changed`.
- `runs.jsonl`: Laufzeitpunkt, Abrufumfang und Fehlerzahlen.
- `data/maengelmelder.sqlite`: aus den JSON-Dateien neu aufgebaute Tabellen und Suchindizes.
- `kpi_summary.json`: exportierte Gesamt- und Gruppierungskennzahlen.

`--details changed` ruft Details bei neuen oder statusveränderten Meldungen ab und nutzt unveränderte, bereits detaillierte Cacheeinträge wieder. Ein aufgeschobener Detailabruf nach einem Statuswechsel behält im nächsten Lauf Vorrang vor dem historischen Rückstand. Bei unverändertem Status bleiben bereits geprüfte Detaildaten auch ohne erneuten Abruf erhalten. Eine fehlende oder leere Detailhistorie wird beim nächsten Detailabruf erneut geprüft. Historische Meldungen ohne Details werden schrittweise nachgezogen, sobald Budget übrig ist. `--details all` aktualisiert alle Details, `--details none` nutzt ausschließlich Listenkacheln. `--max-details` begrenzt Detailabrufe je Lauf; `0` bedeutet unbegrenzt.

Jede gesichtete Meldung erhält `in_portal=true`. Nur ein vollständiger, unbegrenzter Lauf ohne Fehler setzt bei fehlenden Kennungen `in_portal=false`. Bei begrenzten Läufen oder Detailfehlern behalten ungesehene Meldungen ihren bisherigen Wert. Ältere Daten ohne dieses Feld gelten als zuletzt sichtbar. Archivierte Meldungen behalten ihren letzten Status und ihre Detaildaten. Eine erneut sichtbare Kennung gehört wieder zum Portalbestand.

## Kennzahlen

`resolution_rate` ist der Anteil `resolved` an allen Meldungen der jeweiligen Gruppe. `resolution_sample_count` zählt gelöste Meldungen mit auswertbaren Erstellungs- und Abschlusszeitpunkten. Median und P90 der Lösungsdauer werden in Tagen berechnet; P90 ist bei aufsteigend sortierten `n` Werten der Rang `ceil(0,9 × n)` (Rangzählung ab 1). Ohne Stichprobe sind Dauerwerte `null`.

`open_gt_30d`, `open_gt_90d` und `open_gt_180d` zählen offene bzw. in Bearbeitung befindliche Meldungen, deren Meldedatum mehr als 30, 90 bzw. 180 Tage vor dem letzten Lauf liegt. `by_category`, `by_month` und `by_district` gruppieren nach öffentlicher Kategorie, Erstellungs- bzw. Abschlussmonat und Stadtteil. Die Altersgrenzen beziehen sich auf das Berliner Kalenderdatum von `date_range.last_run_local` und zählen nur Meldungen, die zuletzt als im Portal sichtbar geführt wurden (`in_portal=true`). Dasselbe Sichtbarkeitskriterium gilt für `by_month[*].open_still_count`. Die 180-Tage-Grenze erscheint ausschließlich in `overview`. Stadtteilgruppen enthalten Fallzahlen, Lösungsquote und die beiden kürzeren Altersgrenzen. Dauerkennzahlen stehen in `overview` und `by_category`. Unbekannte Stadtteile erscheinen als `Unbekannt`.

`overview.archived_count` zählt archivierte Kennungen. Die Statuszahlen und Lösungsquoten berücksichtigen den gesamten gespeicherten Bestand einschließlich Archiv. `overview.resolved_count` zählt alle zuletzt als gelöst geführten Meldungen. In `by_month[*].resolved_count` geht eine Meldung erst ein, wenn ihr lokaler Abschlussmonat bekannt ist. Der schrittweise Detailabruf kann diese Monatswerte nachträglich ergänzen. Die Summe der monatlich zugeordneten Fälle plus `overview.resolved_undated_count` ergibt die Gesamtzahl gelöster Meldungen.

## Web-Dashboard

Der zweite Tab des GitHub-Pages-Dashboards in `site/` zeigt die Mängelmelder-KPIs mit Monatsverlauf, Stadtteilvergleich und durchsuchbarer Kategorien-Tabelle. Der Link mit `#maengelmelder` öffnet den Tab direkt. [GitHub Pages](https://fredj1996.github.io/darmstadt-kommunaldaten/#maengelmelder) · [Lokale Ansicht](http://localhost:8080/site/#maengelmelder)

## CLI und Exit-Codes

```sh
python3 scripts/sync_maengelmelder.py --snapshot --details changed --max-details 200
python3 scripts/sync_maengelmelder.py --snapshot --details none
python3 scripts/sync_maengelmelder.py --build-db --export-kpi
python3 scripts/test_maengelmelder.py
```

| Exit-Code | Bedeutung |
| --- | --- |
| 0 | Aktion erfolgreich. |
| 1 | Unbehandelte Python-Ausnahme. |
| 2 | Fataler Fehler, etwa unvollständige Listenabdeckung nach einmaligem Neustart, ungültige Argumente oder Zugangssperre. |
| 3 | Snapshot abgeschlossen, aber mindestens ein einzelner Detailabruf ist fehlgeschlagen. |
