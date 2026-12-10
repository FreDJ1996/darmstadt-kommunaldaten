# Lokaler Datenindex der Wissenschaftsstadt Darmstadt

[sources.yaml](../sources.yaml) legt fest, welche öffentlichen Dateien der Indexer einliest. Haushaltsberichte gehören zur Kategorie `bericht`, strukturierte Haushaltstabellen zur Kategorie `statistik`.

Nach einem Datenupdate aktualisiert `python3 scripts/build_index.py` die lokale SQLite-Datenbank. CLI und MCP lesen denselben Index. Mit `python3 scripts/search.py "Ergebnishaushalt"` lässt sich die Suche lokal prüfen.

Der MCP-Server stellt die Quellenübersicht unter `darmstadt-data://sources` und die Statistikübersicht unter `darmstadt-data://stats` bereit. Separate Arbeitsrepositories können über eine eigene Quellenkonfiguration zusätzliche Dokumente einbinden. Hinweise zur Einrichtung stehen in der [README](../README.md).
