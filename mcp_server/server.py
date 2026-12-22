#!/usr/bin/env python3
"""Lokaler, abhängigkeitsfreier MCP-Server ('darmstadt-data') für darmstadt-kommunaldaten.

Transport: JSON-RPC 2.0 über stdio (unterstützt automatisch sowohl Newline-delimited JSON
als auch LSP-artiges Content-Length-Framing). Reine Python-3-Standardbibliothek + sqlite3 FTS5.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = REPO_ROOT / "data" / "darmstadt.db"
DEFAULT_CONFIG_PATH = REPO_ROOT / "sources.yaml"
BUILD_INDEX_SCRIPT = REPO_ROOT / "scripts" / "build_index.py"

SERVER_NAME = "darmstadt-data"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05", "2025-06-18")

TOKENS_RE = re.compile(r"[A-Za-z0-9ÄÖÜäöüß]+")
PARA_REF_RE = re.compile(r"§\s*(\d+[a-zA-Z]?)")


def resolve_db_path(cli_db: str | None = None) -> Path:
    """Ermittelt den SQLite-Datenbankpfad aus CLI-Flag, Env-Var oder Default."""
    if cli_db:
        return Path(cli_db).expanduser().resolve()
    for env_key in ("DARMSTADT_DB", "VOLT_STAVO_DB"):
        env_db = os.environ.get(env_key, "").strip()
        if env_db:
            return Path(env_db).expanduser().resolve()
    return DEFAULT_DB_PATH


def resolve_config_path(cli_config: str | None = None) -> Path:
    """Ermittelt den sources.yaml-Pfad aus CLI-Flag, Env-Var oder Default."""
    if cli_config:
        return Path(cli_config).expanduser().resolve()
    env_cfg = os.environ.get("DARMSTADT_CONFIG", "").strip()
    if env_cfg:
        return Path(env_cfg).expanduser().resolve()
    return DEFAULT_CONFIG_PATH


def connect_ro(db_path: Path) -> sqlite3.Connection:
    """Öffnet die SQLite-Datenbank strikt read-only."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"Datenbank nicht gefunden: {db_path}. "
            "Bitte zuerst 'scripts/build_index.py' bzw. das Tool 'reindex_knowledge' ausführen."
        )
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    """Prüft, ob eine Tabelle oder virtuelle Tabelle in der Datenbank existiert."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def tokenize_query(query: str) -> list[str]:
    """Extrahiert sichere FTS5-Tokens aus einer beliebigen Suchanfrage."""
    normalized = query.replace("ẞ", "ß")
    return TOKENS_RE.findall(normalized)


def _fts_term(token: str) -> str:
    """Formatiert ein einzelnes Token sicher als gequoteten FTS5-Ausdruck."""
    has_alpha = any(ch.isalpha() for ch in token)
    if has_alpha and len(token) >= 3:
        return f'"{token}"*'
    return f'"{token}"'


def build_fts_expr(tokens: list[str], op: str = "AND") -> str:
    """Baut einen syntaktisch sicheren FTS5-MATCH-Ausdruck aus Token-Liste."""
    if not tokens:
        return ""
    joiner = f" {op} "
    return joiner.join(_fts_term(t) for t in tokens)


def like_pattern(term: str) -> str:
    """Escaped Sonderzeichen für SQL LIKE ... ESCAPE '\\'."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def clamp_limit(value: Any, default: int = 10, max_val: int = 100) -> int:
    """Validiert und begrenzt den limit-Parameter."""
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"Ungültiger Wert für 'limit': {value!r}")
    try:
        num = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Ungültiger Wert für 'limit': {value!r}") from exc
    return max(1, min(num, max_val))


def make_snippet(text: str, tokens: list[str], raw_query: str = "", max_len: int = 280) -> str:
    """Erstellt einen kompakten, lesbaren Textausschnitt um den ersten Treffer."""
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean

    lower = clean.lower()
    pos = -1
    candidates = [raw_query.strip().lower()] if raw_query.strip() else []
    candidates.extend(t.lower() for t in tokens if t)
    for cand in candidates:
        idx = lower.find(cand)
        if idx != -1:
            pos = idx
            break

    if pos == -1:
        return clean[:max_len].rstrip() + " …"

    half = max_len // 3
    start = max(0, pos - half)
    end = min(len(clean), start + max_len)
    if end == len(clean):
        start = max(0, end - max_len)

    prefix = "… " if start > 0 else ""
    suffix = " …" if end < len(clean) else ""
    return prefix + clean[start:end].strip() + suffix


def _require_query(query: Any) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Parameter 'query' muss ein nicht-leerer String sein.")
    return query.strip()


def _extract_para_refs(query: str) -> list[str]:
    return PARA_REF_RE.findall(query)


def _matches_para_ref(text: str, para_nums: list[str]) -> bool:
    for num in para_nums:
        if re.search(rf"§\s*{re.escape(num)}\b", text):
            return True
    return False


# ---------------------------------------------------------------------------
# Die 8 Kern-Tools
# ---------------------------------------------------------------------------

# 17 Jahrgänge fast gleicher Texte würden in der allgemeinen Suche aktuelle Quellen verdrängen.
# Ohne Kategorie-Filter stehen sie deshalb hinter allen anderen Treffern.
NACHRANGIG = "beteiligungsbericht"


def search_knowledge(
    db_path: Path,
    query: str,
    category: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Volltextsuche über document_chunks_fts mit JOIN auf documents und Fallbacks."""
    q = _require_query(query)
    lim = clamp_limit(limit, default=10, max_val=100)
    cat = category.strip() if isinstance(category, str) and category.strip() else None
    tokens = tokenize_query(q)
    para_nums = _extract_para_refs(q)

    with connect_ro(db_path) as conn:
        if not table_exists(conn, "document_chunks_fts"):
            return {
                "query": q,
                "category": cat,
                "match_mode": "empty",
                "count": 0,
                "results": [],
            }

        fetch_lim = max(lim * 4, 40) if para_nums else lim
        rows: list[sqlite3.Row] = []
        match_mode = "none"

        def _run_fts(expr: str) -> list[sqlite3.Row]:
            sql = """
                SELECT
                    document_chunks_fts.doc_id AS doc_id,
                    document_chunks_fts.chunk_index AS chunk_index,
                    COALESCE(d.category, document_chunks_fts.category) AS category,
                    COALESCE(d.title, document_chunks_fts.title) AS title,
                    document_chunks_fts.section_or_page AS section_or_page,
                    COALESCE(d.source_path, '') AS source_path,
                    d.published_date AS published_date,
                    document_chunks_fts.content AS content,
                    snippet(document_chunks_fts, 5, '»', '«', ' … ', 36) AS snip,
                    bm25(document_chunks_fts, 0.0, 0.0, 1.0, 4.0, 2.0, 1.0) AS raw_score
                FROM document_chunks_fts
                LEFT JOIN documents AS d ON d.doc_id = document_chunks_fts.doc_id
                WHERE document_chunks_fts MATCH ?
            """
            params: list[Any] = [expr]
            if cat is not None:
                sql += " AND LOWER(COALESCE(d.category, document_chunks_fts.category)) = LOWER(?)"
                params.append(cat)
                sql += " ORDER BY raw_score ASC LIMIT ?"
            else:
                sql += (" ORDER BY COALESCE(d.category, document_chunks_fts.category) = ?, raw_score ASC LIMIT ?")
                params.append(NACHRANGIG)
            params.append(fetch_lim)
            return conn.execute(sql, params).fetchall()

        if tokens:
            and_expr = build_fts_expr(tokens, "AND")
            rows = _run_fts(and_expr)
            if rows:
                match_mode = "fts_and"
            elif len(tokens) > 1:
                or_expr = build_fts_expr(tokens, "OR")
                rows = _run_fts(or_expr)
                if rows:
                    match_mode = "fts_or"

        # LIKE-Fallback bei 0 Treffern (z. B. reine Sonderzeichen, Komposita-Endungen, Kurz-Tokens)
        if not rows and table_exists(conn, "document_chunks"):
            rows, match_mode = _search_chunks_like(conn, q, tokens, cat, fetch_lim)

        results = []
        for row in rows:
            snip = row["snip"] if "snip" in row.keys() and row["snip"] else ""
            if not snip:
                snip = make_snippet(row["content"], tokens, q)
            raw_score = float(row["raw_score"]) if "raw_score" in row.keys() else -0.1
            results.append(
                {
                    "doc_id": row["doc_id"],
                    "chunk_index": int(row["chunk_index"]),
                    "category": row["category"],
                    "title": row["title"],
                    "section_or_page": row["section_or_page"],
                    "source_path": row["source_path"],
                    "published_date": row["published_date"],
                    "snippet": snip,
                    "score": round(-raw_score, 4),
                    "_para_hit": bool(
                        para_nums
                        and _matches_para_ref(
                            f"{row['title']} {row['section_or_page']} {row['content']}",
                            para_nums,
                        )
                    ),
                }
            )

        if para_nums:
            results.sort(key=lambda r: (cat is None and r["category"] == NACHRANGIG,
                                        0 if r["_para_hit"] else 1, -r["score"]))

        final_results = []
        for r in results[:lim]:
            r.pop("_para_hit", None)
            final_results.append(r)

        return {
            "query": q,
            "category": cat,
            "match_mode": match_mode,
            "count": len(final_results),
            "results": final_results,
        }


def _search_chunks_like(
    conn: sqlite3.Connection,
    raw_query: str,
    tokens: list[str],
    category: str | None,
    limit: int,
) -> tuple[list[sqlite3.Row], str]:
    """LIKE-Fallback auf document_chunks bei 0 FTS5-Treffern."""
    base_sql = """
        SELECT
            c.doc_id AS doc_id,
            c.chunk_index AS chunk_index,
            COALESCE(d.category, c.category) AS category,
            COALESCE(d.title, c.title) AS title,
            c.section_or_page AS section_or_page,
            COALESCE(d.source_path, '') AS source_path,
            d.published_date AS published_date,
            c.content AS content
        FROM document_chunks AS c
        LEFT JOIN documents AS d ON d.doc_id = c.doc_id
        WHERE {where_clause}
    """

    def _run_like(clauses: list[str], params: list[Any], joiner: str) -> list[sqlite3.Row]:
        where_parts = [f"({joiner.join(clauses)})"]
        all_params = list(params)
        if category is not None:
            where_parts.append("LOWER(COALESCE(d.category, c.category)) = LOWER(?)")
            all_params.append(category)
        sql = base_sql.format(where_clause=" AND ".join(where_parts)) + " ORDER BY c.chunk_id ASC LIMIT ?"
        all_params.append(limit)
        return conn.execute(sql, all_params).fetchall()

    def _token_clause(tok: str) -> tuple[str, list[str]]:
        pat = like_pattern(tok.lower())
        clause = (
            "(LOWER(c.content) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.title) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.section_or_page) LIKE ? ESCAPE '\\')"
        )
        return clause, [pat, pat, pat]

    if tokens:
        clauses: list[str] = []
        params: list[str] = []
        for tok in tokens:
            cl, pr = _token_clause(tok)
            clauses.append(cl)
            params.extend(pr)
        rows = _run_like(clauses, params, " AND ")
        if rows:
            return rows, "like_and"
        if len(tokens) > 1:
            rows = _run_like(clauses, params, " OR ")
            if rows:
                return rows, "like_or"

    # Letzter Fallback: roher Query-String (z. B. einzelnes Sonderzeichen wie '§')
    cl, pr = _token_clause(raw_query)
    rows = _run_like([cl], pr, " AND ")
    if rows:
        return rows, "like_raw"
    return [], "none"


def _build_program_filters(
    chapter: str | None,
    section_type: str | None,
    alias: str = "p",
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if chapter is not None and chapter.strip():
        ch = chapter.strip()
        if re.fullmatch(r"\d+", ch):
            clauses.append(
                f"({alias}.chapter LIKE ? OR {alias}.chapter LIKE ? OR {alias}.chapter = ? "
                f"OR LOWER({alias}.chapter) LIKE ? OR {alias}.subchapter LIKE ?)"
            )
            params.extend([f"{ch}.%", f"{ch} %", ch, f"kapitel {ch}%", f"{ch}.%"])
        elif re.fullmatch(r"\d+\.\d+", ch):
            clauses.append(
                f"({alias}.subchapter LIKE ? OR {alias}.chapter LIKE ?)"
            )
            params.extend([f"{ch}%", f"%{ch}%"])
        else:
            pat = like_pattern(ch.lower())
            clauses.append(
                f"(LOWER({alias}.chapter) LIKE ? ESCAPE '\\' OR LOWER({alias}.subchapter) LIKE ? ESCAPE '\\')"
            )
            params.extend([pat, pat])

    if section_type is not None and section_type.strip():
        st = section_type.strip().lower()
        if "best" in st and "practice" in st:
            clauses.append(f"LOWER({alias}.section_type) LIKE '%best%practice%'")
        elif st in ("kpi", "kpis"):
            clauses.append(f"LOWER({alias}.section_type) LIKE '%kpi%'")
        else:
            clauses.append(f"LOWER({alias}.section_type) LIKE ? ESCAPE '\\'")
            params.append(like_pattern(st))

    return clauses, params


def search_program(
    db_path: Path,
    query: str,
    chapter: str | None = None,
    section_type: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Durchsucht program_items_fts / program_items des Kommunalwahlprogramms 2026."""
    q = _require_query(query)
    lim = clamp_limit(limit, default=10, max_val=100)
    ch = chapter.strip() if isinstance(chapter, str) and chapter.strip() else None
    st = section_type.strip() if isinstance(section_type, str) and section_type.strip() else None

    with connect_ro(db_path) as conn:
        if not table_exists(conn, "program_items"):
            return {
                "query": q,
                "chapter": ch,
                "section_type": st,
                "match_mode": "empty",
                "count": 0,
                "results": [],
            }

        filter_clauses, filter_params = _build_program_filters(ch, st, alias="p")

        # Wildcard '*' erlaubt reines Browsing nach Kapitel/Section-Type
        if q == "*":
            sql = "SELECT item_id, chapter, subchapter, section_type, title, line_range, content FROM program_items AS p"
            if filter_clauses:
                sql += " WHERE " + " AND ".join(filter_clauses)
            sql += " ORDER BY item_id ASC LIMIT ?"
            rows = conn.execute(sql, [*filter_params, lim]).fetchall()
            return _format_program_response(q, ch, st, "filter", rows, [], q)

        tokens = tokenize_query(q)
        rows = []
        match_mode = "none"

        if table_exists(conn, "program_items_fts") and tokens:
            def _run_prog_fts(expr: str) -> list[sqlite3.Row]:
                where_parts = ["program_items_fts MATCH ?"] + filter_clauses
                sql = f"""
                    SELECT
                        p.item_id,
                        p.chapter,
                        p.subchapter,
                        p.section_type,
                        p.title,
                        p.line_range,
                        p.content,
                        snippet(program_items_fts, 5, '»', '«', ' … ', 40) AS snip,
                        bm25(program_items_fts, 0.0, 1.5, 2.0, 1.5, 4.0, 1.0) AS raw_score
                    FROM program_items_fts
                    JOIN program_items AS p ON p.item_id = program_items_fts.item_id
                    WHERE {' AND '.join(where_parts)}
                    ORDER BY raw_score ASC
                    LIMIT ?
                """
                return conn.execute(sql, [expr, *filter_params, lim]).fetchall()

            rows = _run_prog_fts(build_fts_expr(tokens, "AND"))
            if rows:
                match_mode = "fts_and"
            elif len(tokens) > 1:
                rows = _run_prog_fts(build_fts_expr(tokens, "OR"))
                if rows:
                    match_mode = "fts_or"

        if not rows:
            rows, match_mode = _search_program_like(conn, q, tokens, filter_clauses, filter_params, lim)

        return _format_program_response(q, ch, st, match_mode, rows, tokens, q)


def _search_program_like(
    conn: sqlite3.Connection,
    raw_query: str,
    tokens: list[str],
    filter_clauses: list[str],
    filter_params: list[Any],
    limit: int,
) -> tuple[list[sqlite3.Row], str]:
    def _tok_clause(tok: str) -> tuple[str, list[str]]:
        pat = like_pattern(tok.lower())
        clause = (
            "(LOWER(p.content) LIKE ? ESCAPE '\\' OR LOWER(p.title) LIKE ? ESCAPE '\\' "
            "OR LOWER(p.chapter) LIKE ? ESCAPE '\\' OR LOWER(p.subchapter) LIKE ? ESCAPE '\\' "
            "OR LOWER(p.section_type) LIKE ? ESCAPE '\\')"
        )
        return clause, [pat, pat, pat, pat, pat]

    def _exec(clauses: list[str], params: list[str], joiner: str) -> list[sqlite3.Row]:
        where_parts = [f"({joiner.join(clauses)})"] + filter_clauses
        sql = f"""
            SELECT p.item_id, p.chapter, p.subchapter, p.section_type, p.title, p.line_range, p.content
            FROM program_items AS p
            WHERE {' AND '.join(where_parts)}
            ORDER BY p.item_id ASC
            LIMIT ?
        """
        return conn.execute(sql, [*params, *filter_params, limit]).fetchall()

    if tokens:
        cls: list[str] = []
        prs: list[str] = []
        for tok in tokens:
            c, p = _tok_clause(tok)
            cls.append(c)
            prs.extend(p)
        rows = _exec(cls, prs, " AND ")
        if rows:
            return rows, "like_and"
        if len(tokens) > 1:
            rows = _exec(cls, prs, " OR ")
            if rows:
                return rows, "like_or"

    c, p = _tok_clause(raw_query)
    rows = _exec([c], p, " AND ")
    if rows:
        return rows, "like_raw"
    return [], "none"


def _format_program_response(
    query: str,
    chapter: str | None,
    section_type: str | None,
    match_mode: str,
    rows: list[sqlite3.Row],
    tokens: list[str],
    raw_query: str,
) -> dict[str, Any]:
    results = []
    for row in rows:
        keys = row.keys()
        snip = row["snip"] if "snip" in keys and row["snip"] else make_snippet(row["content"], tokens, raw_query)
        raw_score = float(row["raw_score"]) if "raw_score" in keys else -0.1
        content_text = row["content"]
        if len(content_text) > 2200:
            content_text = content_text[:2200].rstrip() + "\n… [gekürzt]"
        results.append(
            {
                "item_id": int(row["item_id"]),
                "chapter": row["chapter"],
                "subchapter": row["subchapter"],
                "section_type": row["section_type"],
                "title": row["title"],
                "line_range": row["line_range"],
                "snippet": snip,
                "content": content_text,
                "score": round(-raw_score, 4),
            }
        )
    return {
        "query": query,
        "chapter": chapter,
        "section_type": section_type,
        "match_mode": match_mode,
        "count": len(results),
        "results": results,
    }


def get_document_section(
    db_path: Path,
    doc_id: str,
    section_or_page: str | None = None,
    chunk_index: int | None = None,
    window: int = 1,
) -> dict[str, Any]:
    """Lädt den Ziel-Chunk samt ±window Nachbar-Chunks aus document_chunks."""
    if not isinstance(doc_id, str) or not doc_id.strip():
        raise ValueError("Parameter 'doc_id' darf nicht leer sein.")
    did = doc_id.strip()

    if window is None:
        win = 1
    elif isinstance(window, bool):
        raise ValueError(f"Ungültiger Wert für 'window': {window!r}")
    else:
        try:
            win = max(0, min(int(window), 10))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Ungültiger Wert für 'window': {window!r}") from exc

    target_idx_param: int | None = None
    if chunk_index is not None:
        if isinstance(chunk_index, bool):
            raise ValueError(f"Ungültiger Wert für 'chunk_index': {chunk_index!r}")
        try:
            target_idx_param = int(chunk_index)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Ungültiger Wert für 'chunk_index': {chunk_index!r}") from exc

    sop_query = section_or_page.strip() if isinstance(section_or_page, str) and section_or_page.strip() else None

    with connect_ro(db_path) as conn:
        doc_row = None
        if table_exists(conn, "documents"):
            doc_row = conn.execute(
                "SELECT doc_id, category, title, source_path, published_date, page_or_section_count "
                "FROM documents WHERE doc_id = ?",
                (did,),
            ).fetchone()

        if not table_exists(conn, "document_chunks"):
            raise ValueError("Tabelle 'document_chunks' existiert in der Datenbank nicht.")

        all_meta = conn.execute(
            "SELECT chunk_index, section_or_page, title FROM document_chunks "
            "WHERE doc_id = ? ORDER BY chunk_index ASC",
            (did,),
        ).fetchall()

        if not all_meta:
            raise LookupError(f"Kein Dokument mit doc_id='{did}' gefunden.")

        available_indices = [int(r["chunk_index"]) for r in all_meta]

        if target_idx_param is not None:
            if target_idx_param not in available_indices:
                raise LookupError(
                    f"chunk_index={target_idx_param} nicht in doc_id='{did}' "
                    f"(vorhanden: {available_indices[0]}..{available_indices[-1]})."
                )
            chosen_idx = target_idx_param
        elif sop_query is not None:
            chosen_idx = _resolve_section_or_page(conn, did, all_meta, sop_query)
            if chosen_idx is None:
                raise LookupError(
                    f"Abschnitt/Seite '{sop_query}' in doc_id='{did}' nicht gefunden."
                )
        else:
            chosen_idx = available_indices[0]

        chosen_meta = next(r for r in all_meta if int(r["chunk_index"]) == chosen_idx)

        chunk_rows = conn.execute(
            "SELECT chunk_index, section_or_page, title, content "
            "FROM document_chunks "
            "WHERE doc_id = ? AND chunk_index BETWEEN ? AND ? "
            "ORDER BY chunk_index ASC",
            (did, chosen_idx - win, chosen_idx + win),
        ).fetchall()

        chunks = [
            {
                "chunk_index": int(r["chunk_index"]),
                "section_or_page": r["section_or_page"],
                "is_target": int(r["chunk_index"]) == chosen_idx,
                "content": r["content"],
            }
            for r in chunk_rows
        ]

        return {
            "doc_id": did,
            "title": doc_row["title"] if doc_row else chosen_meta["title"],
            "category": doc_row["category"] if doc_row else None,
            "source_path": doc_row["source_path"] if doc_row else None,
            "published_date": doc_row["published_date"] if doc_row else None,
            "page_or_section_count": (
                doc_row["page_or_section_count"] if doc_row else len(all_meta)
            ),
            "target_chunk_index": chosen_idx,
            "target_section_or_page": chosen_meta["section_or_page"],
            "window": win,
            "chunks": chunks,
        }


def _resolve_section_or_page(
    conn: sqlite3.Connection,
    doc_id: str,
    meta_rows: list[sqlite3.Row],
    query: str,
) -> int | None:
    q_lower = query.lower()

    # 1. Exakter Match auf section_or_page
    for r in meta_rows:
        if r["section_or_page"].strip().lower() == q_lower:
            return int(r["chunk_index"])

    # 2. Seitennummern-Match (z. B. "521", "S. 521", "Seite 521")
    page_match = re.fullmatch(r"(?:s\.?|seite|p\.?|page)?\s*(\d+)", q_lower)
    if page_match:
        num = page_match.group(1)
        page_re = re.compile(rf"(?:^|\b)(?:s\.?|seite|p\.?)?\s*{re.escape(num)}(?:\b|$)", re.IGNORECASE)
        for r in meta_rows:
            sop = r["section_or_page"].strip()
            if re.fullmatch(rf"(?:s\.?|seite|p\.?)?\s*{re.escape(num)}", sop, re.IGNORECASE):
                return int(r["chunk_index"])
        for r in meta_rows:
            if page_re.search(r["section_or_page"]):
                return int(r["chunk_index"])

    # 3. Teilstring-Match auf section_or_page
    for r in meta_rows:
        if q_lower in r["section_or_page"].lower():
            return int(r["chunk_index"])

    # 4. Token-Match auf section_or_page
    tokens = [t.lower() for t in tokenize_query(query)]
    if tokens:
        for r in meta_rows:
            sop_l = r["section_or_page"].lower()
            if all(t in sop_l for t in tokens):
                return int(r["chunk_index"])

    # 5. Fallback: Volltext-Suche innerhalb desselben Dokuments
    row = conn.execute(
        "SELECT chunk_index FROM document_chunks "
        "WHERE doc_id = ? AND LOWER(content) LIKE ? ESCAPE '\\' "
        "ORDER BY chunk_index ASC LIMIT 1",
        (doc_id, like_pattern(q_lower)),
    ).fetchone()
    if row:
        return int(row["chunk_index"])

    return None


def get_stat_summary(
    db_path: Path,
    query: str | None = None,
    topic: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Sucht strukturierte Kennzahlen aus stat_metrics und ergänzt Statistik-Chunks."""
    lim = clamp_limit(limit, default=25, max_val=200)
    q = query.strip() if isinstance(query, str) and query.strip() else None
    t = topic.strip() if isinstance(topic, str) and topic.strip() else None

    with connect_ro(db_path) as conn:
        available_topics: list[dict[str, Any]] = []
        metrics: list[dict[str, Any]] = []

        if table_exists(conn, "stat_metrics"):
            topic_rows = conn.execute(
                "SELECT topic, COUNT(*) AS cnt FROM stat_metrics GROUP BY topic ORDER BY topic ASC"
            ).fetchall()
            available_topics = [{"topic": r["topic"], "count": int(r["cnt"])} for r in topic_rows]

            base_filters: list[str] = []
            base_params: list[Any] = []
            if t is not None:
                base_filters.append("LOWER(topic) LIKE ? ESCAPE '\\'")
                base_params.append(like_pattern(t.lower()))

            if q is not None:
                tokens = tokenize_query(q)
                metric_rows = _query_stat_metrics(conn, q, tokens, base_filters, base_params, lim)
            else:
                where_sql = ("WHERE " + " AND ".join(base_filters)) if base_filters else ""
                sql = (
                    "SELECT metric_id, topic, label, period, value, unit, area, source_doc, notes "
                    f"FROM stat_metrics {where_sql} ORDER BY topic ASC, label ASC, period DESC LIMIT ?"
                )
                metric_rows = conn.execute(sql, [*base_params, lim]).fetchall()

            metrics = [
                {
                    "metric_id": r["metric_id"],
                    "topic": r["topic"],
                    "label": r["label"],
                    "period": r["period"],
                    "value": r["value"],
                    "unit": r["unit"],
                    "area": r["area"],
                    "source_doc": r["source_doc"],
                    "notes": r["notes"],
                }
                for r in metric_rows
            ]

    doc_hits: list[dict[str, Any]] = []
    doc_query = q or t
    if doc_query:
        try:
            doc_res = search_knowledge(
                db_path,
                query=doc_query,
                category="statistik",
                limit=min(10, lim),
            )
            doc_hits = doc_res["results"]
        except Exception as exc:
            print(f"[darmstadt-data] Hinweis bei Statistik-Dokumentsuche: {exc}", file=sys.stderr)

    return {
        "query": q,
        "topic": t,
        "available_topics": available_topics,
        "metrics_count": len(metrics),
        "metrics": metrics,
        "document_hits_count": len(doc_hits),
        "document_hits": doc_hits,
    }


def _query_stat_metrics(
    conn: sqlite3.Connection,
    raw_query: str,
    tokens: list[str],
    base_filters: list[str],
    base_params: list[Any],
    limit: int,
) -> list[sqlite3.Row]:
    def _tok_clause(tok: str) -> tuple[str, list[str]]:
        pat = like_pattern(tok.lower())
        clause = (
            "(LOWER(label) LIKE ? ESCAPE '\\' OR LOWER(topic) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(notes, '')) LIKE ? ESCAPE '\\' OR LOWER(COALESCE(area, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(source_doc, '')) LIKE ? ESCAPE '\\' OR LOWER(period) LIKE ? ESCAPE '\\')"
        )
        return clause, [pat, pat, pat, pat, pat, pat]

    def _exec(clauses: list[str], params: list[str], joiner: str) -> list[sqlite3.Row]:
        where_parts = [f"({joiner.join(clauses)})"] + base_filters
        sql = (
            "SELECT metric_id, topic, label, period, value, unit, area, source_doc, notes "
            f"FROM stat_metrics WHERE {' AND '.join(where_parts)} "
            "ORDER BY topic ASC, label ASC, period DESC LIMIT ?"
        )
        return conn.execute(sql, [*params, *base_params, limit]).fetchall()

    if tokens:
        cls: list[str] = []
        prs: list[str] = []
        for tok in tokens:
            c, p = _tok_clause(tok)
            cls.append(c)
            prs.extend(p)
        rows = _exec(cls, prs, " AND ")
        if rows:
            return rows
        if len(tokens) > 1:
            rows = _exec(cls, prs, " OR ")
            if rows:
                return rows

    c, p = _tok_clause(raw_query)
    return _exec([c], p, " AND ")


BETEILIGUNG_STANDARD = (
    "gesamtleistung", "jahresergebnis", "eigenkapital", "eigenkapitalquote", "summe_aktiva", "bilanzsumme",
    "bankverbindlichkeiten", "investitionen", "personalaufwand",
    "beschaeftigte_im_jahresdurchschnitt_summe", "beschaeftigte_im_jahresdurchschnitt_mit_davon_azubis",
    "beschaeftigte_im_jahresdurchschnitt_inkl_azubis",
)
BETEILIGUNG_ARTEN = ("finanzen", "eigentum", "organe", "zahlenspiegel", "stadtbeziehungen")
BETEILIGUNG_HINWEIS = (
    "Werte wie gedruckt (Geldbeträge in TEUR, sofern 'einheit' nichts anderes sagt). Je Geschäftsjahr steht der "
    "Wert aus dem jüngsten Bericht; 'frueher_berichtet' nennt abweichende ältere Angaben. Definitionen einiger "
    "Kennzahlen haben sich geändert, siehe docs/beteiligungsberichte.md."
)


BETEILIGUNG_HINWEIS_BERICHTE = (
    "Werte wie gedruckt, je Bericht eine Zeile, jüngster Bericht zuerst. Berichte können sich widersprechen, und "
    "auch der jüngste kann falsch sein (z. B. Zuschüsse, Vorjahresspalte in Bericht 2023 und 2024). "
    "Vor dem Zitieren docs/beteiligungsberichte.md und pruefung.csv beachten."
)


def _slug_de(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _opt_year(value: Any, name: str) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Ungültiger Wert für '{name}': {value!r}") from exc


def _find_beteiligungen(conn: sqlite3.Connection, query: str) -> list[dict[str, Any]]:
    """Gesellschaften zu einem Namen (auch früherer Name wie 'HSE'); exakte Treffer schlagen Teiltreffer."""
    entities: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT einheit_id, name, berichtsjahr FROM beteiligung_gesellschaften ORDER BY berichtsjahr"
    ):
        e = entities.setdefault(r["einheit_id"], {"einheit_id": r["einheit_id"], "namen": [], "von": r["berichtsjahr"]})
        if r["name"] not in e["namen"]:
            e["namen"].append(r["name"])
        e["bis"] = r["berichtsjahr"]
        e["name"] = r["name"]
    wanted = _slug_de(query)
    tokens = [t for t in wanted.split("_") if t]
    if not tokens:
        return list(entities.values())

    def search(test: Callable[[str], bool]) -> list[dict[str, Any]]:
        return [e for e in entities.values() if any(map(test, e["namen"]))]

    exact = [e for e in entities.values() if wanted == e["einheit_id"]] or search(lambda n: _slug_de(n) == wanted)
    # Kürzel in Klammern: „HEAG Südhessische Energie AG (HSE)", „… (EAD)"
    exact = exact or search(lambda n: wanted in [_slug_de(k) for k in re.findall(r"\(([^)]+)\)", n)])
    return (
        exact
        or search(lambda n: all(f"_{t}" in f"_{_slug_de(n)}" for t in tokens))  # Wortanfänge
        or search(lambda n: all(t in _slug_de(n) for t in tokens))
    )


def get_beteiligung_data(
    db_path: Path,
    company: str | None = None,
    metric: str | None = None,
    art: str = "finanzen",
    year_from: Any = None,
    year_to: Any = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Tabellenwerte aus den Beteiligungsberichten 2008 ff. mit Bericht und PDF-Seite je Wert."""
    lim = clamp_limit(limit, default=100, max_val=500)
    kind = art or "finanzen"
    if kind not in BETEILIGUNG_ARTEN:
        raise ValueError(f"Parameter 'art' muss einer von {', '.join(BETEILIGUNG_ARTEN)} sein.")
    first, last = _opt_year(year_from, "year_from") or 0, _opt_year(year_to, "year_to") or 9999
    query = company.strip() if isinstance(company, str) else ""
    wanted_metric = _slug_de(metric) if isinstance(metric, str) else ""

    result: dict[str, Any] = {"company": query or None, "metric": metric or None, "art": kind,
                              "hinweis": BETEILIGUNG_HINWEIS if kind == "finanzen" else BETEILIGUNG_HINWEIS_BERICHTE, "gesellschaften": [], "count": 0, "results": []}
    with connect_ro(db_path) as conn:
        if not table_exists(conn, "beteiligung_gesellschaften"):
            raise ValueError("Beteiligungsdaten fehlen im Index. Bitte scripts/build_index.py ausführen.")

        if kind == "stadtbeziehungen":
            rows = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM beteiligung_stadtbeziehungen WHERE CAST(geschaeftsjahr AS INTEGER) BETWEEN ? AND ? "
                    "ORDER BY berichtsjahr DESC, seite_pdf, rowid", (first, last))
            ]
            tokens = _slug_de(f"{query} {metric or ''}").split("_")
            rows = [r for r in rows if all(t in _slug_de(f"{r['tabelle']} {r['position']}") for t in tokens)]
            result.update(count=len(rows), results=rows[:lim], gekuerzt=len(rows) > lim)
            return result

        matches = _find_beteiligungen(conn, query)
        result["gesellschaften"] = [
            {"einheit_id": e["einheit_id"], "name": e["name"], "berichte": f"{e['von']}–{e['bis']}",
             "fruehere_namen": [n for n in e["namen"] if n != e["name"]]}
            for e in matches
        ]
        if not matches:
            return result
        if len(matches) > 5 or not query:
            result["hinweis"] = "Mehr als fünf Gesellschaften passen. Bitte 'company' eingrenzen (Name oder einheit_id)."
            return result

        ids = [e["einheit_id"] for e in matches]
        marks = ", ".join("?" * len(ids))
        if kind != "finanzen":
            rows = [
                dict(r) for r in conn.execute(
                    f"SELECT * FROM beteiligung_{kind} WHERE einheit_id IN ({marks}) "
                    "AND berichtsjahr BETWEEN ? AND ? ORDER BY einheit_id, berichtsjahr DESC, rowid",
                    (*ids, first, last))
            ]
            result.update(count=len(rows), results=rows[:lim], gekuerzt=len(rows) > lim)
            return result

        series: dict[tuple, dict[str, Any]] = {}
        all_metrics: dict[str, str] = {}
        rows = conn.execute(
            f"SELECT * FROM beteiligung_finanzdaten WHERE einheit_id IN ({marks}) ORDER BY berichtsjahr DESC, rowid", ids
        ).fetchall()
        for r in rows:
            all_metrics.setdefault(r["kennzahl"], r["bezeichnung"])
        exact = wanted_metric in all_metrics
        for r in rows:
            if wanted_metric:
                hit = r["kennzahl"] == wanted_metric if exact else all(
                    t in r["kennzahl"] or t in _slug_de(r["bezeichnung"]) for t in wanted_metric.split("_"))
            else:
                hit = r["kennzahl"] in BETEILIGUNG_STANDARD and not (
                    r["kennzahl"] == "eigenkapital" and r["bereich"] == "kennzahlen_bilanz")
            if not hit:
                continue
            for i in (1, 2, 3):
                year = r[f"jahr_{i}"]
                if not year or not first <= int(year) <= last or r[f"wert_{i}"] == "":
                    continue
                key = (r["einheit_id"], r["bereich"], r["kennzahl"], r["einheit"], year)
                source = {"wert": r[f"wert_{i}"], "bericht": r["berichtsjahr"], "seite_pdf": r["seite_pdf"]}
                if r[f"status_{i}"]:
                    source["status"] = r[f"status_{i}"]
                if key not in series:
                    series[key] = {"einheit_id": r["einheit_id"], "name": r["name"], "bereich": r["bereich"],
                                   "kennzahl": r["kennzahl"], "bezeichnung": r["bezeichnung"],
                                   "einheit": r["einheit"], "geschaeftsjahr": int(year), **source}
                elif source["bericht"] != series[key]["bericht"] and source["wert"] != series[key]["wert"]:
                    series[key].setdefault("frueher_berichtet", []).append(source)
        found = sorted(series.values(), key=lambda s: (s["einheit_id"], s["bereich"], s["kennzahl"], -s["geschaeftsjahr"]))
        result.update(count=len(found), results=found[:lim], gekuerzt=len(found) > lim)
        if not found:
            result["verfuegbare_kennzahlen"] = sorted(all_metrics)
        return result


def search_datasets(
    db_path: Path,
    query: str,
    portal: str | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """Durchsucht datasets_fts (Open Data & Geodatenkatalog) mit optionalem Portal-Filter."""
    q = _require_query(query)
    lim = clamp_limit(limit, default=15, max_val=100)
    prt = portal.strip() if isinstance(portal, str) and portal.strip() else None

    with connect_ro(db_path) as conn:
        if not table_exists(conn, "datasets_fts"):
            return {
                "query": q,
                "portal": prt,
                "match_mode": "empty",
                "count": 0,
                "results": [],
            }

        if q == "*":
            sql = "SELECT portal, dataset_id, title, description, tags, license, url FROM datasets_fts"
            params: list[Any] = []
            if prt is not None:
                sql += " WHERE LOWER(portal) = LOWER(?)"
                params.append(prt)
            sql += " LIMIT ?"
            params.append(lim)
            rows = conn.execute(sql, params).fetchall()
            return _format_datasets_response(q, prt, "filter", rows)

        tokens = tokenize_query(q)
        rows = []
        match_mode = "none"

        def _run_ds_fts(expr: str) -> list[sqlite3.Row]:
            sql = """
                SELECT
                    portal,
                    dataset_id,
                    title,
                    description,
                    tags,
                    license,
                    url,
                    bm25(datasets_fts, 0.5, 0.0, 4.0, 1.5, 2.0, 0.5, 0.2) AS raw_score
                FROM datasets_fts
                WHERE datasets_fts MATCH ?
            """
            params: list[Any] = [expr]
            if prt is not None:
                sql += " AND LOWER(portal) = LOWER(?)"
                params.append(prt)
            sql += " ORDER BY raw_score ASC LIMIT ?"
            params.append(lim)
            return conn.execute(sql, params).fetchall()

        if tokens:
            rows = _run_ds_fts(build_fts_expr(tokens, "AND"))
            if rows:
                match_mode = "fts_and"
            elif len(tokens) > 1:
                rows = _run_ds_fts(build_fts_expr(tokens, "OR"))
                if rows:
                    match_mode = "fts_or"

        if not rows:
            rows, match_mode = _search_datasets_like(conn, q, tokens, prt, lim)

        return _format_datasets_response(q, prt, match_mode, rows)


def _search_datasets_like(
    conn: sqlite3.Connection,
    raw_query: str,
    tokens: list[str],
    portal: str | None,
    limit: int,
) -> tuple[list[sqlite3.Row], str]:
    def _tok_clause(tok: str) -> tuple[str, list[str]]:
        pat = like_pattern(tok.lower())
        clause = (
            "(LOWER(title) LIKE ? ESCAPE '\\' OR LOWER(description) LIKE ? ESCAPE '\\' "
            "OR LOWER(tags) LIKE ? ESCAPE '\\' OR LOWER(url) LIKE ? ESCAPE '\\')"
        )
        return clause, [pat, pat, pat, pat]

    def _exec(clauses: list[str], params: list[str], joiner: str) -> list[sqlite3.Row]:
        where_parts = [f"({joiner.join(clauses)})"]
        all_params: list[Any] = list(params)
        if portal is not None:
            where_parts.append("LOWER(portal) = LOWER(?)")
            all_params.append(portal)
        sql = (
            "SELECT portal, dataset_id, title, description, tags, license, url "
            f"FROM datasets_fts WHERE {' AND '.join(where_parts)} LIMIT ?"
        )
        all_params.append(limit)
        return conn.execute(sql, all_params).fetchall()

    if tokens:
        cls: list[str] = []
        prs: list[str] = []
        for tok in tokens:
            c, p = _tok_clause(tok)
            cls.append(c)
            prs.extend(p)
        rows = _exec(cls, prs, " AND ")
        if rows:
            return rows, "like_and"
        if len(tokens) > 1:
            rows = _exec(cls, prs, " OR ")
            if rows:
                return rows, "like_or"

    c, p = _tok_clause(raw_query)
    rows = _exec([c], p, " AND ")
    if rows:
        return rows, "like_raw"
    return [], "none"


def _format_datasets_response(
    query: str,
    portal: str | None,
    match_mode: str,
    rows: list[sqlite3.Row],
) -> dict[str, Any]:
    results = []
    for row in rows:
        keys = row.keys()
        raw_score = float(row["raw_score"]) if "raw_score" in keys else -0.1
        results.append(
            {
                "portal": row["portal"],
                "dataset_id": row["dataset_id"],
                "title": row["title"],
                "description": row["description"],
                "tags": row["tags"],
                "license": row["license"],
                "url": row["url"],
                "score": round(-raw_score, 4),
            }
        )
    return {
        "query": query,
        "portal": portal,
        "match_mode": match_mode,
        "count": len(results),
        "results": results,
    }


def list_sources(
    db_path: Path,
    category: str | None = None,
) -> dict[str, Any]:
    """Gibt Kategorie-Übersicht, sync_state und Dokumentliste zurück."""
    cat = category.strip() if isinstance(category, str) and category.strip() else None

    with connect_ro(db_path) as conn:
        categories: list[dict[str, Any]] = []
        documents: list[dict[str, Any]] = []
        sync_state: list[dict[str, Any]] = []

        if table_exists(conn, "documents"):
            has_chunks = table_exists(conn, "document_chunks")
            if has_chunks:
                cat_rows = conn.execute(
                    """
                    SELECT d.category,
                           COUNT(DISTINCT d.doc_id) AS document_count,
                           COALESCE(SUM(c.cnt), 0) AS chunk_count
                    FROM documents AS d
                    LEFT JOIN (
                        SELECT doc_id, COUNT(*) AS cnt FROM document_chunks GROUP BY doc_id
                    ) AS c ON c.doc_id = d.doc_id
                    GROUP BY d.category
                    ORDER BY d.category ASC
                    """
                ).fetchall()
            else:
                cat_rows = conn.execute(
                    "SELECT category, COUNT(*) AS document_count, 0 AS chunk_count "
                    "FROM documents GROUP BY category ORDER BY category ASC"
                ).fetchall()

            categories = [
                {
                    "category": r["category"],
                    "document_count": int(r["document_count"]),
                    "chunk_count": int(r["chunk_count"]),
                }
                for r in cat_rows
            ]

            doc_sql = """
                SELECT d.doc_id, d.category, d.title, d.source_path, d.published_date,
                       d.page_or_section_count, d.sha256, d.indexed_at_iso,
                       COALESCE(c.cnt, 0) AS chunk_count
                FROM documents AS d
                LEFT JOIN (
                    SELECT doc_id, COUNT(*) AS cnt
                    FROM document_chunks
                    GROUP BY doc_id
                ) AS c ON c.doc_id = d.doc_id
            """
            if not has_chunks:
                doc_sql = """
                    SELECT doc_id, category, title, source_path, published_date,
                           page_or_section_count, sha256, indexed_at_iso,
                           0 AS chunk_count
                    FROM documents
                """
            params: list[Any] = []
            if cat is not None:
                doc_sql += " WHERE LOWER(d.category) = LOWER(?)" if has_chunks else " WHERE LOWER(category) = LOWER(?)"
                params.append(cat)
            doc_sql += " ORDER BY category ASC, title ASC"

            for r in conn.execute(doc_sql, params).fetchall():
                item: dict[str, Any] = {
                    "doc_id": r["doc_id"],
                    "category": r["category"],
                    "title": r["title"],
                    "source_path": r["source_path"],
                    "published_date": r["published_date"],
                    "page_or_section_count": r["page_or_section_count"],
                    "chunk_count": int(r["chunk_count"]),
                }
                if cat is not None:
                    item["sha256"] = r["sha256"]
                    item["indexed_at_iso"] = r["indexed_at_iso"]
                documents.append(item)

        if table_exists(conn, "sync_state"):
            for r in conn.execute(
                "SELECT source, last_sync_iso, item_count, notes FROM sync_state ORDER BY source ASC"
            ).fetchall():
                sync_state.append(
                    {
                        "source": r["source"],
                        "last_sync_iso": r["last_sync_iso"],
                        "item_count": r["item_count"],
                        "notes": r["notes"],
                    }
                )

        extras = {
            "program_items": (
                int(conn.execute("SELECT COUNT(*) FROM program_items").fetchone()[0])
                if table_exists(conn, "program_items")
                else 0
            ),
            "stat_metrics": (
                int(conn.execute("SELECT COUNT(*) FROM stat_metrics").fetchone()[0])
                if table_exists(conn, "stat_metrics")
                else 0
            ),
            "datasets": (
                int(conn.execute("SELECT COUNT(*) FROM datasets_fts").fetchone()[0])
                if table_exists(conn, "datasets_fts")
                else 0
            ),
        }

        return {
            "db_path": str(db_path),
            "category_filter": cat,
            "categories": categories,
            "totals": {
                "documents": sum(c["document_count"] for c in categories),
                "chunks": sum(c["chunk_count"] for c in categories),
                **extras,
            },
            "sync_state": sync_state,
            "documents_count": len(documents),
            "documents": documents,
        }


def get_program_chapters(db_path: Path) -> dict[str, Any]:
    """Hilfsfunktion für die Resource darmstadt-data://program/chapters."""
    with connect_ro(db_path) as conn:
        if not table_exists(conn, "program_items"):
            return {"chapters": []}
        rows = conn.execute(
            "SELECT chapter, subchapter, COUNT(*) AS item_count "
            "FROM program_items GROUP BY chapter, subchapter ORDER BY MIN(item_id) ASC"
        ).fetchall()
        return {
            "chapters": [
                {
                    "chapter": r["chapter"],
                    "subchapter": r["subchapter"],
                    "item_count": int(r["item_count"]),
                }
                for r in rows
            ]
        }


def reindex_knowledge(
    db_path: Path,
    force: bool = False,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Führt scripts/build_index.py aus und liefert Ausgabe + aktualisierte Statistiken."""
    if not BUILD_INDEX_SCRIPT.exists():
        raise FileNotFoundError(
            f"Indexierungs-Skript nicht gefunden: {BUILD_INDEX_SCRIPT}"
        )
    if not isinstance(force, bool):
        raise ValueError(f"Parameter 'force' muss ein Boolean sein, erhalten: {force!r}")

    cfg = (config_path or DEFAULT_CONFIG_PATH).resolve()
    cmd = [sys.executable, str(BUILD_INDEX_SCRIPT), "--db", str(db_path), "--config", str(cfg)]
    if force:
        cmd.append("--force")

    proc = subprocess.run(
        cmd,
        cwd=str(cfg.parent),
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"build_index.py fehlgeschlagen (Exit-Code {proc.returncode}).\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )

    summary = list_sources(db_path)
    return {
        "status": "ok",
        "db_path": str(db_path),
        "force": force,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
        "totals": summary["totals"],
        "categories": summary["categories"],
        "sync_state": summary["sync_state"],
    }


# ---------------------------------------------------------------------------
# MCP-Tool- und Resource-Definitionen
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_knowledge",
        "description": (
            "Zentrale BM25-Volltextsuche über alle lokal indexierten Quellen in data/darmstadt.db "
            "(Darmstädter Satzungen, HGO/EigBetrG/KAG, Stadtwirtschaft/"
            "Beteiligungsberichte, Transkripte, Dokumentation, Statistik, Fachberichte). "
            "Liefert doc_id, chunk_index, Kategorie, Titel, Abschnitt/Seitenzahl, Dateipfad und Snippet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Suchbegriff(e), z. B. 'Entschädigungssatzung', '§ 55 HGO', 'bauverein AG'.",
                },
                "category": {
                    "type": ["string", "null"],
                    "description": (
                        "Optionale Kategorie-Filterung, z. B. 'transkript', 'satzung', "
                        "'landesrecht', 'stadtwirtschaft', 'presse', 'doku', 'statistik', 'bericht'. "
                        "'beteiligungsbericht' (Jahrgänge ab 2008) erscheint ohne Filter erst nach allen anderen Treffern."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximale Trefferanzahl (1–100, Standard: 10).",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_program",
        "description": (
            "Spezialisierte Suche im konfigurierten Kommunalwahlprogramm (program_items). "
            "Ermöglicht Filterung nach Kapitel ('1'..'4', '1.1'..'4.4' oder Themenname) sowie "
            "Abschnittstyp ('Ausgangslage', 'Vision 2036', 'Maßnahmenpaket', 'Best-Practices', 'Wirkung & KPIs')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Suchbegriff(e) (z. B. 'Tempo 30', 'Schulbau', 'KPI') oder '*' zum Filtern.",
                },
                "chapter": {
                    "type": ["string", "null"],
                    "description": "Optionales Kapitel (z. B. '1', '2.1', 'Mobilität', 'Demokratie').",
                },
                "section_type": {
                    "type": ["string", "null"],
                    "description": (
                        "Optionaler Abschnittstyp: 'Ausgangslage', 'Vision 2036', "
                        "'Maßnahmenpaket', 'Best-Practices' oder 'Wirkung & KPIs'."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximale Trefferanzahl (1–100, Standard: 10).",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_document_section",
        "description": (
            "Lädt den vollständigen Text eines konkreten Dokumentabschnitts oder einer PDF-Seite "
            "aus document_chunks inklusive ±window Nachbar-Chunks für Kontext."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {
                    "type": "string",
                    "description": "Eindeutige doc_id aus search_knowledge oder list_sources.",
                },
                "section_or_page": {
                    "type": ["string", "null"],
                    "description": "Abschnitt, Überschrift oder Seite (z. B. 'S. 521', '521', 'L10-L45').",
                },
                "chunk_index": {
                    "type": ["integer", "null"],
                    "description": "Optional direkter 0-basierter chunk_index (hat Vorrang vor section_or_page).",
                },
                "window": {
                    "type": "integer",
                    "description": "Anzahl Nachbar-Chunks vor und nach dem Ziel-Chunk (0–10, Standard: 1).",
                    "default": 1,
                    "minimum": 0,
                    "maximum": 10,
                },
            },
            "required": ["doc_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_stat_summary",
        "description": (
            "Liefert strukturierte Statistik-Kennzahlen der Wissenschaftsstadt Darmstadt aus "
            "stat_metrics (nach Thema und/oder Suchbegriff) sowie ergänzende Volltext-Treffer "
            "aus Statistik-Dokumenten (Kategorie 'statistik')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": ["string", "null"],
                    "description": "Optionaler Suchbegriff über Kennzahl, Thema, Gebiet oder Quelle.",
                },
                "topic": {
                    "type": ["string", "null"],
                    "description": "Optionaler Themenfilter (z. B. 'Bevölkerung', 'Wohnen', 'Haushalt').",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximale Anzahl Kennzahlen (1–200, Standard: 25).",
                    "default": 25,
                    "minimum": 1,
                    "maximum": 200,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_beteiligung_data",
        "description": (
            "Liefert Tabellenwerte aus den Darmstädter Beteiligungsberichten ab 2008 (HEAG): Bilanz, GuV und "
            "Kennzahlen je Gesellschaft als Zeitreihe, außerdem Beteiligungsverhältnisse, Organmitglieder, "
            "Zahlenspiegel sowie Zuschüsse, Ausschüttungen, Konzessionsabgaben und Bürgschaften der Stadt. "
            "Jeder Wert trägt Berichtsjahr und PDF-Seite."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "company": {
                    "type": ["string", "null"],
                    "description": "Name, früherer Name oder einheit_id (z. B. 'Klinikum Darmstadt GmbH'). Leer: Liste aller Gesellschaften.",
                },
                "metric": {
                    "type": ["string", "null"],
                    "description": "Kennzahl, z. B. 'Jahresergebnis', 'Umsatzerlöse', 'Eigenkapitalquote'. Leer: wichtigste Kennzahlen.",
                },
                "art": {
                    "type": "string",
                    "enum": list(BETEILIGUNG_ARTEN),
                    "description": "Tabelle (Standard: finanzen). Bei 'stadtbeziehungen' filtern company und metric Position und Tabelle.",
                    "default": "finanzen",
                },
                "year_from": {
                    "type": ["integer", "null"],
                    "description": "Erstes Jahr (Geschäftsjahr; bei eigentum, organe, zahlenspiegel Berichtsjahr).",
                },
                "year_to": {"type": ["integer", "null"], "description": "Letztes Jahr."},
                "limit": {
                    "type": "integer",
                    "description": "Maximale Zeilenzahl (1–500, Standard: 100).",
                    "default": 100,
                    "minimum": 1,
                    "maximum": 500,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_datasets",
        "description": (
            "Durchsucht den lokal gecachten Open-Data- und Geodatenkatalog Darmstadts (datasets_fts) "
            "nach Datensätzen und liefert Titel, Portal, Beschreibung, Tags, Lizenz und URL."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Suchbegriff(e) für Datensätze oder '*' zum Auflisten.",
                },
                "portal": {
                    "type": ["string", "null"],
                    "description": "Optionaler Portal-Filter (z. B. 'opendata' oder 'geodatenkatalog').",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximale Trefferanzahl (1–100, Standard: 15).",
                    "default": 15,
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sources",
        "description": (
            "Zeigt die Übersicht aller indexierten Kategorien (Dokument- und Chunk-Anzahl), "
            "den Sync-Status (sync_state) sowie die Dokumente aus documents "
            "(bei Angabe von category mit zusätzlichen Hash-/Zeitstempel-Details)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": ["string", "null"],
                    "description": "Optionale Kategorie für detaillierte Dokumentliste.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "reindex_knowledge",
        "description": (
            "Führt scripts/build_index.py auf der aktuellen Datenbank aus, um neue oder geänderte "
            "Dokumente neu zu indexieren, und liefert Build-Ausgabe sowie aktualisierte Bestandszahlen."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "description": "Bei true werden alle Dokumente unabhängig vom SHA-256-Hash neu aufgebaut.",
                    "default": False,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
]

RESOURCE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "uri": "darmstadt-data://sources",
        "name": "Quellenübersicht (darmstadt-data)",
        "description": "Übersicht aller indexierten Kategorien, Sync-Stände und Dokumente in data/darmstadt.db",
        "mimeType": "application/json",
    },
    {
        "uri": "darmstadt-data://program/chapters",
        "name": "Wahlprogramm 2026 – Kapitelstruktur",
        "description": "Kapitel- und Unterkapitelübersicht des optional eingebundenen Kommunalwahlprogramms",
        "mimeType": "application/json",
    },
    {
        "uri": "darmstadt-data://stats",
        "name": "Statistik-Themenübersicht",
        "description": "Verfügbare Themen und Beispiel-Kennzahlen aus stat_metrics",
        "mimeType": "application/json",
    },
]


# ---------------------------------------------------------------------------
# MCP JSON-RPC Server
# ---------------------------------------------------------------------------

class MCPServer:
    """Zustandsloser Dispatcher für MCP-JSON-RPC-Anfragen."""

    def __init__(self, db_path: Path, config_path: Path | None = None) -> None:
        self.db_path = db_path
        self.config_path = config_path or DEFAULT_CONFIG_PATH
        self.initialized = False

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(msg, dict):
            return self._error_response(None, -32600, "Invalid Request: JSON-Objekt erwartet")

        has_id = "id" in msg
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params")
        if params is None:
            params = {}

        if not isinstance(method, str):
            if has_id:
                return self._error_response(req_id, -32600, "Invalid Request: 'method' fehlt")
            return None

        # Notifications (keine Antwort senden)
        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method.startswith("notifications/"):
            return None

        # Falls eine Notification versehentlich ohne id kommt und unbekannt ist: ignorieren
        if not has_id:
            return None

        try:
            if method == "initialize":
                result = self._handle_initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "tools/call":
                result = self._handle_tools_call(params)
            elif method == "resources/list":
                result = {"resources": RESOURCE_DEFINITIONS}
            elif method == "resources/read":
                result = self._handle_resources_read(params)
            else:
                return self._error_response(req_id, -32601, f"Methode nicht gefunden: {method}")
        except ValueError as exc:
            return self._error_response(req_id, -32602, str(exc))
        except LookupError as exc:
            return self._error_response(req_id, -32002, str(exc))
        except Exception as exc:
            print(f"[darmstadt-data] Interner Fehler bei {method}: {exc}", file=sys.stderr)
            return self._error_response(req_id, -32603, f"Interner Serverfehler: {exc}")

        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        client_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        if client_ver in SUPPORTED_PROTOCOL_VERSIONS:
            proto_ver = client_ver
        else:
            proto_ver = "2024-11-05"
        return {
            "protocolVersion": proto_ver,
            "capabilities": {
                "tools": {},
                "resources": {},
            },
            "serverInfo": {
                "name": SERVER_NAME,
                "version": SERVER_VERSION,
            },
        }

    def _handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise ValueError("Parameter für 'tools/call' müssen ein Objekt sein.")
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("Parameter 'name' fehlt in 'tools/call'.")
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ValueError("Parameter 'arguments' muss ein Objekt sein.")

        try:
            payload = self._dispatch_tool(name, args)
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            return {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            }
        except Exception as exc:
            return {
                "content": [{"type": "text", "text": f"Fehler in Tool '{name}': {exc}"}],
                "isError": True,
            }

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "search_knowledge":
            return search_knowledge(
                self.db_path,
                query=args.get("query", ""),
                category=args.get("category"),
                limit=args.get("limit", 10),
            )
        if name == "search_program":
            return search_program(
                self.db_path,
                query=args.get("query", ""),
                chapter=args.get("chapter"),
                section_type=args.get("section_type"),
                limit=args.get("limit", 10),
            )
        if name == "get_document_section":
            return get_document_section(
                self.db_path,
                doc_id=args.get("doc_id", ""),
                section_or_page=args.get("section_or_page"),
                chunk_index=args.get("chunk_index"),
                window=args.get("window", 1),
            )
        if name == "get_stat_summary":
            return get_stat_summary(
                self.db_path,
                query=args.get("query"),
                topic=args.get("topic"),
                limit=args.get("limit", 25),
            )
        if name == "get_beteiligung_data":
            return get_beteiligung_data(
                self.db_path,
                company=args.get("company"),
                metric=args.get("metric"),
                art=args.get("art", "finanzen"),
                year_from=args.get("year_from"),
                year_to=args.get("year_to"),
                limit=args.get("limit", 100),
            )
        if name == "search_datasets":
            return search_datasets(
                self.db_path,
                query=args.get("query", ""),
                portal=args.get("portal"),
                limit=args.get("limit", 15),
            )
        if name == "list_sources":
            return list_sources(
                self.db_path,
                category=args.get("category"),
            )
        if name == "reindex_knowledge":
            force = args.get("force", False)
            if force is None:
                force = False
            return reindex_knowledge(self.db_path, force=force, config_path=self.config_path)

        raise ValueError(f"Unbekanntes Tool: {name}")

    def _handle_resources_read(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise ValueError("Parameter für 'resources/read' müssen ein Objekt sein.")
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise ValueError("Parameter 'uri' fehlt in 'resources/read'.")

        # Auch bestehende Overlay-Clients können ihre Ressourcen weiter lesen.
        uri = uri.replace("volt-stavo://", "darmstadt-data://", 1)
        if uri == "darmstadt-data://sources":
            data = list_sources(self.db_path)
        elif uri == "darmstadt-data://program/chapters":
            data = get_program_chapters(self.db_path)
        elif uri == "darmstadt-data://stats":
            data = get_stat_summary(self.db_path, limit=25)
        else:
            raise LookupError(f"Unbekannte Resource-URI: {uri}")

        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": json.dumps(data, ensure_ascii=False, indent=2),
                }
            ]
        }

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": code,
                "message": message,
            },
        }


# ---------------------------------------------------------------------------
# Auto-Framing Stdio Transport
# ---------------------------------------------------------------------------

def _read_exact(stream: Any, length: int) -> bytes:
    buf = bytearray()
    while len(buf) < length:
        chunk = stream.read(length - len(buf))
        if not chunk:
            raise EOFError("Unerwartetes EOF beim Lesen des Content-Length-Bodys.")
        buf.extend(chunk)
    return bytes(buf)


def read_stdio_message(in_stream: Any) -> tuple[str | None, str]:
    """Liest genau eine Nachricht von stdin.buffer und erkennt das Framing automatisch.

    Rückgabe: (raw_json_str | None bei EOF, framing: 'newline' | 'content-length')
    """
    while True:
        first_line = in_stream.readline()
        if not first_line:
            return None, "newline"
        stripped = first_line.strip()
        if not stripped:
            continue
        break

    if stripped.startswith((b"{", b"[")):
        return stripped.decode("utf-8", errors="replace"), "newline"

    headers: dict[str, str] = {}
    line = first_line
    while True:
        text_line = line.decode("ascii", errors="replace").strip()
        if not text_line:
            break
        if ":" in text_line:
            key, val = text_line.split(":", 1)
            headers[key.strip().lower()] = val.strip()
        else:
            # Kein gültiger Header -> als fehlerhafte Newline-Zeile behandeln
            return text_line, "newline"

        line = in_stream.readline()
        if not line:
            return None, "content-length"

    if "content-length" not in headers:
        raise ValueError("Header-Block ohne 'Content-Length'.")
    content_length = int(headers["content-length"])
    if content_length < 0:
        raise ValueError(f"Ungültige Content-Length: {content_length}")
    body = _read_exact(in_stream, content_length)
    return body.decode("utf-8", errors="replace"), "content-length"


def write_stdio_message(out_stream: Any, payload: dict[str, Any], framing: str) -> None:
    """Schreibt eine JSON-RPC-Antwort im erkannten Framing auf stdout.buffer."""
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framing == "content-length":
        header = f"Content-Length: {len(body_bytes)}\r\n\r\n".encode("ascii")
        out_stream.write(header + body_bytes)
    else:
        out_stream.write(body_bytes + b"\n")
    out_stream.flush()


def run_stdio_server(db_path: Path, config_path: Path | None = None) -> int:
    """Hauptschleife des stdio-MCP-Servers."""
    server = MCPServer(db_path=db_path, config_path=config_path)
    in_stream = sys.stdin.buffer
    out_stream = sys.stdout.buffer

    while True:
        framing = "newline"
        try:
            raw_text, framing = read_stdio_message(in_stream)
        except EOFError:
            break
        except Exception as exc:
            print(f"[darmstadt-data] Framing-Fehler: {exc}", file=sys.stderr)
            err = MCPServer._error_response(None, -32700, f"Parse/Framing-Fehler: {exc}")
            write_stdio_message(out_stream, err, framing)
            continue

        if raw_text is None:
            break

        try:
            msg = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            err = MCPServer._error_response(None, -32700, f"Parse error: {exc}")
            write_stdio_message(out_stream, err, framing)
            continue

        # Unterstützung für optionale JSON-RPC-Batches sowie Einzelobjekte
        if isinstance(msg, list):
            if not msg:
                write_stdio_message(
                    out_stream,
                    MCPServer._error_response(None, -32600, "Invalid Request: Leerer Batch"),
                    framing,
                )
                continue
            responses = []
            for item in msg:
                resp = server.handle_message(item)
                if resp is not None:
                    responses.append(resp)
            if responses:
                batch_bytes = json.dumps(responses, ensure_ascii=False).encode("utf-8")
                if framing == "content-length":
                    header = f"Content-Length: {len(batch_bytes)}\r\n\r\n".encode("ascii")
                    out_stream.write(header + batch_bytes)
                else:
                    out_stream.write(batch_bytes + b"\n")
                out_stream.flush()
            continue

        resp = server.handle_message(msg)
        if resp is not None:
            write_stdio_message(out_stream, resp, framing)

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Lokaler MCP-Server 'darmstadt-data' (stdio) auf data/darmstadt.db"
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Pfad zur SQLite-Datenbank (Default: $DARMSTADT_DB / $VOLT_STAVO_DB oder data/darmstadt.db)",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Pfad zur sources.yaml (Default: $DARMSTADT_CONFIG oder sources.yaml)",
    )
    args = parser.parse_args(argv)
    db_path = resolve_db_path(args.db)
    config_path = resolve_config_path(args.config)
    return run_stdio_server(db_path, config_path=config_path)


if __name__ == "__main__":
    raise SystemExit(main())
