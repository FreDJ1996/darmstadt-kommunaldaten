# `darmstadt-kommunaldaten` – Öffentliche Wissens- & Datenbasis für die Wissenschaftsstadt Darmstadt

**Kurz erklärt:** `darmstadt-kommunaldaten` bündelt öffentlich zugängliche Rechtsgrundlagen, Satzungen, Statistiken, Stadtwirtschaftsberichte und Livestream-Transkripte der Stadtverordnetenversammlung (Stavo) der Wissenschaftsstadt Darmstadt an einem Ort – inklusive lokalem Suchindex (`SQLite` + `FTS5`) und einem abhängigkeitsfreien MCP-Server für KI-Assistenten.

---

## 1. Enthaltenes Daten- und Wissensangebot

| Ordner / Datei | Inhalt |
| :--- | :--- |
| **[`Satzungen_Darmstadt/`](Satzungen_Darmstadt/)** | Vollständiges Darmstädter Stadtrecht (137 PDFs inkl. Hauptsatzung, Entschädigungssatzung, Geschäftsordnungen Stavo & Magistrat, Eigenbetriebe, Gebühren/Steuern, Beihilfebescheide Nr. 240 sowie Zweckverbands-Satzungen) samt Verzeichnis (`uebersicht.csv` / `uebersicht.json`). |
| **[`Hessen_Gesetze/`](Hessen_Gesetze/)** | Landesrechtliche Volltexte: Hessische Gemeindeordnung (`GemO_HE_2005.pdf`), Eigenbetriebsgesetz (`EigBetrG_HE_1957.pdf`) und Kommunalabgabengesetz (`KAG_HE_2013.pdf`). |
| **[`Stadtwirtschaft/`](Stadtwirtschaft/)** | Öffentliche Berichte & Kodizes: **27. Beteiligungsbericht 2024** (`MV 2025/0263`, 577 S. + Organigramm), **Darmstädter Beteiligungskodex** (5. Fassung), **Stadtwirtschaftsstrategie 2030** und Vorlagen. |
| **[`data/beteiligungsberichte/`](data/beteiligungsberichte/)** | Alle **17 Beteiligungsberichte 2008–2024** der HEAG als Tabellen und Text: Bilanz, GuV, Kennzahlen, Eigentum und Organe je Gesellschaft mit Seitenangabe. Aufbau, Abfragen und Grenzen: [`docs/beteiligungsberichte.md`](docs/beteiligungsberichte.md). |
| **[`data/statistik/`](data/statistik/)** | Aufbereitetes Nachschlagewerk [`kennzahlen_darmstadt.md`](data/statistik/kennzahlen_darmstadt.md), **82 verifizierte Kennzahlen** (`metrics.json`), laufend aktualisierter Katalog der Datensätze und Publikationen (`datasets_catalog.json` inkl. `opendata.darmstadt.de`) sowie lokale Statistik-PDFs (`data/statistik/pdfs/`). |
| **[Haushaltsdaten](data/statistik/haushalt/)** | Sechs IKVS-Tabellen zum Doppelhaushalt 2025/2026 sowie eine [Übersicht der Haushaltsbeschlüsse, Finanzcontrolling-Berichte und Jahresabschlüsse](data/berichte/haushalt/haushaltsbeschluesse_uebersicht.md). |
| **[`Transkripte/`](Transkripte/)** | Bereinigte Livestream-Transkripte öffentlicher Stavo-Sitzungen mit `[Magistrat: ...]`-Tags und Auszügen in [`Transkripte/Magistrat_Extrakte/`](Transkripte/Magistrat_Extrakte/) (extrahiert via [`scripts/sync_livestream_vtt.py`](scripts/sync_livestream_vtt.py)). |
| **[`Rechtsberater/`](Rechtsberater/)** | Juristisches Kompendium [`stadtwirtschaft-und-beteiligungen-hessen.md`](Rechtsberater/stadtwirtschaft-und-beteiligungen-hessen.md) sowie 21 kuratierte deutsche Rechts-Skills (Dual-License Apache-2.0 / MIT). |
| **[`docs/`](docs/)** | Nachschlagewerke: [`parlamentsrecht-darmstadt.md`](docs/parlamentsrecht-darmstadt.md), [`magistrat-und-dezernate.md`](docs/magistrat-und-dezernate.md), [`Dezernatsverteilungsplan_ab_08_07_26.pdf`](docs/Dezernatsverteilungsplan_ab_08_07_26.pdf) und [`implementierungsplan-daten-mcp.md`](docs/implementierungsplan-daten-mcp.md). |
| **`mcp_server/` & `scripts/`** | Lokaler MCP-Server ([`mcp_server/server.py`](mcp_server/server.py)), Indexer ([`scripts/build_index.py`](scripts/build_index.py)), Sync-Skripte (`download_satzungen.py`, `sync_statistik.py`, `sync_presse.py`, `sync_livestream_vtt.py`, `sync_beteiligungsberichte.py`) und CLI-Suche ([`scripts/search.py`](scripts/search.py)). |

---

## 2. Setup & Nutzung

Voraussetzungen: `python3` (mit SQLite FTS5), `PyYAML`, `BeautifulSoup4`/`lxml`, `requests` und `pdftotext` (`poppler-utils`).

```bash
python3 scripts/sync_presse.py          # optional: lädt aktuelle Pressemitteilungen lokal
python3 scripts/build_index.py          # baut data/darmstadt.db
python3 scripts/test_mcp.py             # prüft den lokalen MCP-Server
python3 scripts/search.py "Hauptsatzung"
```

### Integration als MCP-Server
In [`.mcp.json`](.mcp.json) sind drei MCP-Server vorkonfiguriert:
1. **`darmstadt-data`** (lokal, [`mcp_server/server.py`](mcp_server/server.py)): Durchsucht `data/darmstadt.db` (`search_knowledge`, `get_document_section`, `get_stat_summary`, `search_datasets`, `list_sources`, `reindex_knowledge`).
2. **`mandari-insight`** (`https://mandari.de/insight/mcp`): Live-Volltextsuche über öffentliche Darmstädter Ratsinformationen (`kommune: "darmstadt"`).
3. **`global-law`** (`https://global-law.lexifina.com/mcp`): Bundesgesetze und Bundesgerichts-Rechtsprechung.

### Nutzung mit eigenem privaten Overlay-Repository
Dieses Repository kann als öffentliche Datenbasis für ein separates privates Arbeits- oder Fraktions-Repository dienen. Über `include:` in der eigenen `sources.yaml` (z. B. `include: ["../darmstadt-kommunaldaten/sources.yaml"]`) sowie `--db` / `--config` am MCP-Server werden öffentliche und eigene Dokumente in einer gemeinsamen lokalen SQLite-Datenbank zusammengeführt, ohne Dateien zu duplizieren.

---

## 3. Regelmäßige Aktualisierung

Der [GitHub-Actions-Workflow](.github/workflows/kommunaldaten.yml) prüft täglich um 04:17 UTC das Livestream-Archiv und die aktuelle Sitzungsseite. Für neue Aufzeichnungen mit Untertiteln erzeugt er Transkripte und gegebenenfalls Magistratsauszüge. Montags um 05:47 UTC aktualisiert er die beiden Statistikkataloge und lädt neu verlinkte Kern-PDFs. Die Kennzahlen in `metrics.json`, das Kennzahlenblatt und die Haushaltsauszüge werden redaktionell gepflegt.

Der Zeitplan läuft auf dem Standardbranch, sobald der Workflow dort liegt und GitHub Actions Schreibzugriff auf diesen Branch hat. Unter **Actions → Öffentliche Kommunaldaten aktualisieren → Run workflow** lässt sich jede Quelle einzeln starten. Erfolgreiche Läufe committen Datenänderungen direkt. Fehler sind im jeweiligen Lauf sichtbar.

## 4. Lizenzen & Rechtliche Hinweise
- **Code & Skripte (`mcp_server/`, `scripts/`):** Open Source (MIT).
- **Rechtsberater-Skills (`Rechtsberater/skills/`):** Dual-License Apache-2.0 / MIT (siehe `Rechtsberater/LICENSE*`).
- **Amtliche Werke & Open Data:** Gesetzestexte, Satzungen und amtliche Verlautbarungen sind gemäß § 5 UrhG gemeinfrei bzw. unterliegen den jeweiligen Open-Data-Nutzungsbedingungen der Wissenschaftsstadt Darmstadt (`opendata.darmstadt.de`).

## 5. Historische Haushaltsanalyse

Mit `python3 scripts/haushalt.py --build` entsteht die lokale Haushaltsdatenbank. `python3 scripts/haushalt.py --kennzahl 'Ordentliches Ergebnis' --stand Ist` zeigt Abschlusswerte mit Quellen. Die [Anleitung zur Haushaltsanalyse](docs/haushaltsanalyse.md) erläutert Datenabdeckung, Kennzahlen, den Kita-Vergleich und den Vorschlag für ein öffentliches Dashboard.
