# Öffentliche Presseportal-Kennzahlen

## Ziel und Einordnung

Die Auswertung beschreibt die öffentliche Sichtbarkeit des Oberbürgermeisters (OB) im Verhältnis zu den übrigen hauptamtlichen Dezernent:innen im offiziellen [Presseportal der Wissenschaftsstadt Darmstadt](https://www.darmstadt.de/presseportal/pressemitteilungen). Sie zählt redaktionell veröffentlichte Mitteilungen, nicht interne Arbeit, politische Bedeutung oder persönliche Medienpräsenz außerhalb dieses Portals. Die Zahlen sind deshalb ein beobachtbarer Ausschnitt und keine Bewertung der Amtsführung.

## Personenregister und Erkennung

Das Register umfasst die sechs hauptamtlichen Mitglieder ab 08.07.2026: Hanno Benz, Barbara Akdeniz, André Schellenberg, Michael Kolmer, Holger Klötzner und Paul Georg Wandrey. Jochen Partsch ist als OB a. D. für historische Treffer enthalten. Rollen, Parteien und Zuständigkeiten folgen dem [Dezernatsverteilungsplan ab 08.07.2026](magistrat-und-dezernate.md).

Treffer werden mit begrenzten Vollnamen- und Titel-Surname-Regeln erkannt. So gelten etwa „OB Hanno Benz“, „Oberbürgermeister Benz“ und „Stadtkämmerer Schellenberg“ als Treffer. Wortgrenzen und die vollständige Namensform schützen vor sachfremden Treffern wie „Mercedes-Benz“, „Carl-Benz-Straße“ oder „Yücel Akdeniz“. Die regelbasierte Zitaterkennung ordnet direkte Rede nur zu, wenn ein registrierter Sprecher unmittelbar vor oder nach dem Zitat genannt wird; ein bloßer Namenshinweis im Artikel zählt nicht als Zitat.

## Archiv und inkrementeller Backfill

Das Archiv umfasst ungefähr 810 Übersichtsseiten ab Dezember 2021 beziehungsweise rund 610 Seiten ab 2023. Ein Lauf überspringt bereits gespeicherte Slugs, liest Seiten bis zum Datums-Cutoff `--since` und kann mit `--max-articles` begrenzt werden. `--full` lädt bekannte Artikel erneut und aktualisiert ihre Erkennung. Der Snapshot wird sortiert nach Datum und Slug geschrieben. Ein Lauf mit Mengenlimit oder begrenztem Zeitraum ist ein inkrementeller Bestand; die Kennzahlen beschreiben die gespeicherten Artikel.

## Datenmodell

- `data/presse_kpi/articles_current.json`: aktueller Artikelbestand mit Datum, Titel, URL und Treffermerkmalen, ohne Volltexte.
- `data/presse_kpi/runs.jsonl`: append-only Protokoll mit Abruffenster, Seitenzahl, Limit und Laufzeit.
- `data/presse_kpi.sqlite`: relationale Tabellen für Artikel, Treffer und Läufe.
- `data/presse_kpi/kpi_summary.json`: exportierte Gesamt- und Zeitreihenkennzahlen.

## KPI-Definitionen

`overview` zählt Artikel insgesamt, Artikel mit mindestens einem Treffer, Artikel mit OB- beziehungsweise Nicht-OB-Treffer, Artikel mit beiden Gruppen und exklusive Artikel je Gruppe. Die Anteile setzen OB-Artikel ins Verhältnis zu allen Artikeln beziehungsweise zu Artikeln mit mindestens einem Dezernenten-Treffer.

`by_person` enthält pro Person `articles_mentioned`, `articles_in_title` (Titel oder Teaser), `articles_quoted` (mindestens ein zugeordnetes direktes Zitat), `total_mentions` (alle erkannten Namensvorkommen) und `exclusive_articles` (Artikel, in denen nur diese eine registrierte Person vorkommt). Dazu kommen Anteile an allen Artikeln und an Artikeln mit Dezernenten-Treffer.

`by_year` und `by_month` gruppieren Artikelzahlen, OB-/Nicht-OB-Präsenz, Anteile und Treffer pro Person nach Veröffentlichungsdatum. `date_range` weist frühestes und spätestes Artikeldatum sowie den lokalen Zeitpunkt des jüngsten Laufs aus. Leere Daten liefern Nullwerte und leere Gruppen.

## CLI und Exit-Codes

```sh
python3 scripts/test_presse_kpi.py
python3 scripts/sync_presse_kpi.py --snapshot --since 2023-01-01 --max-articles 250
python3 scripts/sync_presse_kpi.py --snapshot --since 2021-12-01 --full
python3 scripts/sync_presse_kpi.py --build-db --export-kpi
```

| Code | Bedeutung |
| --- | --- |
| `0` | Abruf, Datenbankaufbau oder Export erfolgreich. |
| `1` | Unbehandelte Python-Ausnahme. |
| `2` | Ungültige Argumente, Zugriffssperre oder Eingabefehler. |
| `3` | Snapshot unvollständig; vorherige Dateien bleiben erhalten und dürfen nicht als aktualisierte Kennzahlen veröffentlicht werden. |
