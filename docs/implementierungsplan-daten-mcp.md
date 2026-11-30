# Implementierungsplan: Zentraler „Volt Darmstadt Stavo MCP“ (`volt-stavo`) & lokale Wissensbasis

Status: **Phase 1 & Phase 2 umgesetzt und End-to-End getestet** *(Stand: 17.11.2026)*  
Ziel: Bereitstellung eines zentralen, lokal laufenden **MCP-Servers (`volt-stavo`)** für die parlamentarische Arbeit der Volt-Fraktion Darmstadt, der alle **lokalen, kommunal- und fraktionsspezifischen Datenpunkte** in einem erweiterbaren Volltext- und Strukturdaten-Index (`data/darmstadt.db`, SQLite + FTS5) bündelt – sodass neue Dokumente einfach per Ordner-Ablage (`Wissensbasis/`) oder `sources.yaml` hinzugefügt werden können.

---

## 1. Gesamtbild: Zusammenspiel der drei MCP-Säulen

Der lokale **`volt-stavo`-MCP** ergänzt die beiden in [`.mcp.json`](file:///home/fredi/Documents/volt-darmstadt-stavo/.mcp.json) und `/home/fredi/.gemini/antigravity/mcp_config.json` eingebundenen Remote-MCP-Server:

| MCP-Server | Aufgabe & Datenbestand | Betrieb | Status |
| :--- | :--- | :--- | :--- |
| **`mandari-insight`** | **Live-RIS Darmstadt:** Öffentliche Vorlagen, Anträge, Anfragen, Sitzungen, Gremien, Personen und Dokumente aus `mandari` | Extern (HTTP MCP) | **Aktiv** |
| **`global-law`** | **Bundesrecht & Rechtsprechung:** AktG, GmbHG, BGB, GWB, SGB VIII usw. sowie BGH/BVerwG-Urteile | Extern (HTTP MCP) | **Aktiv** |
| **`volt-stavo`** | **Alles Lokale & Fraktionsspezifische:** Kommunalwahlprogramm 2026, 137 Darmstädter Satzungen, HGO/EigBGes/KAG, Stadtwirtschaft & 27. Beteiligungsbericht, Rechtsberater-Skills, Fraktionsanfragen/Doku, Statistik-Kennzahlen (2025/2026), Open-Data-/Statistik-Kataloge | Lokal (`stdio`, Python-3-Stdlib + SQLite FTS5 auf `data/darmstadt.db`) | **Aktiv & getestet** |

### Warum diese Architektur ideal für eine wachsende Wissensbasis ist
1. **Keine Token-Explosion:** Das [`Volt_Darmstadt_Kommunalwahlprogramm_2026.md`](file:///home/fredi/Documents/volt-darmstadt-stavo/Programm/Volt_Darmstadt_Kommunalwahlprogramm_2026.md) (1.403 Zeilen), der 27. Beteiligungsbericht (577 Seiten), die 137 Satzungs-PDFs und die 17 Statistik-PDFs müssen nicht in den Prompt geladen werden. `volt-stavo` liefert gezielt BM25-relevante Chunks, Maßnahmenpakete und Seitenzahlen in Millisekunden.
2. **Plug-and-Play für neue Dateien:** Durch [`sources.yaml`](file:///home/fredi/Documents/volt-darmstadt-stavo/sources.yaml) und den offenen Sammelordner [`Wissensbasis/`](file:///home/fredi/Documents/volt-darmstadt-stavo/Wissensbasis/README.md) genügt das Ablegen neuer `.md`-, `.pdf`-, `.csv`-, `.json`- oder `.txt`-Dateien + Aufruf von `reindex_knowledge` (bzw. `python3 scripts/build_index.py`).
3. **Abhängigkeitsfreier MCP-Server:** `mcp_server/server.py` ist komplett in der Python-3-Standardbibliothek + `sqlite3` (FTS5) implementiert (unterstützt automatisch sowohl Newline-delimited JSON-RPC als auch `Content-Length`-Framing) und benötigt kein Virtualenv.
4. **Kein redundanter OParl-Vollspiegel nötig:** Öffentliche RIS-Vorlagen kommen live über `mandari-insight`.

---

## 2. Aktueller Bestand in `data/darmstadt.db` (verifiziert nach Erst-Build)

Stand nach `python3 scripts/build_index.py --force`:
- **201 indexierte Dokumente**, **2.306 Volltext-Chunks** (`document_chunks_fts`), **119 strukturierte Wahlprogramm-Blöcke** (`program_items_fts`), **82 verifizierte Statistik-Kennzahlen** (`stat_metrics`) und **161 Katalogeinträge** (`datasets_fts`).
- **0 Dokumente aus `Magistratsvorlagen/`:** Vertrauliche Magistratsunterlagen werden über `exclude` in `sources.yaml` strikt ausgeschlossen (§ 18 Nr. 12 GO-Mag).

| Kategorie | Dokumente | Chunks | Inhalt |
| :--- | :---: | :---: | :--- |
| `programm` | 1 | 120 | Kommunalwahlprogramm 2026 (`119 program_items`: 4 Kapitel, 14 Unterkapitel, 67 Maßnahmenpakete, 14× Ausgangslage, 14× Vision 2036, 14× Best-Practices, 9× Wirkung & KPIs, 1× Unsere Projekte) |
| `satzung` | 137 | 686 | Alle 137 Darmstädter Satzungen & Beihilfebescheide (angereichert über `Satzungen_Darmstadt/uebersicht.json`; inkl. 20 Bild-Scans mit Hinweis-Chunk) |
| `landesrecht` | 3 | 110 | `GemO_HE_2005.pdf` (HGO), `EigBetrG_HE_1957.pdf`, `KAG_HE_2013.pdf` |
| `stadtwirtschaft` | 14 | 746 | 27. Beteiligungsbericht 2024 (`MV 2025/0263`), Beteiligungskodex, Stadtwirtschaftsstrategie 2030, Klinikum Holding (`MV 2025/0325`), ENTEGA NATURpur AG, HEAG-PDFs inkl. Transkript `HEAG_Satzung_und_GOs_Transkript.md` |
| `rechtsberater` | 22 | 334 | Kompendium `stadtwirtschaft-und-beteiligungen-hessen.md` + 21 Fach-Skills |
| `fraktion` | 1 | 6 | `VoltAnfragen/2026-11-16_Grosse-Anfrage_Nachbesetzung-Aufsichtsraete-ENTEGA-NATURpur-AG.md` |
| `doku` | 3 | 49 | `parlamentsrecht-darmstadt.md`, `onboarding-magistrat-stadtwirtschaft.md`, `implementierungsplan-daten-mcp.md` |
| `statistik` | 19 | 242 | 17 aktuelle Statistik-PDFs (`Dadabla-10-2026.pdf`, `Statistik aktuell` 2025/2026, `Zahlen in Kürze`, `Sozialatlas 2025`, `Bevölkerungsprognose 2035` etc.) + `kennzahlen_darmstadt.md` + `metrics.json` (82 Kennzahlen über 12 Themenfelder) + `datasets_catalog.json` (161 Datensätze, davon 44 unter `opendata_darmstadt` / 117 unter `statistik_darmstadt`) |
| `wissensbasis` | 1 | 4 | `Wissensbasis/README.md` (Sammelordner für neue Einzeldateien) |
| `bericht` | 0 | 0 | Reserviert für `data/berichte/` (externe städtische Fachberichte in Phase 3) |

---

## 3. Repository-Struktur (Ist-Zustand)

```text
volt-darmstadt-stavo/
├── .mcp.json                        # Bindet global-law, mandari-insight und volt-stavo ein
├── AGENTS.md                        # Repo-Gedächtnis & Arbeitsregeln
├── sources.yaml                     # Deklarative Quellen- & Ausschlussliste
├── scripts/
│   ├── build_index.py               # Inkrementeller Indexer (SHA-256-Cache, Wahlprogramm- & PDF-Parser + Seiten-Fallback)
│   ├── sync_statistik.py            # Crawler/Extractor für Statistik-Portal & opendata.darmstadt.de
│   ├── search.py                    # CLI-Suchwerkzeug für Kommandozeile & Skripte
│   └── test_mcp.py                  # Automatisierte 12-Schritte-MCP-Testsuite über stdio
├── mcp_server/
│   └── server.py                    # Abhängigkeitsfreier lokaler MCP-Server "volt-stavo" (stdio)
├── data/
│   ├── darmstadt.db                 # SQLite-Datenbank (Metadaten + FTS5-Volltext + Kennzahlen + Kataloge)
│   ├── statistik/                   # katalog.json, datasets_catalog.json, metrics.json, kennzahlen_darmstadt.md, pdfs/ (17 PDFs)
│   └── berichte/                    # Platzhalter für künftige externe Fachberichte (Phase 3)
└── Wissensbasis/                    # Offener Sammelordner für künftige Einzeldateien + README.md
```

---

## 4. Phasen-Status & verbleibende Ausbaustufen

### Phase 1: Universeller Dokumenten-Indexer & `volt-stavo` MCP (`ABGESCHLOSSEN`)
- [x] `sources.yaml` mit 10 Kategorien, Metadaten-Anreicherung, Scan-Transkript-Verweisen und striktem Ausschluss von `Magistratsvorlagen/**`.
- [x] `scripts/build_index.py` mit inkrementellem SHA-256-Caching (~0,25 s bei unverändertem Bestand), Wahlprogramm-Spezialparser, Markdown-/CSV-/JSON-/TXT-Chunking und PDF-Seiten-Extractor inkl. automatischem Seiten-Fallback bei komplexen Kartenseiten (z. B. `662_Einstellplatzsatzung.pdf` S. 11–12).
- [x] `mcp_server/server.py` (7 MCP-Tools + 3 MCP-Resources), `scripts/search.py` und 12/12 bestandene E2E-Tests über `scripts/test_mcp.py` auf `data/darmstadt.db`.
- [x] `volt-stavo` in `.mcp.json` und `/home/fredi/.gemini/antigravity/mcp_config.json` eingetragen.

### Phase 2: Statistik-Portal, Kennzahlen & Open-Data-Katalog (`ABGESCHLOSSEN`)
- [x] `scripts/sync_statistik.py` parst `data/snapshots/darmstadt_statistik.html`, ruft die Statistik-Unterseiten auf `darmstadt.de/standort/statistik/*` sowie die DKAN-Datensatzsuche auf `opendata.darmstadt.de` (41 Datensätze, mit Fallback) ab.
- [x] 17 aktuelle Kern-PDFs unter `data/statistik/pdfs/` lokal gesichert.
- [x] 82 verifizierte Kennzahlen über 12 Themenfelder (`metrics.json` & `kennzahlen_darmstadt.md`) sowie 161 Katalogeinträge (`datasets_catalog.json`) erstellt und in `data/darmstadt.db` indexiert.

### Phase 3: Wiederkehrende städtische Fachberichte (außerhalb des RIS) & `mandari Work` (`OFFEN`)
- **Aufgaben:**
  1. `scripts/sync_berichte.py` für wiederkehrende Berichte auf `darmstadt.de` (Haushaltspläne, Nachtragshaushalte, Finanzcontrolling-Berichte, Klimaberichte, Nahverkehrsplan) mit Ablage unter `data/berichte/`.
  2. Optional: Anbindung der Fraktions-API von **`mandari Work`** (`/api/public/v1/` mit Fraktions-Token) für interne Fraktionsanträge und Sitzungsnotizen.

### Phase 4: Geodatenkatalog-Erweiterung (`GeoNetwork`) (`OFFEN`)
- Während `opendata.darmstadt.de` bereits über `sync_statistik.py` im Katalog enthalten ist, steht die Anbindung des **Geodatenkatalogs** (`geodatenkatalog.darmstadt.de/geonetwork`) noch aus (Prüfung der aktuellen GeoNetwork-5/CSW-Schnittstelle, da der Legacy-`/srv/ger/q`-Endpunkt HTTP 500 zurückliefert).

### Phase 5: Automatisierung & optionale Hybrid-Suche (`OFFEN`)
- **Automatisierung:** Regelmäßiger `systemd --user` Timer oder Cronjob für `sync_statistik.py` + `build_index.py` sowie `scripts/download_satzungen.py`.
- **Optionale Hybrid-Suche (Phase 5b):** Falls reine BM25-Stichwortsuche nicht ausreicht, Ergänzung um lokale Vektor-Embeddings (`sqlite-vec`).

---

## 5. Verfügbare MCP-Tools von `volt-stavo` (`mcp_server/server.py`)

Alle Lese-Tools öffnen `data/darmstadt.db` strikt read-only (`?mode=ro`); Sonderzeichen wie `§ 55`, `E-Mobilität` oder `CO2-Steuer` werden sicher tokenisiert (mit automatischem `AND` → `OR` → `LIKE`-Fallback).

| Tool-Name | Zweck |
| :--- | :--- |
| `search_knowledge(query, category=None, limit=10)` | Zentrale BM25-Volltextsuche über alle indexierten Dokumente (`programm`, `satzung`, `landesrecht`, `stadtwirtschaft`, `rechtsberater`, `fraktion`, `doku`, `statistik`, `wissensbasis`) |
| `search_program(query, chapter=None, section_type=None, limit=10)` | Spezialisierte Suche im Kommunalwahlprogramm 2026 nach Kapitel (`1`–`4`, `1.1`–`4.4`) und Abschnittstyp (`Ausgangslage`, `Vision 2036`, `Maßnahmenpaket`, `Best-Practices`, `Wirkung & KPIs`) |
| `get_document_section(doc_id, section_or_page=None, chunk_index=None, window=1)` | Lädt einen konkreten Abschnitt oder eine PDF-Seite (`"S. 521"` oder `"521"`) samt `±window` Nachbar-Chunks |
| `get_stat_summary(query=None, topic=None, limit=25)` | Durchsucht die 82 strukturierten Kennzahlen (`stat_metrics`) sowie ergänzend alle Statistik-Dokumente |
| `search_datasets(query, portal=None, limit=15)` | Durchsucht die 161 Einträge aus Open Data Darmstadt & amtlicher Statistik (`datasets_fts`) |
| `list_sources(category=None)` | Zeigt Kategorie-Übersicht, `sync_state`, Summen und Dokumentliste |
| `reindex_knowledge(force=False)` | Führt `scripts/build_index.py` inkrementell aus, um neu in `Wissensbasis/` oder Fachordner abgelegte Dateien sofort bereitzustellen |

Zusätzliche MCP-Resources: `volt-stavo://sources`, `volt-stavo://program/chapters` und `volt-stavo://stats`.

---

## 6. Implementiertes SQLite-Datenbankschema (`data/darmstadt.db`)

```sql
CREATE TABLE IF NOT EXISTS sync_state (
    source TEXT PRIMARY KEY,
    last_sync_iso TEXT NOT NULL,
    item_count INTEGER,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    source_path TEXT NOT NULL,
    published_date TEXT,
    page_or_section_count INTEGER,
    sha256 TEXT NOT NULL,
    indexed_at_iso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    section_or_page TEXT NOT NULL,
    content TEXT NOT NULL,
    UNIQUE(doc_id, chunk_index)
);

CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(
    doc_id UNINDEXED,
    chunk_index UNINDEXED,
    category,
    title,
    section_or_page,
    content,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS program_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter TEXT NOT NULL,
    subchapter TEXT NOT NULL,
    section_type TEXT NOT NULL, -- 'Ausgangslage' | 'Vision 2036' | 'Maßnahmenpaket' | 'Best-Practices' | 'Wirkung & KPIs'
    title TEXT NOT NULL,
    line_range TEXT NOT NULL,
    content TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS program_items_fts USING fts5(
    item_id UNINDEXED,
    chapter,
    subchapter,
    section_type,
    title,
    content,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS stat_metrics (
    metric_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    label TEXT NOT NULL,
    period TEXT NOT NULL,
    value TEXT NOT NULL,
    unit TEXT,
    area TEXT DEFAULT 'Gesamtstadt',
    source_doc TEXT,
    notes TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS datasets_fts USING fts5(
    portal,
    dataset_id UNINDEXED,
    title,
    description,
    tags,
    license,
    url,
    tokenize='unicode61'
);
```
