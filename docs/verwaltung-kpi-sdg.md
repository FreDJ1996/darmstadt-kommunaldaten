# Verwaltungs-KPI: SDG-Indikatoren & Städtevergleich (`#sdg`)

## Ziel & Kontext
Setzt den Bestandteil „SDG-Indikatoren für Kommunen“ sowie interkommunales Benchmarking aus dem Stavo-Beschluss **SV-2024/0014** (*Transparenz für Ziele der Stadt durch Leistungskennzahlen*) und der Bertelsmann-/KGSt-Studie um.

## Datenquellen
1. **Primärquelle Typ-I-Daten (zentral verfügbar):** Offizielle REST-Export-API des **Wegweiser Kommune** (Bertelsmann Stiftung, Themenbereich *Nachhaltigkeit / SDGs*, aktuell **53 Indikatoren**, Zeitraum **2006–2024**) für:
   - **Darmstadt** (`06411000`)
   - alle übrigen hessischen kreisfreien Städte (**Wiesbaden**, **Offenbach am Main**, **Kassel**, **Frankfurt am Main**)
   - Landes- und Bundesdurchschnitt (**Hessen**, **Deutschland**)
2. **Referenzkatalog & Typ-II-Lücken:** Lokale Arbeitsunterlagen unter `SDG/` (`Datenerhebung_Kurzfassung.xlsx`, `Indikatorenauswahl_Kurzfassung_mit_Zielbeschreibungen.xlsx`, `MNK_Datenbericht_SDG.pdf`). Nicht zentral verfügbare **Typ-II-Indikatoren** (z. B. Modal Split, lokale CO₂-Bilanz, Bürgerzufriedenheit, OZG-Nutzungsquote) werden transparent als Lücken ausgewiesen und in die Open-Data-/Kleine-Anfragen-Pipeline überführt.

## Dateien & Befehle
- Synchronisation: [`scripts/sync_sdg_kpi.py`](../scripts/sync_sdg_kpi.py) (`--snapshot`, `--build-db`, `--export-kpi`, `--dry-run`)
- Offline-Tests: [`scripts/test_sdg_kpi.py`](../scripts/test_sdg_kpi.py)
- Artefakte: `data/sdg/raw_snapshot.json`, `data/sdg/runs.jsonl`, `data/sdg/kpi_summary.json` (SQLite `data/sdg.sqlite` lokal per `.gitignore` ausgeschlossen)
- Automation: [`.github/workflows/sdg.yml`](../.github/workflows/sdg.yml) (monatlich am 1. des Monats + manuell)
