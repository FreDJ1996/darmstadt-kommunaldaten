#!/usr/bin/env python3
"""Build and incrementally update the local SQLite + FTS5 knowledge index for darmstadt-kommunaldaten."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = REPO_ROOT / "data" / "darmstadt.db"
DEFAULT_CONFIG_PATH = REPO_ROOT / "sources.yaml"

MAX_TEXT_CHUNK_CHARS = 3600
CSV_ROWS_PER_CHUNK = 50
PDF_TIMEOUT_SECONDS = 90
PDF_PAGE_FALLBACK_TIMEOUT_SECONDS = 5

LOG = logging.getLogger("build_index")

SCHEMA_SQL = """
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
"""


@dataclass
class ChunkRecord:
    section_or_page: str
    content: str


@dataclass
class ProgramItemRecord:
    chapter: str
    subchapter: str
    section_type: str
    title: str
    line_range: str
    content: str
    sub_index: int = 0


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def is_excluded(rel_posix: str, exclude_patterns: list[str]) -> bool:
    pure = PurePosixPath(rel_posix)
    for pat in exclude_patterns:
        pat_norm = pat.lstrip("./")
        if pure.full_match(pat_norm):
            return True
        if pat_norm.endswith("/**"):
            prefix = pat_norm[:-3]
            if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
                return True
    return False


def normalize_spaces(text: str) -> str:
    return (
        text.replace("\x00", "")
        .replace("\xa0", " ")
        .replace("\u202f", " ")
        .replace("\u2009", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
    )


def clean_text_block(text: str) -> str:
    text = normalize_spaces(text)
    lines = [ln.rstrip() for ln in text.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def clean_markdown_escapes(text: str) -> str:
    return normalize_spaces(text).replace("\\.", ".").replace("\\-", "-").strip()


def extract_frontmatter(lines: list[str]) -> tuple[dict[str, Any], int]:
    """Parse optional YAML frontmatter starting on line 1; return (meta, body_start_idx_0based)."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    for idx in range(1, min(len(lines), 80)):
        if lines[idx].strip() == "---":
            raw_yaml = "\n".join(lines[1:idx])
            try:
                parsed = yaml.safe_load(raw_yaml)
                if isinstance(parsed, dict):
                    return parsed, idx + 1
            except yaml.YAMLError:
                return {}, 0
            return {}, idx + 1
    return {}, 0


def infer_date_from_path_or_text(rel_posix: str, text: str, meta: dict[str, Any]) -> str | None:
    for key in ("published_date", "date", "datum"):
        val = meta.get(key)
        if val:
            return str(val).strip()
    stem = Path(rel_posix).name
    m_prefix = re.match(r"^(\d{4}-\d{2}-\d{2})[_-]", stem)
    if m_prefix:
        return m_prefix.group(1)
    m_datum = re.search(r"\*\*Datum:\*\*\s*(\d{2})\.(\d{2})\.(\d{4})", text[:2000])
    if m_datum:
        d, mo, y = m_datum.groups()
        return f"{y}-{mo}-{d}"
    return None


def infer_title_from_filename(rel_posix: str) -> str:
    stem = Path(rel_posix).stem
    if stem.endswith(".docx"):
        stem = stem[:-5]
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", stem)
    return stem.replace("_", " ").strip()


def split_lines_by_char_budget(
    lines: list[str],
    start_line_1based: int,
    max_chars: int = MAX_TEXT_CHUNK_CHARS,
) -> list[tuple[int, int, str]]:
    """Split a block of lines at blank-line/line boundaries while preserving 1-based line ranges."""
    chunks: list[tuple[int, int, str]] = []
    cur_lines: list[str] = []
    cur_start = start_line_1based
    cur_len = 0

    for offset, line in enumerate(lines):
        lineno = start_line_1based + offset
        line_len = len(line) + 1

        if cur_lines and cur_len + line_len > max_chars and line.strip() == "":
            body = clean_text_block("\n".join(cur_lines))
            if body:
                chunks.append((cur_start, lineno - 1, body))
            cur_lines = []
            cur_start = lineno + 1
            cur_len = 0
            continue

        if cur_lines and cur_len + line_len > max_chars * 1.35:
            body = clean_text_block("\n".join(cur_lines))
            if body:
                chunks.append((cur_start, lineno - 1, body))
            cur_lines = [line]
            cur_start = lineno
            cur_len = line_len
            continue

        if not cur_lines and line.strip() == "":
            cur_start = lineno + 1
            continue

        cur_lines.append(line)
        cur_len += line_len

    if cur_lines:
        end_line = start_line_1based + len(lines) - 1
        body = clean_text_block("\n".join(cur_lines))
        if body:
            chunks.append((cur_start, end_line, body))
    return chunks


def parse_markdown_file(
    path: Path,
    rel_posix: str,
    title_override: str | None = None,
    date_override: str | None = None,
) -> tuple[str, str | None, int, list[ChunkRecord]]:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    lines = raw.splitlines()
    meta, body_start_idx = extract_frontmatter(lines)

    first_h1: str | None = None
    in_fence = False
    headings_stack: list[tuple[int, str]] = []
    sections: list[tuple[str, int, int, list[str]]] = []

    cur_label = "Einleitung"
    cur_start = 1
    cur_lines: list[str] = []

    # Include frontmatter description/name in initial lines so metadata is searchable
    if body_start_idx > 0:
        cur_lines.extend(lines[:body_start_idx])

    for idx in range(body_start_idx, len(lines)):
        lineno = idx + 1
        line = lines[idx]
        stripped = line.strip()

        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            cur_lines.append(line)
            continue

        if not in_fence:
            m_head = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
            if m_head:
                level = len(m_head.group(1))
                heading_text = clean_markdown_escapes(re.sub(r"\s+#+$", "", m_head.group(2)))
                if level == 1 and first_h1 is None:
                    first_h1 = heading_text

                # Flush previous section if it has non-empty content beyond bare subheaders
                prev_body = clean_text_block("\n".join(cur_lines))
                if prev_body:
                    sections.append((cur_label, cur_start, lineno - 1, cur_lines))

                while headings_stack and headings_stack[-1][0] >= level:
                    headings_stack.pop()
                headings_stack.append((level, heading_text))

                cur_label = " > ".join(h for _, h in headings_stack)
                cur_start = lineno
                cur_lines = [line]
                continue

        cur_lines.append(line)

    prev_body = clean_text_block("\n".join(cur_lines))
    if prev_body:
        sections.append((cur_label, cur_start, len(lines), cur_lines))

    # Merge tiny header-only sections into the following section if empty except the heading line
    merged_sections: list[tuple[str, int, int, list[str]]] = []
    pending_header_lines: list[str] | None = None
    pending_start: int | None = None
    for label, s_start, s_end, s_lines in sections:
        non_heading = [
            ln for ln in s_lines if ln.strip() and not re.match(r"^#{1,3}\s+", ln)
        ]
        if not non_heading and len(s_lines) <= 2:
            if pending_start is None:
                pending_start = s_start
                pending_header_lines = list(s_lines)
            else:
                pending_header_lines.extend(s_lines)
            continue
        if pending_header_lines is not None and pending_start is not None:
            s_lines = pending_header_lines + s_lines
            s_start = pending_start
            pending_header_lines = None
            pending_start = None
        merged_sections.append((label, s_start, s_end, s_lines))

    if pending_header_lines is not None and pending_start is not None:
        merged_sections.append(
            (sections[-1][0], pending_start, len(lines), pending_header_lines)
        )

    chunks: list[ChunkRecord] = []
    for label, s_start, s_end, s_lines in merged_sections:
        raw_block = "\n".join(s_lines)
        if len(raw_block) <= MAX_TEXT_CHUNK_CHARS:
            cleaned = clean_text_block(raw_block)
            if cleaned:
                chunks.append(
                    ChunkRecord(section_or_page=f"{label} (L{s_start}-L{s_end})", content=cleaned)
                )
        else:
            parts = split_lines_by_char_budget(s_lines, s_start, MAX_TEXT_CHUNK_CHARS)
            for p_idx, (p_start, p_end, p_body) in enumerate(parts, start=1):
                suffix = f"Teil {p_idx}/{len(parts)}, " if len(parts) > 1 else ""
                chunks.append(
                    ChunkRecord(
                        section_or_page=f"{label} ({suffix}L{p_start}-L{p_end})",
                        content=p_body,
                    )
                )

    if not chunks and clean_text_block(raw):
        chunks.append(
            ChunkRecord(
                section_or_page=f"L1-L{len(lines)}",
                content=clean_text_block(raw)[:MAX_TEXT_CHUNK_CHARS],
            )
        )

    title = title_override
    if not title:
        fm_title = meta.get("title") or meta.get("name")
        if fm_title and first_h1 and str(fm_title).lower() in first_h1.lower():
            title = first_h1
        elif fm_title:
            title = f"{fm_title} – {first_h1}" if first_h1 else str(fm_title)
        elif first_h1:
            title = first_h1
        else:
            title = infer_title_from_filename(rel_posix)

        # Enrich generic Anfrage titles with **Thema:** if present
        m_thema = re.search(r"\*\*Thema:\*\*\s*(.+)", raw[:1500])
        if m_thema and "anfrage" in title.lower():
            thema_short = m_thema.group(1).strip()
            if len(thema_short) > 120:
                thema_short = thema_short[:117] + "..."
            title = f"{title}: {thema_short}"

    published_date = date_override or infer_date_from_path_or_text(rel_posix, raw, meta)
    return title, published_date, len(chunks), chunks


def parse_plain_text_file(
    path: Path,
    rel_posix: str,
    title_override: str | None = None,
) -> tuple[str, str | None, int, list[ChunkRecord]]:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    lines = raw.splitlines()
    parts = split_lines_by_char_budget(lines, 1, MAX_TEXT_CHUNK_CHARS)
    chunks = [
        ChunkRecord(section_or_page=f"L{s}-L{e}", content=body) for s, e, body in parts
    ]
    title = title_override or infer_title_from_filename(rel_posix)
    published_date = infer_date_from_path_or_text(rel_posix, raw, {})
    return title, published_date, len(chunks), chunks


def parse_csv_file(
    path: Path,
    rel_posix: str,
    title_override: str | None = None,
) -> tuple[str, str | None, int, list[ChunkRecord]]:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    lines = [ln.rstrip() for ln in raw.splitlines() if ln.strip()]
    chunks: list[ChunkRecord] = []
    if lines:
        header = lines[0]
        if len(lines) == 1:
            chunks.append(ChunkRecord(section_or_page="Zeilen L1-L1", content=header))
        else:
            idx = 1
            while idx < len(lines):
                batch = lines[idx : idx + CSV_ROWS_PER_CHUNK]
                start_ln = idx + 1
                end_ln = idx + len(batch)
                body = "\n".join([header, *batch])
                chunks.append(
                    ChunkRecord(section_or_page=f"Zeilen L{start_ln}-L{end_ln}", content=body)
                )
                idx += CSV_ROWS_PER_CHUNK
    title = title_override or infer_title_from_filename(rel_posix)
    published_date = infer_date_from_path_or_text(rel_posix, raw, {})
    return title, published_date, len(chunks), chunks


def parse_json_file(
    path: Path,
    rel_posix: str,
    title_override: str | None = None,
) -> tuple[str, str | None, int, list[ChunkRecord]]:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    try:
        parsed = json.loads(raw)
        formatted = json.dumps(parsed, ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        return parse_plain_text_file(path, rel_posix, title_override=title_override)

    lines = formatted.splitlines()
    parts = split_lines_by_char_budget(lines, 1, MAX_TEXT_CHUNK_CHARS)
    chunks = [
        ChunkRecord(section_or_page=f"JSON L{s}-L{e}", content=body)
        for s, e, body in parts
    ]
    title = title_override or infer_title_from_filename(rel_posix)
    published_date = infer_date_from_path_or_text(rel_posix, raw, {})
    return title, published_date, len(chunks), chunks


def parse_wahlprogramm(
    path: Path,
    title_override: str | None = None,
    date_override: str | None = None,
) -> tuple[str, str | None, int, list[ChunkRecord], list[ProgramItemRecord]]:
    """Specialized parser for optional municipal election programs."""
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    lines = raw.splitlines()

    chapter_re = re.compile(r"^\*{0,2}(\d+)\\?\.\s+([A-ZÄÖÜ][A-ZÄÖÜ\s,&\-]+?)\*{0,2}\s*$")
    subchapter_re = re.compile(r"^(\d+\.\d+)\s+(.+?)\s*$")
    bold_standalone_re = re.compile(r"^\*\*(?!\*)(.+?)(?<!\*)\*\*,?\s*$")

    # Locate line 1 of Chapter 1 and **Inhalt** TOC line
    toc_line: int | None = None
    ch1_line: int | None = None
    for idx, line in enumerate(lines, start=1):
        s = clean_markdown_escapes(line)
        if toc_line is None and s == "**Inhalt**":
            toc_line = idx
        if ch1_line is None and chapter_re.match(line.strip()):
            ch1_line = idx
            break

    chunks: list[ChunkRecord] = []
    program_items: list[ProgramItemRecord] = []

    # Intro chunk before TOC (or before chapter 1)
    intro_end = (toc_line - 1) if toc_line else ((ch1_line - 1) if ch1_line else len(lines))
    intro_lines: list[str] = []
    intro_start: int | None = None
    for lineno in range(1, intro_end + 1):
        raw_ln = lines[lineno - 1]
        if raw_ln.strip().startswith("![][") or re.match(r"^\[image\d+\]:\s*<data:", raw_ln.strip()):
            continue
        if intro_start is None and raw_ln.strip():
            intro_start = lineno
        if intro_start is not None:
            intro_lines.append(clean_markdown_escapes(raw_ln))

    intro_body = clean_text_block("\n".join(intro_lines))
    if intro_body and intro_start is not None:
        chunks.append(
            ChunkRecord(
                section_or_page=f"Einleitung (L{intro_start}-L{intro_end})",
                content=intro_body,
            )
        )

    if ch1_line is None:
        raise ValueError(f"Keine Kapitelstruktur im Wahlprogramm gefunden: {path}")

    current_chapter = ""
    current_subchapter = ""
    current_section_type: str | None = None
    current_title = ""
    block_lines: list[str] = []
    block_start_line: int | None = None
    block_end_line: int | None = None
    in_masznahmen_container = False
    pkg_counter_in_subchapter = 0

    def flush_block() -> None:
        nonlocal block_lines, block_start_line, block_end_line, pkg_counter_in_subchapter
        if (
            not current_chapter
            or not current_subchapter
            or not current_section_type
            or block_start_line is None
            or block_end_line is None
        ):
            block_lines = []
            block_start_line = None
            block_end_line = None
            return

        # Trim leading/trailing empty lines while keeping accurate line range
        s_line = block_start_line
        e_line = block_end_line
        trimmed = list(block_lines)
        while trimmed and not trimmed[0].strip():
            trimmed.pop(0)
            s_line += 1
        while trimmed and not trimmed[-1].strip():
            trimmed.pop()
            e_line -= 1

        body = clean_text_block("\n".join(trimmed))
        if body:
            line_range = f"L{s_line}-L{e_line}"
            if current_section_type == "Maßnahmenpaket":
                pkg_counter_in_subchapter += 1
                sub_idx = pkg_counter_in_subchapter
                chunk_sec = (
                    f"{current_subchapter} | Maßnahmenpaket {sub_idx}: "
                    f"{current_title} ({line_range})"
                )
            else:
                sub_idx = 0
                chunk_sec = f"{current_subchapter} | {current_section_type} ({line_range})"

            item = ProgramItemRecord(
                chapter=current_chapter,
                subchapter=current_subchapter,
                section_type=current_section_type,
                title=current_title,
                line_range=line_range,
                content=body,
                sub_index=sub_idx,
            )
            program_items.append(item)
            chunks.append(ChunkRecord(section_or_page=chunk_sec, content=body))

        block_lines = []
        block_start_line = None
        block_end_line = None

    for lineno in range(ch1_line, len(lines) + 1):
        raw_ln = lines[lineno - 1]
        stripped = raw_ln.strip()

        # Skip base64 image payloads at end of file
        if re.match(r"^\[image\d+\]:\s*<data:", stripped) or stripped.startswith("![]["):
            continue

        # 1. Chapter heading (e.g. **1\. ÖFFENTLICHES LEBEN** or 4\. HAUSHALT...)
        m_chap = chapter_re.match(stripped)
        if m_chap:
            flush_block()
            chap_num = m_chap.group(1)
            chap_name = clean_markdown_escapes(m_chap.group(2))
            current_chapter = f"{chap_num}. {chap_name}"
            current_subchapter = ""
            current_section_type = None
            in_masznahmen_container = False
            continue

        # Skip chapter italic motto lines between chapter heading and first subchapter
        if current_chapter and not current_subchapter:
            m_sub = subchapter_re.match(clean_markdown_escapes(stripped))
            if not m_sub:
                continue

        # 2. Subchapter heading (e.g. 1.1 Mobilität)
        cleaned_stripped = clean_markdown_escapes(stripped)
        m_sub = subchapter_re.match(cleaned_stripped)
        if m_sub and not stripped.startswith("[") and not stripped.startswith("*"):
            flush_block()
            current_subchapter = f"{m_sub.group(1)} {m_sub.group(2).strip()}"
            current_section_type = None
            in_masznahmen_container = False
            pkg_counter_in_subchapter = 0
            continue

        # 3. Standalone bold headers inside a subchapter
        m_bold = bold_standalone_re.match(stripped)
        if m_bold and current_subchapter:
            inner = clean_markdown_escapes(m_bold.group(1)).rstrip(",").strip()
            inner_lower = inner.lower()

            if inner_lower == "ausgangslage":
                flush_block()
                current_section_type = "Ausgangslage"
                current_title = f"{current_subchapter} – Ausgangslage"
                in_masznahmen_container = False
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

            if inner_lower == "vision 2036":
                flush_block()
                current_section_type = "Vision 2036"
                current_title = f"{current_subchapter} – Vision 2036"
                in_masznahmen_container = False
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

            if inner_lower == "maßnahmenpakete":
                flush_block()
                current_section_type = None
                in_masznahmen_container = True
                continue

            if inner_lower in ("best-practices", "best-practice"):
                flush_block()
                current_section_type = "Best-Practices"
                current_title = f"{current_subchapter} – Best-Practices"
                in_masznahmen_container = False
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

            if inner_lower == "wirkung & kpis":
                flush_block()
                current_section_type = "Wirkung & KPIs"
                current_title = f"{current_subchapter} – Wirkung & KPIs"
                in_masznahmen_container = False
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

            if inner_lower == "unsere projekte":
                flush_block()
                current_section_type = "Unsere Projekte"
                current_title = f"{current_subchapter} – Unsere Projekte"
                in_masznahmen_container = False
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

            # Inside Maßnahmenpakete, any standalone bold heading that is NOT "Volt setzt sich..." starts a new package
            if in_masznahmen_container and not inner_lower.startswith("volt setzt sich"):
                flush_block()
                current_section_type = "Maßnahmenpaket"
                current_title = inner
                block_start_line = lineno
                block_end_line = lineno
                block_lines = [clean_markdown_escapes(raw_ln)]
                continue

        # Regular content line inside an active block
        if current_section_type is not None:
            if block_start_line is None:
                block_start_line = lineno
            block_end_line = lineno
            block_lines.append(clean_markdown_escapes(raw_ln))

    flush_block()

    title = title_override or "Kommunalwahlprogramm"
    published_date = date_override or "2026-03-15"
    return title, published_date, len(chunks), chunks, program_items


def get_pdf_page_count(pdf_path: Path) -> int | None:
    try:
        res = subprocess.run(
            ["pdfinfo", str(pdf_path)],
            capture_output=True,
            timeout=15,
            check=False,
        )
        if res.returncode == 0:
            info = res.stdout.decode("utf-8", errors="replace")
            m = re.search(r"^Pages:\s*(\d+)", info, flags=re.MULTILINE)
            if m:
                return int(m.group(1))
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def extract_pdf_page_by_page(
    pdf_path: Path, rel_posix: str
) -> tuple[int, list[ChunkRecord], list[int]]:
    total_pages = get_pdf_page_count(pdf_path) or 0
    chunks: list[ChunkRecord] = []
    timed_out_pages: list[int] = []
    if total_pages <= 0:
        return 0, chunks, timed_out_pages

    for page_num in range(1, total_pages + 1):
        try:
            res = subprocess.run(
                ["pdftotext", "-f", str(page_num), "-l", str(page_num), str(pdf_path), "-"],
                capture_output=True,
                timeout=PDF_PAGE_FALLBACK_TIMEOUT_SECONDS,
                check=False,
            )
            if res.returncode == 0:
                txt = clean_text_block(res.stdout.decode("utf-8", errors="replace"))
                if txt:
                    chunks.append(ChunkRecord(section_or_page=f"S. {page_num}", content=txt))
        except subprocess.TimeoutExpired:
            timed_out_pages.append(page_num)
            LOG.warning("Seiten-Fallback Timeout bei %s S. %d", rel_posix, page_num)
        except OSError as exc:
            LOG.warning("Seiten-Fallback Fehler bei %s S. %d: %s", rel_posix, page_num, exc)
            break

    return total_pages, chunks, timed_out_pages


def extract_pdf_chunks(
    pdf_path: Path,
    rel_posix: str,
    title: str,
    category: str,
    transcript_path: str | None = None,
    official_url: str | None = None,
) -> tuple[int, list[ChunkRecord]]:
    total_pages = 0
    chunks: list[ChunkRecord] = []
    timed_out_pages: list[int] = []
    extraction_error: str | None = None

    try:
        res = subprocess.run(
            ["pdftotext", str(pdf_path), "-"],
            capture_output=True,
            timeout=PDF_TIMEOUT_SECONDS,
            check=False,
        )
        if res.returncode != 0:
            err_msg = res.stderr.decode("utf-8", errors="replace").strip()
            extraction_error = f"pdftotext Exit-Code {res.returncode}: {err_msg}"
            LOG.warning("PDF-Extraktionsfehler bei %s: %s", rel_posix, extraction_error)
            total_pages = get_pdf_page_count(pdf_path) or 0
        else:
            raw_text = res.stdout.decode("utf-8", errors="replace").replace("\x00", "")
            raw_pages = raw_text.split("\x0c")
            if raw_pages and raw_pages[-1] == "":
                raw_pages.pop()
            total_pages = len(raw_pages)
            if total_pages == 0:
                total_pages = get_pdf_page_count(pdf_path) or 0
            for idx, page_raw in enumerate(raw_pages, start=1):
                cleaned = clean_text_block(page_raw)
                if cleaned:
                    chunks.append(ChunkRecord(section_or_page=f"S. {idx}", content=cleaned))

    except subprocess.TimeoutExpired:
        LOG.warning(
            "pdftotext Timeout (>%ds) bei %s — versuche seitenweisen Fallback",
            PDF_TIMEOUT_SECONDS,
            rel_posix,
        )
        total_pages, chunks, timed_out_pages = extract_pdf_page_by_page(pdf_path, rel_posix)
        if timed_out_pages:
            note = (
                f"[Hinweis: Extraktion für Seite(n) {', '.join(map(str, timed_out_pages))} "
                f"von '{title}' ({rel_posix}) wegen Timeout übersprungen.]"
            )
            chunks.append(ChunkRecord(section_or_page="Hinweis (Timeout-Seiten)", content=note))
    except OSError as exc:
        extraction_error = str(exc)
        LOG.warning("OS-Fehler bei PDF %s: %s", rel_posix, exc)

    # Pure image scan or failed extraction: add an informative metadata chunk so the doc remains discoverable
    if not chunks:
        parts = [
            f"Dokument: {title}",
            f"Kategorie: {category}",
            f"Pfad: {rel_posix}",
        ]
        if total_pages:
            parts.append(f"Seitenanzahl: {total_pages}")
        if extraction_error:
            parts.append(f"Hinweis: PDF-Textextraktion fehlgeschlagen ({extraction_error}).")
        else:
            parts.append(
                "Hinweis: Dieses PDF ist ein Bild-Scan ohne eingebetteten OCR-Textlayer."
            )
        if transcript_path:
            parts.append(f"Volltext-Transkript verfügbar in: {transcript_path}")
        if official_url:
            parts.append(f"Amtliche Quelle: {official_url}")
        chunks.append(ChunkRecord(section_or_page="Hinweis (Bild-Scan)", content="\n".join(parts)))

    return total_pages, chunks


def load_satzung_metadata(repo_root: Path, metadata_rel: str | None) -> dict[str, dict[str, Any]]:
    if not metadata_rel:
        return {}
    meta_path = repo_root / metadata_rel
    if not meta_path.is_file():
        return {}
    try:
        entries = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOG.warning("Konnte Satzungs-Metadaten %s nicht laden: %s", meta_path, exc)
        return {}

    base_dir = meta_path.parent.relative_to(repo_root).as_posix()
    mapping: dict[str, dict[str, Any]] = {}
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("datei"):
                continue
            rel = f"{base_dir}/{entry['datei'].lstrip('/')}"
            mapping[rel] = entry
    return mapping


def format_satzung_title(entry: dict[str, Any], rel_posix: str) -> str:
    nummer = str(entry.get("nummer", "")).strip()
    titel = str(entry.get("titel", "")).strip().replace("_", " ")
    kategorie = str(entry.get("kategorie", "")).strip()
    if not titel:
        titel = infer_title_from_filename(rel_posix)
    prefix = f"Nr. {nummer}: " if nummer else ""
    suffix = f" ({kategorie})" if kategorie else ""
    return f"{prefix}{titel}{suffix}"


def delete_document_rows(conn: sqlite3.Connection, doc_id: str) -> None:
    conn.execute(
        "DELETE FROM document_chunks_fts WHERE rowid IN (SELECT chunk_id FROM document_chunks WHERE doc_id = ?)",
        (doc_id,),
    )
    conn.execute("DELETE FROM document_chunks WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))


def insert_document_and_chunks(
    conn: sqlite3.Connection,
    doc_id: str,
    category: str,
    title: str,
    source_path: str,
    published_date: str | None,
    page_or_section_count: int,
    sha256_hex: str,
    indexed_at_iso: str,
    chunks: list[ChunkRecord],
) -> None:
    delete_document_rows(conn, doc_id)
    conn.execute(
        """
        INSERT INTO documents (
            doc_id, category, title, source_path, published_date,
            page_or_section_count, sha256, indexed_at_iso
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc_id,
            category,
            title,
            source_path,
            published_date,
            page_or_section_count,
            sha256_hex,
            indexed_at_iso,
        ),
    )
    for idx, chunk in enumerate(chunks):
        cur = conn.execute(
            """
            INSERT INTO document_chunks (
                doc_id, chunk_index, category, title, section_or_page, content
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (doc_id, idx, category, title, chunk.section_or_page, chunk.content),
        )
        conn.execute(
            """
            INSERT INTO document_chunks_fts (
                rowid, doc_id, chunk_index, category, title, section_or_page, content
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (cur.lastrowid, doc_id, idx, category, title, chunk.section_or_page, chunk.content),
        )


def replace_program_items(conn: sqlite3.Connection, items: list[ProgramItemRecord]) -> None:
    conn.execute("DELETE FROM program_items_fts")
    conn.execute("DELETE FROM program_items")
    for item in items:
        cur = conn.execute(
            """
            INSERT INTO program_items (
                chapter, subchapter, section_type, title, line_range, content
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                item.chapter,
                item.subchapter,
                item.section_type,
                item.title,
                item.line_range,
                item.content,
            ),
        )
        conn.execute(
            """
            INSERT INTO program_items_fts (
                rowid, item_id, chapter, subchapter, section_type, title, content
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cur.lastrowid,
                cur.lastrowid,
                item.chapter,
                item.subchapter,
                item.section_type,
                item.title,
                item.content,
            ),
        )


def _extract_json_records(data: Any, wrapper_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for key in wrapper_keys:
            val = data.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
    return []


def sync_metrics_file(
    conn: sqlite3.Connection,
    repo_root: Path,
    metrics_rel: str | None,
    force: bool,
    now_iso: str,
) -> tuple[int, str]:
    if not metrics_rel:
        return 0, "keine metrics_file konfiguriert"
    metrics_path = repo_root / metrics_rel
    if not metrics_path.is_file():
        conn.execute("DELETE FROM stat_metrics")
        return 0, f"{metrics_rel} nicht vorhanden"

    file_hash = sha256_file(metrics_path)
    doc_id = Path(metrics_rel).as_posix()
    existing = conn.execute(
        "SELECT sha256 FROM documents WHERE doc_id = ?", (doc_id,)
    ).fetchone()
    if not force and existing and existing[0] == file_hash:
        cnt = conn.execute("SELECT COUNT(*) FROM stat_metrics").fetchone()[0]
        return cnt, f"unverändert ({cnt} Kennzahlen)"

    raw = metrics_path.read_text(encoding="utf-8", errors="replace")
    parsed = json.loads(raw)
    records = _extract_json_records(parsed, ("metrics", "items", "data", "kennzahlen"))

    conn.execute("DELETE FROM stat_metrics")
    by_topic: dict[str, list[str]] = {}
    inserted = 0

    for idx, rec in enumerate(records):
        topic = str(rec.get("topic") or rec.get("thema") or "Allgemein").strip()
        label = str(rec.get("label") or rec.get("name") or rec.get("bezeichnung") or f"Kennzahl {idx + 1}").strip()
        period = str(rec.get("period") or rec.get("jahr") or rec.get("stichtag") or "").strip()
        value = str(rec.get("value") if rec.get("value") is not None else rec.get("wert", "")).strip()
        unit = rec.get("unit") or rec.get("einheit")
        area = str(rec.get("area") or rec.get("stadtteil") or rec.get("raum") or "Gesamtstadt").strip()
        source_doc = rec.get("source_doc") or rec.get("source_doc_id") or rec.get("source") or doc_id
        notes = rec.get("notes") or rec.get("hinweis")
        metric_id = str(
            rec.get("metric_id")
            or rec.get("id")
            or hashlib.sha1(f"{topic}|{label}|{period}|{area}|{idx}".encode("utf-8")).hexdigest()[:16]
        )

        conn.execute(
            """
            INSERT OR REPLACE INTO stat_metrics (
                metric_id, topic, label, period, value, unit, area, source_doc, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                metric_id,
                topic,
                label,
                period,
                value,
                str(unit).strip() if unit is not None else None,
                area,
                str(source_doc).strip() if source_doc is not None else None,
                str(notes).strip() if notes is not None else None,
            ),
        )
        inserted += 1

        unit_str = f" {unit}" if unit else ""
        note_str = f" ({notes})" if notes else ""
        line = f"- **{label}** [{area}, {period}]: {value}{unit_str}{note_str} *(Quelle: {source_doc})*"
        by_topic.setdefault(topic, []).append(line)

    # Add thematic searchable chunks if kennzahlen_darmstadt.md doesn't exist or lacks those labels
    kennzahlen_md = metrics_path.parent / "kennzahlen_darmstadt.md"
    kennzahlen_text = (
        kennzahlen_md.read_text(encoding="utf-8", errors="replace").lower()
        if kennzahlen_md.is_file()
        else ""
    )

    chunks: list[ChunkRecord] = []
    for topic, lines in sorted(by_topic.items()):
        if kennzahlen_text and all(
            (ln.split("**")[1].lower() in kennzahlen_text) for ln in lines if "**" in ln
        ):
            continue
        body_lines: list[str] = [f"## Statistik-Kennzahlen: {topic}", ""]
        part_idx = 1
        for line in lines:
            if sum(len(x) + 1 for x in body_lines) + len(line) > MAX_TEXT_CHUNK_CHARS and len(body_lines) > 2:
                chunks.append(
                    ChunkRecord(
                        section_or_page=f"Statistik-Thema: {topic} (Teil {part_idx})",
                        content="\n".join(body_lines),
                    )
                )
                part_idx += 1
                body_lines = [f"## Statistik-Kennzahlen: {topic} (Forts.)", ""]
            body_lines.append(line)
        if len(body_lines) > 2:
            sec = (
                f"Statistik-Thema: {topic} (Teil {part_idx})"
                if part_idx > 1
                else f"Statistik-Thema: {topic}"
            )
            chunks.append(ChunkRecord(section_or_page=sec, content="\n".join(body_lines)))

    if chunks:
        insert_document_and_chunks(
            conn=conn,
            doc_id=doc_id,
            category="statistik",
            title="Strukturierte Statistik-Kennzahlen Darmstadt (metrics.json)",
            source_path=doc_id,
            published_date=None,
            page_or_section_count=len(chunks),
            sha256_hex=file_hash,
            indexed_at_iso=now_iso,
            chunks=chunks,
        )
    else:
        # Still record file hash in documents without duplicating chunks already in kennzahlen_darmstadt.md
        delete_document_rows(conn, doc_id)
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, category, title, source_path, published_date,
                page_or_section_count, sha256, indexed_at_iso
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                "statistik",
                "Strukturierte Statistik-Kennzahlen Darmstadt (metrics.json)",
                doc_id,
                None,
                0,
                file_hash,
                now_iso,
            ),
        )

    return inserted, f"aktualisiert ({inserted} Kennzahlen, {len(chunks)} Zusatz-Chunks)"


BETEILIGUNG_TABLES = {
    "beteiligung_finanzdaten": "finanzdaten/*.csv",
    "beteiligung_gesellschaften": "gesellschaften.csv",
    "beteiligung_eigentum": "eigentum.csv",
    "beteiligung_organe": "organe.csv",
    "beteiligung_zahlenspiegel": "zahlenspiegel.csv",
    "beteiligung_stadtbeziehungen": "stadtbeziehungen.csv",
    "beteiligung_kerngroessen": "kerngroessen_stadtkonzern.csv",
    "beteiligung_pruefung": "pruefung.csv",
}


def sync_beteiligung_tables(
    conn: sqlite3.Connection, base_dir: Path, tables_rel: str, force: bool
) -> tuple[int, str]:
    """Lädt die CSVs aus scripts/extract_beteiligungsberichte.py unverändert in eigene Tabellen."""
    root = base_dir / tables_rel
    files = {table: sorted(root.glob(pattern)) for table, pattern in BETEILIGUNG_TABLES.items()}
    digest = hashlib.sha256()
    for paths in files.values():
        for path in paths:
            digest.update(path.relative_to(root).as_posix().encode() + bytes.fromhex(sha256_file(path)))
    marker = f"sha256={digest.hexdigest()[:16]}"
    present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'beteiligung_%'")}
    row = conn.execute(
        "SELECT item_count, notes FROM sync_state WHERE source = 'beteiligung_tabellen'"
    ).fetchone()
    if not force and row and row[1] == marker and all(t in present for t, paths in files.items() if paths):
        return row[0], marker

    total = 0
    for table, paths in files.items():
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        for number, path in enumerate(paths):
            with path.open(encoding="utf-8", newline="") as handle:
                reader = csv.reader(handle)
                columns = next(reader)
                if not all(re.fullmatch(r"[a-z_0-9]+", c) for c in columns):
                    raise ValueError(f"Unerwartete Spaltennamen in {path}")
                if number == 0:
                    spec = ", ".join(
                        f"{c} {'INTEGER' if c == 'berichtsjahr' or c.startswith('seite_pdf') else 'TEXT'}"
                        for c in columns
                    )
                    conn.execute(f"CREATE TABLE {table} ({spec})")
                    names, marks = ", ".join(columns), ", ".join("?" * len(columns))
                cursor = conn.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", reader)
                total += cursor.rowcount
        if paths and "einheit_id" in columns:
            conn.execute(f"CREATE INDEX idx_{table} ON {table} (einheit_id)")
    return total, marker


def sync_datasets_catalog(
    conn: sqlite3.Connection,
    repo_root: Path,
    catalog_rel: str | None,
    force: bool,
) -> tuple[int, str]:
    if not catalog_rel:
        return 0, "keine catalog_file konfiguriert"
    catalog_path = repo_root / catalog_rel
    if not catalog_path.is_file():
        conn.execute("DELETE FROM datasets_fts")
        return 0, f"{catalog_rel} nicht vorhanden"

    file_hash = sha256_file(catalog_path)
    prev = conn.execute(
        "SELECT notes, item_count FROM sync_state WHERE source = 'datasets_catalog'"
    ).fetchone()
    if not force and prev and prev[0] and f"sha256={file_hash}" in prev[0]:
        cnt = prev[1] or 0
        return cnt, f"unverändert ({cnt} Datensätze; sha256={file_hash})"

    raw = catalog_path.read_text(encoding="utf-8", errors="replace")
    parsed = json.loads(raw)
    records = _extract_json_records(parsed, ("datasets", "items", "results", "data"))

    conn.execute("DELETE FROM datasets_fts")
    inserted = 0
    for idx, rec in enumerate(records):
        portal = str(rec.get("portal") or "opendata").strip()
        dataset_id = str(rec.get("dataset_id") or rec.get("id") or f"dataset-{idx + 1}").strip()
        title = str(rec.get("title") or rec.get("titel") or dataset_id).strip()
        description = str(
            rec.get("description") or rec.get("notes") or rec.get("beschreibung") or ""
        ).strip()
        raw_tags = rec.get("tags") or []
        if isinstance(raw_tags, list):
            tags = ", ".join(str(t).strip() for t in raw_tags if str(t).strip())
        else:
            tags = str(raw_tags).strip()
        license_val = str(rec.get("license") or rec.get("lizenz") or "").strip()
        url = str(rec.get("url") or "").strip()

        conn.execute(
            """
            INSERT INTO datasets_fts (
                portal, dataset_id, title, description, tags, license, url
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (portal, dataset_id, title, description, tags, license_val, url),
        )
        inserted += 1

    return inserted, f"aktualisiert ({inserted} Datensätze); sha256={file_hash}"


def _load_single_config(
    config_path: Path,
    visited: set[Path],
) -> tuple[list[str], dict[str, list[tuple[Path, dict[str, Any]]]]]:
    """Load a sources.yaml recursively, keeping each category entry paired with its base_dir."""
    resolved = config_path.resolve()
    if resolved in visited:
        return [], {}
    if not resolved.is_file():
        raise FileNotFoundError(f"Konfigurationsdatei nicht gefunden: {resolved}")
    visited.add(resolved)

    cfg = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    base_dir = resolved.parent
    exclude_patterns: list[str] = []
    sources_entries: dict[str, list[tuple[Path, dict[str, Any]]]] = {}

    for inc_rel in cfg.get("include") or []:
        inc_path = Path(inc_rel)
        if not inc_path.is_absolute():
            inc_path = (base_dir / inc_path).resolve()
        inc_excl, inc_sources = _load_single_config(inc_path, visited)
        exclude_patterns.extend(inc_excl)
        for cat, entries in inc_sources.items():
            sources_entries.setdefault(cat, []).extend(entries)

    exclude_patterns.extend(cfg.get("exclude") or [])
    for cat, cat_cfg in (cfg.get("sources") or {}).items():
        if cat_cfg:
            sources_entries.setdefault(cat, []).append((base_dir, dict(cat_cfg)))

    return exclude_patterns, sources_entries


def collect_source_files(
    sources_entries: dict[str, list[tuple[Path, dict[str, Any]]]],
    exclude_patterns: list[str],
) -> tuple[dict[str, list[tuple[Path, Path, dict[str, Any]]]], set[str]]:
    """Collect matching files per category and track all active relative doc_ids."""
    files_by_cat: dict[str, list[tuple[Path, Path, dict[str, Any]]]] = {}
    seen_rel: set[str] = set()

    for category, entry_list in sources_entries.items():
        cat_files: list[tuple[Path, Path, dict[str, Any]]] = []
        for base_dir, cfg in entry_list:
            raw_exts = cfg.get("extensions")
            allowed_exts = {e.lower() for e in raw_exts} if raw_exts else None

            for pat in cfg.get("paths", []):
                for candidate in sorted(base_dir.glob(pat)):
                    if not candidate.is_file():
                        continue
                    rel_posix = candidate.relative_to(base_dir).as_posix()
                    if is_excluded(rel_posix, exclude_patterns):
                        continue
                    if allowed_exts is not None and candidate.suffix.lower() not in allowed_exts:
                        continue
                    if rel_posix in seen_rel:
                        continue
                    seen_rel.add(rel_posix)
                    cat_files.append((candidate, base_dir, cfg))

            if category == "statistik":
                metrics_rel = cfg.get("metrics_file")
                if metrics_rel and (base_dir / metrics_rel).is_file():
                    seen_rel.add(Path(metrics_rel).as_posix())

        files_by_cat[category] = sorted(
            cat_files, key=lambda item: item[0].relative_to(item[1]).as_posix()
        )

    return files_by_cat, seen_rel


def build_index(
    db_path: Path = DEFAULT_DB_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
    force: bool = False,
) -> dict[str, Any]:
    config_path = config_path.resolve()
    db_path = db_path.resolve()

    exclude_patterns, sources_entries = _load_single_config(config_path, set())

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA_SQL)

    now_iso = utc_now_iso()
    files_by_cat, active_doc_ids = collect_source_files(sources_entries, exclude_patterns)

    # Load existing hashes for incremental caching
    existing_docs: dict[str, str] = {
        row[0]: row[1]
        for row in conn.execute("SELECT doc_id, sha256 FROM documents").fetchall()
    }
    program_item_count = conn.execute("SELECT COUNT(*) FROM program_items").fetchone()[0]

    # Clean up documents that were deleted from disk or excluded
    removed_docs = [doc_id for doc_id in existing_docs if doc_id not in active_doc_ids]
    for doc_id in removed_docs:
        cat_row = conn.execute(
            "SELECT category FROM documents WHERE doc_id = ?", (doc_id,)
        ).fetchone()
        if cat_row and cat_row[0] == "programm":
            conn.execute("DELETE FROM program_items_fts")
            conn.execute("DELETE FROM program_items")
        delete_document_rows(conn, doc_id)
        LOG.info("Entfernt (gelöscht/ausgeschlossen): %s", doc_id)

    summary: dict[str, Any] = {
        "db_path": str(db_path),
        "removed": len(removed_docs),
        "categories": {},
    }

    satzung_meta_cache: dict[tuple[Path, str | None], dict[str, dict[str, Any]]] = {}

    for category, cat_files in files_by_cat.items():
        cat_new = 0
        cat_updated = 0
        cat_unchanged = 0
        cat_chunks = 0
        cat_scans = 0

        for file_path, base_dir, cat_cfg in cat_files:
            parser_type = cat_cfg.get("parser", "auto")
            titles_map: dict[str, str] = dict(cat_cfg.get("titles") or {})
            dates_map: dict[str, str] = dict(cat_cfg.get("published_dates") or {})
            transcripts_map: dict[str, str] = dict(cat_cfg.get("scan_transcripts") or {})
            meta_rel = cat_cfg.get("metadata_file")
            meta_key = (base_dir, meta_rel)
            if meta_key not in satzung_meta_cache:
                satzung_meta_cache[meta_key] = load_satzung_metadata(base_dir, meta_rel)
            satzung_meta = satzung_meta_cache[meta_key]

            rel_posix = file_path.relative_to(base_dir).as_posix()
            doc_id = rel_posix
            file_hash = sha256_file(file_path)

            need_program_rebuild = (
                parser_type == "wahlprogramm" and program_item_count == 0
            )
            if (
                not force
                and doc_id in existing_docs
                and existing_docs[doc_id] == file_hash
                and not need_program_rebuild
            ):
                cat_unchanged += 1
                continue

            is_update = doc_id in existing_docs
            title_override = titles_map.get(rel_posix)
            date_override = dates_map.get(rel_posix)
            suffix = file_path.suffix.lower()

            if parser_type == "wahlprogramm":
                title, pub_date, sec_count, chunks, p_items = parse_wahlprogramm(
                    file_path,
                    title_override=title_override,
                    date_override=date_override,
                )
                replace_program_items(conn, p_items)
                program_item_count = len(p_items)
            elif suffix == ".pdf":
                official_url = None
                if rel_posix in satzung_meta:
                    entry = satzung_meta[rel_posix]
                    title = title_override or format_satzung_title(entry, rel_posix)
                    official_url = entry.get("url")
                else:
                    title = title_override or infer_title_from_filename(rel_posix)
                pub_date = date_override or infer_date_from_path_or_text(rel_posix, "", {})
                transcript_rel = transcripts_map.get(rel_posix)
                if transcript_rel and not Path(transcript_rel).is_absolute():
                    transcript_rel = str(base_dir / transcript_rel)
                sec_count, chunks = extract_pdf_chunks(
                    file_path,
                    rel_posix=rel_posix,
                    title=title,
                    category=category,
                    transcript_path=transcript_rel,
                    official_url=official_url,
                )
                if len(chunks) == 1 and chunks[0].section_or_page == "Hinweis (Bild-Scan)":
                    cat_scans += 1
            elif suffix == ".md":
                title, pub_date, sec_count, chunks = parse_markdown_file(
                    file_path,
                    rel_posix=rel_posix,
                    title_override=title_override,
                    date_override=date_override,
                )
            elif suffix == ".csv":
                title, pub_date, sec_count, chunks = parse_csv_file(
                    file_path, rel_posix=rel_posix, title_override=title_override
                )
            elif suffix == ".json":
                title, pub_date, sec_count, chunks = parse_json_file(
                    file_path, rel_posix=rel_posix, title_override=title_override
                )
            else:
                title, pub_date, sec_count, chunks = parse_plain_text_file(
                    file_path, rel_posix=rel_posix, title_override=title_override
                )

            insert_document_and_chunks(
                conn=conn,
                doc_id=doc_id,
                category=category,
                title=title,
                source_path=rel_posix,
                published_date=pub_date,
                page_or_section_count=sec_count,
                sha256_hex=file_hash,
                indexed_at_iso=now_iso,
                chunks=chunks,
            )
            cat_chunks += len(chunks)
            if is_update:
                cat_updated += 1
            else:
                cat_new += 1

        notes = (
            f"neu={cat_new}, aktualisiert={cat_updated}, "
            f"unverändert={cat_unchanged}, chunks_geschrieben={cat_chunks}"
        )
        if cat_scans:
            notes += f", bild_scans={cat_scans}"

        # Also sync metrics/catalog if this is the statistik category
        if category == "statistik":
            for stat_base, stat_cfg in sources_entries.get("statistik", []):
                if stat_cfg.get("metrics_file") or stat_cfg.get("catalog_file"):
                    m_count, m_note = sync_metrics_file(
                        conn, stat_base, stat_cfg.get("metrics_file"), force=force, now_iso=now_iso
                    )
                    d_count, d_note = sync_datasets_catalog(
                        conn, stat_base, stat_cfg.get("catalog_file"), force=force
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO sync_state (source, last_sync_iso, item_count, notes)
                        VALUES (?, ?, ?, ?)
                        """,
                        ("stat_metrics", now_iso, m_count, m_note),
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO sync_state (source, last_sync_iso, item_count, notes)
                        VALUES (?, ?, ?, ?)
                        """,
                        ("datasets_catalog", now_iso, d_count, d_note),
                    )
                    notes += f" | metrics: {m_note} | catalog: {d_note}"

        if category == "beteiligungsbericht":
            for table_base, table_cfg in sources_entries.get(category, []):
                if table_cfg.get("tables_dir"):
                    b_count, b_note = sync_beteiligung_tables(
                        conn, table_base, table_cfg["tables_dir"], force=force
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO sync_state (source, last_sync_iso, item_count, notes)
                        VALUES (?, ?, ?, ?)
                        """,
                        ("beteiligung_tabellen", now_iso, b_count, b_note),
                    )
                    notes += f" | tabellen: {b_count} Zeilen"

        total_cat_docs = conn.execute(
            "SELECT COUNT(*) FROM documents WHERE category = ?", (category,)
        ).fetchone()[0]
        conn.execute(
            """
            INSERT OR REPLACE INTO sync_state (source, last_sync_iso, item_count, notes)
            VALUES (?, ?, ?, ?)
            """,
            (category, now_iso, total_cat_docs, notes),
        )
        summary["categories"][category] = {
            "total_docs": total_cat_docs,
            "new": cat_new,
            "updated": cat_updated,
            "unchanged": cat_unchanged,
            "chunks_written": cat_chunks,
            "scans": cat_scans,
        }

    conn.commit()

    # Collect overall stats before closing
    summary["totals"] = {
        "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
        "chunks": conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0],
        "program_items": conn.execute("SELECT COUNT(*) FROM program_items").fetchone()[0],
        "stat_metrics": conn.execute("SELECT COUNT(*) FROM stat_metrics").fetchone()[0],
        "datasets": conn.execute("SELECT COUNT(*) FROM datasets_fts").fetchone()[0],
    }
    conn.close()
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Indexiert lokale darmstadt-kommunaldaten-Quellen in SQLite + FTS5."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Pfad zur SQLite-Datenbank (Default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Pfad zur sources.yaml (Default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="SHA-256-Cache ignorieren und alle Quellen neu aufbauen",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Ausführliche Log-Ausgabe aktivieren",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    result = build_index(db_path=args.db, config_path=args.config, force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
