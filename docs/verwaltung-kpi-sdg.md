# Verwaltungs-KPI: SDG-Indikatoren & Städtevergleich (`#sdg`)

## Ziel & Kontext
Setzt den Bestandteil „SDG-Indikatoren für Kommunen“ sowie interkommunales Benchmarking aus dem Stavo-Beschluss **SV-2024/0014** (*Transparenz für Ziele der Stadt durch Leistungskennzahlen*) und der Bertelsmann-/KGSt-Studie um.

## Datenquellen
1. **Primärquelle Typ-I-Daten (zentral verfügbar):** Offizielle REST-Export-API des **Wegweiser Kommune** (Bertelsmann Stiftung, Themenbereich *Nachhaltigkeit / SDGs*, aktuell **53 Indikatoren**, Zeitraum **2006–2024**) für:
   - **Darmstadt** (`06411000`)
   - alle übrigen hessischen kreisfreien Städte (**Wiesbaden**, **Offenbach am Main**, **Kassel**, **Frankfurt am Main**)
   - Landes- und Bundesdurchschnitt (**Hessen**, **Deutschland**)
2. **Zusatzquellen für die übrigen neun Typ-I-Indikatoren.** `python3 scripts/sync_sdg_extra.py --sync` ruft die Wahlbeteiligung bei Kommunalwahlen (Nr. 96) direkt von Open Data Darmstadt ab. Damit liegen für 54 von 62 Typ-I-Indikatoren Daten vor. Für Nr. 7, 20, 46 und 65 unterstützt das Skript die Regionaldatenbank mit `REGIONALSTATISTIK_TOKEN`, für Nr. 86 den IÖR-Monitor mit `IOER_API_KEY` und einer `IOER_WFS_URL` mit Platzhalter `{key}`. Für alle neun Indikatoren haben lokale Importe in `data/sdg/imports/` Vorrang, etwa `nr_27.csv` für das UBA-Messnetz, `nr_53.csv` für INKAR und `nr_82.csv` für die BfG. Der Lauf schreibt Zeitreihen und Konnektorstatus nach `data/sdg/extra_type_i.json`.
3. **Referenzkatalog.** Die 4. Auflage (Dezember 2024) umfasst 100 Indikatoren, davon 62 Typ I und 38 Typ II. Das Dashboard weist fehlende Typ-I-Reihen mit Quellen- und Importhinweisen aus und führt die Typ-II-Indikatoren gesondert auf. [Katalog der 4. Auflage](../data/sdg/catalog_v4.json)

## Dateien & Befehle
- Synchronisation: [`scripts/sync_sdg_kpi.py`](../scripts/sync_sdg_kpi.py) (`--snapshot`, `--build-db`, `--export-kpi`, `--dry-run`)
- Offline-Tests: `python3 -m unittest scripts/test_sdg_extra.py scripts/test_sdg_catalog.py scripts/test_sdg_kpi.py`
- Artefakte: `data/sdg/raw_snapshot.json`, `data/sdg/runs.jsonl`, `data/sdg/kpi_summary.json` (SQLite `data/sdg.sqlite` lokal per `.gitignore` ausgeschlossen)
- Automation: [`.github/workflows/sdg.yml`](../.github/workflows/sdg.yml) (monatlich am 1. des Monats + manuell)
