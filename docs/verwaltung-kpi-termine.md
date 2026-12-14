# Öffentliche Terminvorschläge der Verwaltung

## Ziel und Einordnung

Baustein für ein kommunales KPI-Dashboard und die Stavo-Kontrolle: Die Messreihe macht öffentlich sichtbare Wartezeiten und ausdrücklich ausgebuchte Angebote nachvollziehbar. Sie ersetzt weder eine vollständige Kalenderauskunft noch eine Aussage über interne Kapazitäten.

## Portale und Datenmodell

Entdeckt werden Angebote über `digitales-rathaus.darmstadt.de/online-dienste` und TEVIS unter `tevis.ekom21.de/stdar/`. Der Traukalender liegt unter `standesamt.darmstadt.de`; dort endet der Abruf an der Schranke zur Eingabe von Personendaten. Es werden keine personenbezogenen Angaben übermittelt.

- `data/termine/services.json`: entdeckte Dienste, Ämter, Portale und Standorte.
- `data/termine/snapshots.jsonl`: append-only Einzelmessungen mit Status und Zeitstempeln.
- `data/termine.sqlite`: lokal aufgebaute Tabellen `services`, `runs` und `snapshots` samt Suchindizes; nicht für den Workflow-Commit vorgesehen.
- `data/termine/kpi_summary.json`: exportierte Gesamt-, Amts-, Dienst- und Stundenkennzahlen.

## Kennzahlen und Grenzen

„Tage bis zum nächsten Termin“ ist die Differenz zwischen lokalem Messtag (Europe/Berlin) und frühestem gemeldetem Datum. Median und P90 berücksichtigen nur Messungen mit Status `ok` und bekannter Wartezeit. Für P90 werden die `n` Wartezeiten aufsteigend sortiert. Der Wert am Rang `ceil(0,9 × n)` zählt, beginnend mit Rang 1. Bei leerer Stichprobe sind Median und P90 `null`.

Die folgenden Statuswerte beschreiben die öffentliche Vorschau.

- `ok` bedeutet, dass mindestens ein Termindatum vorliegt. Das Standortfeld nennt alle Standorte mit dem frühesten Datum.
- `no_slots` setzt eine ausdrückliche, sichtbare Ausbuchungsmeldung im Ergebnisbereich voraus.
- `error` steht für einen Abruffehler oder eine unvollständige oder unerwartete Antwort, etwa einen Standort ohne Termindatum und ohne Ausbuchungsmeldung.
- `blocked` kennzeichnet eine Zugangssperre oder die Personendaten-Schranke. CAPTCHA, HTTP 429 und Anmeldesperren beenden den Lauf. Die bekannte Personendaten-Schranke im Traukalender beendet nur die Messung dieses Dienstes.
- `unmeasured` erscheint im Export für aktuelle Katalogdienste ohne Messung. Ihre Messanzahl ist 0, ihre Termindaten, Wartezeiten und Quoten sind `null`.

`by_service` enthält die Dienste im aktuellen Katalog. Die Felder `latest_*` verwenden je aktuellem Dienst die letzte Beobachtung und die heutige Amtszuordnung. Historische Statuszahlen, Messanzahlen, `all_ok_*` und Stundenprofile berücksichtigen auch ausgeschiedene Dienste. Historische Amtskennzahlen beziehen sich auf das zum Messzeitpunkt protokollierte Amt. Die 0-Termine-Quote ist `no_slots / (ok + no_slots)` über die jeweiligen Beobachtungen. Bei leerem Nenner ist sie `null`. Das Stundenprofil umfasst alle 24 Berliner Ortsstunden. Die Datumsgrenzen sind die früheste und späteste UTC-Messung, jeweils in Berliner Ortszeit dargestellt.

`slots_next_7d`, `slots_next_14d` und `slots_next_30d` geben pro Dienst die gemeldete Anzahl freier Termine im jeweiligen Zeitfenster der letzten Beobachtung wieder. `0` bedeutet eine bekannte Anzahl von null, eine positive ganze Zahl die bekannte Anzahl freier Termine. Bei unbekannter Anzahl steht `null`. Die TEVIS-Vorschau liefert nur den ersten Vorschlag je Standort. Daraus lässt sich keine Slot-Anzahl für ein Zeitfenster ableiten.

## CLI

```sh
python3 scripts/sync_termine.py --discover
python3 scripts/sync_termine.py --snapshot
python3 scripts/sync_termine.py --snapshot --services tevis-106-2211 --dry-run
python3 scripts/sync_termine.py --build-db
python3 scripts/sync_termine.py --export-kpi
python3 scripts/test_termine.py
```

`--discover` aktualisiert den Dienstekatalog. `--snapshot` hängt Messungen an. `--build-db` und `--export-kpi` benötigen den aktuellen Katalog in `data/termine/services.json`. Beide arbeiten offline. Jeder Export baut SQLite aus Katalog und JSONL neu auf. Fehlt die JSONL-Datei, enthält der Export eine leere Messreihe. `--services` begrenzt die Messung auf die ausgewählten Katalogdienste. `--dry-run` gibt die Daten auf stdout aus.

| Exit-Code | Bedeutung |
| --- | --- |
| 0 | Aktion erfolgreich. Ein abgeschlossener Snapshot enthält ausschließlich `ok`, `no_slots` oder reguläre `blocked`-Beobachtungen. |
| 1 | Unbehandelte Python-Ausnahme. |
| 2 | Behandelter fataler Fehler, ungültige Argumente oder Abbruch des gesamten Laufs an einer Zugangssperre. |
| 3 | Snapshot abgeschlossen, mindestens ein Dienst mit Status `error`. |
