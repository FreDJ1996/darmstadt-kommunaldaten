# `darmstadt-kommunaldaten` – Projektkontext für KI-Agenten

Dieses Repository bündelt die öffentlichen Rechtsgrundlagen, Satzungen, Statistiken, Stadtwirtschaftsberichte, Livestream-Transkripte und Skripte für die Wissenschaftsstadt Darmstadt.

## 1. Lokale Wissens- und Rechtsbasis

- **Parlamentsrecht-Referenz:** [docs/parlamentsrecht-darmstadt.md](docs/parlamentsrecht-darmstadt.md) (Fristen, Quoren bei 71 Stadtverordneten, Organabgrenzung, 9 Fachausschüsse nach § 2 Hauptsatzung).
- **Magistrat & Dezernatsverteilungsplan:** [docs/magistrat-und-dezernate.md](docs/magistrat-und-dezernate.md) & [docs/Dezernatsverteilungsplan_ab_08_07_26.pdf](docs/Dezernatsverteilungsplan_ab_08_07_26.pdf).
- **Stadtrecht & Satzungen:** [Satzungen_Darmstadt/](Satzungen_Darmstadt/) mit Gesamtverzeichnis [uebersicht.csv](Satzungen_Darmstadt/uebersicht.csv) / [uebersicht.json](Satzungen_Darmstadt/uebersicht.json) und Update-Skript [scripts/download_satzungen.py](scripts/download_satzungen.py).
- **Hessisches Landesrecht:** [Hessen_Gesetze/](Hessen_Gesetze/) (`GemO_HE_2005.pdf`, `EigBetrG_HE_1957.pdf`, `KAG_HE_2013.pdf`).
- **Stadtwirtschaft & Beteiligungen:** [Stadtwirtschaft/](Stadtwirtschaft/) (Darmstädter Beteiligungskodex 5. Fassung, Stadtwirtschaftsstrategie 2030, 27. Beteiligungsbericht 2024) sowie [Rechtsberater/](Rechtsberater/).
- **Beteiligungsberichte 2008–2024 als Daten:** [data/beteiligungsberichte/](data/beteiligungsberichte/) (Bilanz, GuV, Kennzahlen, Eigentum, Organe je Gesellschaft mit PDF-Seite). Abfrage über das MCP-Werkzeug `get_beteiligung_data` oder `scripts/search.py --beteiligung`; vor Zeitreihen [docs/beteiligungsberichte.md](docs/beteiligungsberichte.md) lesen (Definitionsbrüche, Fehler in den Berichten).
- **Livestream-Transkripte Stavo:** [Transkripte/](Transkripte/) inkl. `Transkripte/Magistrat_Extrakte/` und [scripts/sync_livestream_vtt.py](scripts/sync_livestream_vtt.py).
- **Aufbereitete Statistik:** [data/statistik/](data/statistik/) (`kennzahlen_darmstadt.md`, `metrics.json`, `datasets_catalog.json`, `pdfs/`).

## 2. Digitale Schnittstellen

- **Lokaler `darmstadt-data` MCP:** [mcp_server/server.py](mcp_server/server.py) über `data/darmstadt.db` (CLI: [scripts/search.py](scripts/search.py)).
- **mandari Insight MCP:** `https://mandari.de/insight/mcp` (`kommune: "darmstadt"`).
- **OParl-Schnittstellen:** `https://oparl.mandari.de/oparl/v1/body/f105f260-3c05-5c93-b39a-09f5dcf01a7a` und `https://darmstadt.gremien.info/oparl`.
- **Open Data & Geoportale:** `https://opendata.darmstadt.de/`, `https://geoportal.darmstadt.de/portal/`, `https://3d.darmstadt.de/`.

## 3. Arbeitsregeln

1. **Keine Zahlen, Normen oder Beschlusslagen raten:** Fristen, Quoren und Paragrafen immer über den lokalen MCP (`darmstadt-data`), [scripts/search.py](scripts/search.py), [docs/parlamentsrecht-darmstadt.md](docs/parlamentsrecht-darmstadt.md) oder direkt aus den lokalen PDFs (`pdftotext`) verifizieren.
2. **Öffentliche Quellen vorab prüfen:** Bei Sachstandsprüfungen `mandari-insight` (inkl. beantworteter Anfragen) und `Transkripte/` (`category: "transkript"`) auswerten.
3. **Verbindliche Adressierung:** In parlamentarischen Entwürfen immer den **Magistrat der Wissenschaftsstadt Darmstadt** adressieren – niemals einzelne Ämter oder geratene Dezernatsnummern.
