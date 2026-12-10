#!/usr/bin/env python3
"""Extrahiert, bereinigt und annotiert Stavo-Livestream-Transkripte (inkl. Magistrats-Tagging & Extrakt).

Modi:
1. ``--sync-archive``: Lädt alle auf darmstadt.de/livestream-archiv verlinkten Stavo-Aufzeichnungen
   über video.taxi-GraphQL + HLS-Untertitel-Playlist nach ``Transkripte/``.
2. ``--event-id``: Lädt eine einzelne ``media.video.taxi/embed/<ID>``-Aufzeichnung direkt.
3. ``--url``: Lädt anhand einer VTT-Segment-URL (z. B. ``..._00355.vtt``) vor- und rückwärts.
4. ``--import-docx``: Bereinigt ältere Google-Docs-/``.docx``-Exporte nach ``Transkripte/``.
5. ``--enrich-existing``: Repariert Encodings, normalisiert Magistratsnamen (ASR), setzt
   ``### [Magistrat: ...]``- / ``### [TOP: ...]``-Marker und erzeugt kompakte Magistrats-Extrakte
   unter ``Transkripte/Magistrat_Extrakte/``.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "Transkripte"
EXTRACT_DIR = OUT_DIR / "Magistrat_Extrakte"

DARMSTADT_LIVESTREAM_URL = (
    "https://www.darmstadt.de/rathaus/politik/stadtverordnetenversammlung/livestream"
)
DARMSTADT_ARCHIVE_URL = (
    "https://www.darmstadt.de/rathaus/politik/stadtverordnetenversammlung/livestream/livestream-archiv"
)
VIDEO_TAXI_GRAPHQL_URL = "https://media.video.taxi/graphql"
VIDEO_TAXI_ORIGIN = "https://media.video.taxi"

VTT_TIMESTAMP_RE = re.compile(r"^\d{2}:\d{2}:\d{2}\.\d{3}\s*-->")
VTT_SHORT_TIMESTAMP_RE = re.compile(r"^\d{2}:\d{2}\.\d{3}\s*-->")
VTT_TAG_RE = re.compile(r"</?(?:v|c|i|b|u|ruby|rt|lang)[^>]*>|<\d{2}:\d{2}(?::\d{2})?\.\d{3}>", re.IGNORECASE)
URL_SEGMENT_RE = re.compile(r"^(https?://)?(.*_)(\d+)\.vtt(?:\?.*)?$", re.IGNORECASE)

USER_AGENT = "darmstadt-kommunaldaten/1.0 (+https://github.com/FreDJ1996/darmstadt-kommunaldaten)"

# Typische ASR-Fehlschreibungen in Live-Untertiteln (titel- bzw. kontextgebunden)
ASR_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(Oberbürgermeister(?:in)?(?:\s+Hanno)?)\s+Bentz\b"), r"\1 Benz"),
    (re.compile(r"\b(Bürgermeisterin(?:\s+Barbara)?)\s+(?:Aktin|Akten|Agnes|Denis)\b"), r"\1 Akdeniz"),
    (
        re.compile(r"\b(Stadtrat(?:\s+Michael)?)\s+(?:Kollmar|Kollmer|Colmar|Kolmar)(?:er)?\b"),
        r"\1 Kolmer",
    ),
    (re.compile(r"\b(Stadtrat(?:\s+Holger)?)\s+Klötzer\b"), r"\1 Klötzner"),
    (
        re.compile(
            r"\b(Stadtrat(?:\s+Paul(?:\s+Georg)?)?)[.,]?\s+"
            r"(?:Vandrey|Vandrei|Wandre|Andre|Andrej|Andreia|Van\s+Drei|Vanraj|Van\s+Rey|van\s+Raetz|"
            r"Wondra|Warterei|Wanderer|Vandreier|Vandreike|Vandreibitte|Vandreider|Vandreiführt|Vandreibte)\b"
        ),
        r"\1 Wandrey",
    ),
    # Zusammengezogene ASR-Artefakte nach Wandrey trennen
    (re.compile(r"\bWandrey(?:bitte|Bitter)\b", re.IGNORECASE), "Wandrey bitte"),
    (re.compile(r"\bWandreyführt\b", re.IGNORECASE), "Wandrey führt"),
    (re.compile(r"\bWandreyder\b", re.IGNORECASE), "Wandrey der"),
    # Städtische Gesellschaften
    (re.compile(r"\bHerr\s+Mobilo\b"), "HEAG mobilo"),
    (re.compile(r"\bdFC\b"), "DSC"),
]

# Zuordnung kanonischer Magistratsmitglieder für Sprecher-Tags
MAGISTRAT_SPEAKERS: list[tuple[str, re.Pattern[str]]] = [
    ("OB Benz", re.compile(r"(?:Oberbürgermeister(?:in)?(?:\s+Hanno)?|Bürgermeister)\s+Benz\b", re.I)),
    ("BM Akdeniz", re.compile(r"Bürgermeisterin(?:\s+Barbara)?\s+Akdeniz\b", re.I)),
    ("StR Kolmer", re.compile(r"Stadtrat(?:\s+Michael)?\s+Kolmer\b", re.I)),
    (
        "StK Schellenberg",
        re.compile(r"(?:Stadtkämmerer|Stadtrat)(?:\s+André)?\s+Schellenberg\b", re.I),
    ),
    ("StR Klötzner", re.compile(r"Stadtrat(?:\s+Holger)?\s+Klötzner\b", re.I)),
    ("StR Wandrey", re.compile(r"Stadtrat(?:\s+Paul(?:\s+Georg)?)?[.,]?\s+Wandrey\b", re.I)),
]

# Aufruf-Muster, die einen tatsächlichen Redebeitrag / eine Antwort des Magistrats einleiten
CALLOUT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:Die Antwort gibt|Es antwortet|Jetzt hat(?: für den Magistrat)?|Das Wort hat(?: für den Magistrat)?|"
        r"hat (?:jetzt |nun )?(?:für den Magistrat )?(?:noch einmal )?das Wort|"
        r"wünscht das Wort|wird jetzt sprechen|habe (?:ich )?(?:noch )?(?:den )?)"
        r"[^.!?\n]{0,70}?"
        r"(?:Oberbürgermeister(?:in)?|Bürgermeisterin|Stadtkämmerer|Stadtrat)[.,]?\s+"
        r"(?:(?:Hanno|Barbara|Michael|André|Holger|Paul(?:\s+Georg)?)\s+)?"
        r"(?:Benz|Akdeniz|Kolmer|Schellenberg|Klötzner|Wandrey)\b",
        re.I,
    ),
    re.compile(
        r"(?:^|[.!?]\s+)(?:(?:Herr|Frau)\s+)?"
        r"(?:Oberbürgermeister(?:in)?|Bürgermeisterin|Stadtkämmerer|Stadtrat)[.,]?\s+"
        r"(?:(?:Hanno|Barbara|Michael|André|Holger|Paul(?:\s+Georg)?)\s+)?"
        r"(?:Benz|Akdeniz|Kolmer|Schellenberg|Klötzner|Wandrey)"
        r"\s*(?:,|!|\.|bitte|Sie haben|Sie antworten|hat (?:jetzt )?das Wort)",
        re.I,
    ),
]

PLENUM_CALLOUT_RE = re.compile(
    r"(?:^|[.!?]\s+)(?:Das Wort hat(?: jetzt)?|Jetzt hat das Wort|Es spricht|Nächste(?:r)? Redner(?:in)?|"
    r"Für die Fraktion)\s+(?:(?:Herr|Frau)\s+)?(?!Oberbürgermeister|Bürgermeister|Stadtkämmerer|Stadtrat)"
    r"[A-ZÄÖÜ][a-zäöüß-]+(?:\s+(?:für|von)\s+(?:die|den|der)\s+(?:Grünen|CDU|SPD|Volt|Linke|FDP|UFFBASSE|AfD))?",
    re.I,
)

TOP_MAGISTRAT_RE = re.compile(
    r"(?:Tagesordnungspunkt\s+(?:\d+|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn)\s+)?"
    r"Mitteilungen?\s+des\s+Magistrats\b",
    re.I,
)
TOP_FRAGESTUNDE_RE = re.compile(
    r"(?:Tagesordnungspunkt\s+(?:\d+|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn)\s+)?"
    r"Fragestunde\b",
    re.I,
)
TOP_GENERIC_RE = re.compile(
    r"\b(?:Ich rufe(?: auf)?(?: den)?\s+)?Tagesordnungspunkt\s+"
    r"(?:\d+|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf)\b",
    re.I,
)


def fix_mojibake(text: str) -> str:
    """Repariert UTF-8-Bytes, die versehentlich als CP1252/Latin-1 dekodiert wurden (z. B. ``Ã¼`` -> ``ü``)."""
    if not any(marker in text for marker in ("Ã", "â")):
        return text

    # Alle Zeichen, die CP1252 auf 0x80..0xFF abbildet (inkl. Ÿ, –, €, „, “, ’ etc.)
    cp1252_trail = r"[\x80-\xff€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ]"
    pattern = re.compile(rf"(?:Ã{cp1252_trail}|Â{cp1252_trail}|â{cp1252_trail}{{1,2}})")

    def _fix_match(match: re.Match[str]) -> str:
        seq = match.group(0)
        for enc in ("cp1252", "latin1"):
            try:
                return seq.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        return seq

    return pattern.sub(_fix_match, text)


def normalize_asr_entities(text: str) -> str:
    """Normalisiert bekannte Untertitel-Schreibfehler bei Magistratsmitgliedern und Beteiligungen."""
    out = fix_mojibake(text)
    for pattern, repl in ASR_REPLACEMENTS:
        out = pattern.sub(repl, out)
    return out


def parse_vtt_url(raw_url: str) -> tuple[str, int, int]:
    """Parst eine Segment-URL und gibt ``(base_url, segment_num, zero_pad_width)`` zurück."""
    cleaned = raw_url.strip()
    m = URL_SEGMENT_RE.match(cleaned)
    if not m:
        raise ValueError(
            "URL-Format nicht erkannt. Erwartet wird eine URL auf '..._<nummer>.vtt' (mit oder ohne https://)."
        )
    scheme = m.group(1) or "https://"
    base_url = f"{scheme}{m.group(2)}"
    num_str = m.group(3)
    return base_url, int(num_str), len(num_str)


def clean_caption_text(line: str) -> str:
    """Entfernt WebVTT-Inline-Tags (z. B. ``<v UU>``, ``</v>``), HTML-Entities und Mehrfach-Leerzeichen."""
    no_tags = VTT_TAG_RE.sub("", line)
    unescaped = html.unescape(no_tags)
    normalized = normalize_asr_entities(unescaped)
    return re.sub(r"\s+", " ", normalized).strip()


def extract_lines_from_vtt(content: str) -> list[tuple[int | None, str]]:
    """Extrahiert ``(start_sekunden, bereinigte_textzeile)`` aus einer VTT-Segmentdatei."""
    results: list[tuple[int | None, str]] = []
    current_sec: int | None = None
    skip_block = False

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            skip_block = False
            continue
        if line.startswith(("WEBVTT", "X-TIMESTAMP-MAP")):
            continue
        if line.startswith(("STYLE", "NOTE", "REGION")):
            skip_block = True
            continue
        if skip_block:
            continue
        if line.isdigit():
            continue

        if VTT_TIMESTAMP_RE.match(line) or VTT_SHORT_TIMESTAMP_RE.match(line):
            m_hms = re.match(r"^(\d{2}):(\d{2}):(\d{2})\.\d{3}", line)
            m_ms = re.match(r"^(\d{2}):(\d{2})\.\d{3}", line)
            if m_hms:
                h, m_, s = map(int, m_hms.groups())
                current_sec = h * 3600 + m_ * 60 + s
            elif m_ms:
                m_, s = map(int, m_ms.groups())
                current_sec = m_ * 60 + s
            continue

        cleaned = clean_caption_text(line)
        if cleaned:
            results.append((current_sec, cleaned))

    return results


def fetch_segment(session: requests.Session, base_url: str, num: int, width: int) -> tuple[int, int, str]:
    """Lädt ein einzelnes VTT-Segment explizit als UTF-8 und gibt ``(num, status_code, text)`` zurück."""
    url = f"{base_url}{num:0{width}d}.vtt"
    resp = session.get(url, timeout=15)
    body = resp.content.decode("utf-8", errors="replace") if resp.status_code == 200 else ""
    return num, resp.status_code, body


def download_vtt_urls(segment_urls: list[str], workers: int = 12) -> dict[int, list[tuple[int | None, str]]]:
    """Lädt eine geordnete Liste konkreter VTT-Segment-URLs parallel herunter (explizit UTF-8)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    segments: dict[int, list[tuple[int | None, str]]] = {}

    def _fetch(idx_url: tuple[int, str]) -> tuple[int, str]:
        idx, u = idx_url
        resp = session.get(u, timeout=20)
        resp.raise_for_status()
        return idx, resp.content.decode("utf-8", errors="replace")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch, (i, u)) for i, u in enumerate(segment_urls)]
        for fut in as_completed(futures):
            idx, body = fut.result()
            segments[idx] = extract_lines_from_vtt(body)

    return segments


def normalize_embed_event_id(raw: str) -> str:
    """Normalisiert eine video.taxi-Embed-URL oder Event-ID (inkl. ``u/<id>``)."""
    val = raw.strip().split("?", 1)[0].split("#", 1)[0].rstrip("/")
    m = re.search(r"/embed/(.+)$", val)
    return m.group(1) if m else val


def resolve_video_taxi_event_details(event_id: str) -> tuple[str, str, str, bool]:
    """Fragt Metadaten eines Events (auch ``u/<channel>``) ab: ``(real_id, name, date_iso, live)``."""
    norm_id = normalize_embed_event_id(event_id)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Origin": VIDEO_TAXI_ORIGIN})
    resp = session.post(
        VIDEO_TAXI_GRAPHQL_URL,
        json={
            "query": (
                "query ($eventId: ID!) { details: mediaLibraryEvent(eventId: $eventId) "
                "{ id name subtitle timestamp live } }"
            ),
            "variables": {"eventId": norm_id},
        },
        timeout=20,
    )
    resp.raise_for_status()
    details = (resp.json().get("data") or {}).get("details")
    if not details:
        raise RuntimeError(f"Event-Details für {norm_id} nicht gefunden.")

    real_id = details["id"]
    name = (details.get("name") or real_id).strip()
    date_iso = "unbekannt"
    m_full = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", name)
    m_short = re.search(r"(\d{2})\.(\d{2})\.(\d{2})\b", name)
    if m_full:
        d, mo, y = m_full.groups()
        date_iso = f"{y}-{mo}-{d}"
    elif m_short:
        d, mo, yy = m_short.groups()
        date_iso = f"20{yy}-{mo}-{d}"
    elif details.get("timestamp"):
        date_iso = str(details["timestamp"])[:10]

    return real_id, name, date_iso, bool(details.get("live"))


def resolve_video_taxi_vtt_urls(event_id: str) -> list[str]:
    """Ermittelt alle VTT-Segment-URLs für eine video.taxi-Event-ID (inkl. ``u/...``) über GraphQL + HLS-Playlist."""
    event_id = normalize_embed_event_id(event_id)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Origin": VIDEO_TAXI_ORIGIN})

    gql_resp = session.post(
        VIDEO_TAXI_GRAPHQL_URL,
        json={
            "query": "query ($eventId: ID!) { playback(eventId: $eventId) { streamUrl } }",
            "variables": {"eventId": event_id},
        },
        timeout=20,
    )
    gql_resp.raise_for_status()
    playback = (gql_resp.json().get("data") or {}).get("playback") or {}
    stream_url = playback.get("streamUrl")
    if not stream_url:
        raise RuntimeError(f"Kein streamUrl für Event {event_id} erhalten.")

    master_m3u8 = session.get(stream_url, timeout=20).content.decode("utf-8", errors="replace")
    sub_matches = re.findall(r'#EXT-X-MEDIA:[^\n]*TYPE=SUBTITLES[^\n]*URI="([^"]+)"', master_m3u8)
    if not sub_matches:
        raise RuntimeError(f"Keine Untertitel-Spur (SUBTITLES) in {stream_url} gefunden.")

    sub_rel = next((u for u in sub_matches if "de" in u.lower() or "ger" in u.lower()), sub_matches[0])
    sub_playlist_url = urljoin(stream_url, sub_rel)
    sub_m3u8 = session.get(sub_playlist_url, timeout=20).content.decode("utf-8", errors="replace")

    vtt_urls: list[str] = []
    for line in sub_m3u8.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ".vtt" in line.lower():
            vtt_urls.append(urljoin(sub_playlist_url, line))

    if not vtt_urls:
        raise RuntimeError(f"Keine .vtt-Segmente in {sub_playlist_url} gefunden.")
    return vtt_urls


def fetch_darmstadt_archive_events() -> list[tuple[str, str, str]]:
    """Liest alle Stavo-Aufzeichnungen vom Archiv UND der aktuellen Livestream-Übersichtsseite."""
    seen_ids: set[str] = set()
    seen_dates: set[str] = set()
    events: list[tuple[str, str, str]] = []

    # 1. Archiv-Seite (vergangene Sitzungen)
    resp = requests.get(DARMSTADT_ARCHIVE_URL, headers={"User-Agent": USER_AGENT}, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "lxml")
    for a in soup.find_all("a", href=True):
        m_id = re.match(r"^https://media\.video\.taxi/embed/((?:u/)?[A-Za-z0-9]+)", a["href"].strip())
        if not m_id:
            continue
        event_id = m_id.group(1)
        if event_id in seen_ids:
            continue
        seen_ids.add(event_id)
        label = a.get_text(" ", strip=True)
        m_date = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", label)
        if m_date:
            d, mo, y = m_date.groups()
            date_iso = f"{y}-{mo}-{d}"
        else:
            date_iso = "unbekannt"
        seen_dates.add(date_iso)
        events.append((date_iso, event_id, label))

    # 2. Aktuelle Livestream-Übersichtsseite (enthält oft die jüngste Sitzung vor Archiv-Übernahme)
    live_resp = requests.get(DARMSTADT_LIVESTREAM_URL, headers={"User-Agent": USER_AGENT}, timeout=20)
    live_resp.raise_for_status()
    live_soup = BeautifulSoup(live_resp.content.decode("utf-8", errors="replace"), "lxml")
    for tag in live_soup.find_all(["iframe", "a"]):
        src = (tag.get("src") or tag.get("href") or "").strip()
        m_id = re.match(r"^https://media\.video\.taxi/embed/((?:u/)?[A-Za-z0-9]+)", src)
        if not m_id:
            continue
        raw_id = m_id.group(1)
        try:
            real_id, name, date_iso, is_live = resolve_video_taxi_event_details(raw_id)
        except Exception:
            continue
        if is_live:
            continue
        if real_id in seen_ids or (date_iso != "unbekannt" and date_iso in seen_dates):
            continue
        seen_ids.add(real_id)
        seen_dates.add(date_iso)
        events.append((date_iso, real_id, name))

    events.sort(key=lambda x: x[0])
    return events


def download_vtt_session(
    base_url: str,
    initial_num: int,
    width: int,
    end_num: int | None = None,
    workers: int = 8,
    max_consecutive_errors: int = 3,
) -> tuple[dict[int, list[tuple[int | None, str]]], int, int]:
    """Lädt alle Segmente einer Sitzung (rückwärts bis Start, vorwärts parallel in Batches bis Ende)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    segments: dict[int, list[tuple[int | None, str]]] = {}

    actual_start = initial_num
    consecutive_errors = 0
    num = initial_num - 1
    while num >= 0:
        try:
            _, code, body = fetch_segment(session, base_url, num, width)
        except requests.RequestException:
            code, body = 0, ""

        if code == 404:
            actual_start = num + 1
            break
        if code != 200:
            consecutive_errors += 1
            if consecutive_errors >= max_consecutive_errors:
                actual_start = num + 1
                break
            num -= 1
            continue

        consecutive_errors = 0
        segments[num] = extract_lines_from_vtt(body)
        actual_start = num
        num -= 1

    batch_size = max(workers * 2, 12)
    cur = initial_num
    consecutive_404_or_err = 0
    actual_end = initial_num

    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            if end_num is not None and cur > end_num:
                break
            stop_at = min(cur + batch_size - 1, end_num) if end_num is not None else cur + batch_size - 1
            nums = list(range(cur, stop_at + 1))

            futures = {pool.submit(fetch_segment, session, base_url, n, width): n for n in nums}
            batch_results: dict[int, tuple[int, str]] = {}
            for fut in as_completed(futures):
                n = futures[fut]
                try:
                    _, code, body = fut.result()
                    batch_results[n] = (code, body)
                except requests.RequestException:
                    batch_results[n] = (0, "")

            reached_end = False
            for n in nums:
                code, body = batch_results[n]
                if code == 404:
                    consecutive_404_or_err += 1
                    if consecutive_404_or_err >= 2:
                        reached_end = True
                        break
                    continue
                if code != 200:
                    consecutive_404_or_err += 1
                    if consecutive_404_or_err >= max_consecutive_errors:
                        reached_end = True
                        break
                    continue

                consecutive_404_or_err = 0
                segments[n] = extract_lines_from_vtt(body)
                actual_end = n

            if reached_end or (end_num is not None and stop_at >= end_num):
                break
            cur = stop_at + 1

    return segments, actual_start, actual_end


def deduplicate_timed_lines(segments: dict[int, list[tuple[int | None, str]]]) -> list[tuple[int | None, str]]:
    """Fügt Segmentzeilen chronologisch zusammen und entfernt direkte Wiederholungen / Teilüberlappungen."""
    merged: list[tuple[int | None, str]] = []
    for seg_num in sorted(segments):
        for sec, line in segments[seg_num]:
            if not line:
                continue
            if merged:
                prev_sec, prev_line = merged[-1]
                if line == prev_line:
                    continue
                if line.startswith(prev_line) and len(line) > len(prev_line):
                    merged[-1] = (prev_sec if prev_sec is not None else sec, line)
                    continue
                if prev_line.endswith(line):
                    continue
            merged.append((sec, line))
    return merged


def format_paragraphs(text: str, sentences_per_para: int = 5, max_para_chars: int = 950) -> list[str]:
    """Bricht langen Fließtext an Satzgrenzen in lesbare Absätze um."""
    cleaned = clean_caption_text(text)
    if not cleaned:
        return []
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\"(])", cleaned)
    paragraphs: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for s in sentences:
        s = s.strip()
        if not s:
            continue
        buf.append(s)
        buf_len += len(s) + 1
        if len(buf) >= sentences_per_para or buf_len >= max_para_chars:
            paragraphs.append(" ".join(buf))
            buf = []
            buf_len = 0

    if buf:
        paragraphs.append(" ".join(buf))
    return paragraphs


def detect_magistrat_callout(sentence: str) -> str | None:
    """Erkennt einen Aufruf an ein hauptamtliches Magistratsmitglied am Satzanfang/-übergang."""
    for pat in CALLOUT_PATTERNS:
        m = pat.search(sentence)
        if m:
            snippet = m.group(0)
            for label, sp_pat in MAGISTRAT_SPEAKERS:
                if sp_pat.search(snippet):
                    return label
    return None


def annotate_paragraphs_with_tags(paragraphs: list[str]) -> list[str]:
    """Fügt vor Magistrats-Aufrufen und TOP-Übergängen gezielte ``### [...]``-Überschriften ein."""
    out_lines: list[str] = []
    current_tag: str | None = None

    for para in paragraphs:
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\"(])", para)
        buf: list[str] = []

        for sent in sentences:
            new_tag: str | None = None
            if TOP_MAGISTRAT_RE.search(sent):
                new_tag = "### [TOP: Mitteilungen des Magistrats]"
            elif TOP_FRAGESTUNDE_RE.search(sent) and re.search(r"(?:Tagesordnungspunkt|rufe|kommen zur)\s", sent, re.I):
                new_tag = "### [TOP: Fragestunde]"
            else:
                mag_label = detect_magistrat_callout(sent)
                if mag_label:
                    new_tag = f"### [Magistrat: {mag_label}]"
                elif current_tag and current_tag.startswith("### [Magistrat:"):
                    if TOP_GENERIC_RE.search(sent) or PLENUM_CALLOUT_RE.search(sent):
                        new_tag = "### [Plenum / Debatte]"

            if new_tag and new_tag != current_tag:
                if buf:
                    out_lines.append(" ".join(buf))
                    out_lines.append("")
                    buf = []
                out_lines.append(new_tag)
                out_lines.append("")
                current_tag = new_tag

            buf.append(sent)

        if buf:
            out_lines.append(" ".join(buf))
            out_lines.append("")

    return out_lines


def enrich_markdown_document(raw_md: str) -> str:
    """Normalisiert Mojibake/ASR-Namen und ergänzt fehlende ``### [Magistrat: ...]``-Tags in bestehenden .md-Dateien."""
    lines = raw_md.splitlines()
    out: list[str] = []
    in_frontmatter = False
    frontmatter_done = False
    para_buf: list[str] = []

    def _flush_paras() -> None:
        nonlocal para_buf
        if not para_buf:
            return
        # Alte automatisch gesetzte Tags entfernen, damit --enrich-existing idempotent bleibt
        cleaned_paras = [normalize_asr_entities(p) for p in para_buf if p.strip()]
        out.extend(annotate_paragraphs_with_tags(cleaned_paras))
        para_buf = []

    for idx, raw_line in enumerate(lines):
        line = fix_mojibake(raw_line)
        if idx == 0 and line.strip() == "---":
            in_frontmatter = True
            out.append(line)
            continue
        if in_frontmatter and not frontmatter_done:
            out.append(line)
            if line.strip() == "---":
                in_frontmatter = False
                frontmatter_done = True
            continue

        stripped = line.strip()
        if stripped.startswith("### [Magistrat:") or stripped.startswith("### [TOP:") or stripped == "### [Plenum / Debatte]":
            continue
        if stripped.startswith("#") or stripped.startswith("- **"):
            _flush_paras()
            out.append(normalize_asr_entities(line))
            continue
        if not stripped:
            continue
        para_buf.append(stripped)

    _flush_paras()
    return "\n".join(out).rstrip() + "\n"


def generate_magistrat_extract(transcript_path: Path) -> Path | None:
    """Extrahiert alle Magistrats- und Fragestunden-Abschnitte eines Transkripts in ein kompaktes Dossier."""
    raw = transcript_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    date_m = re.match(r"^(\d{4}-\d{2}-\d{2})_", transcript_path.name)
    date_iso = date_m.group(1) if date_m else "unbekannt"

    title = transcript_path.stem
    for line in lines[:20]:
        if line.startswith("# "):
            title = line[2:].strip()
            break

    cur_time = "Sitzungsbeginn"
    capture = False
    cur_heading = ""
    cur_body: list[str] = []
    blocks: list[tuple[str, str, list[str]]] = []

    def _flush_block() -> None:
        nonlocal cur_heading, cur_body
        body = [x for x in cur_body if x.strip()]
        if cur_heading and body:
            blocks.append((cur_time, cur_heading, body))
        cur_heading = ""
        cur_body = []

    for line in lines:
        s = line.strip()
        if s.startswith("## Abschnitt ") or s.startswith("## Teil "):
            if capture:
                _flush_block()
                capture = False
            cur_time = s[3:]
            continue
        if s.startswith("### [Magistrat:") or s.startswith("### [TOP:"):
            _flush_block()
            capture = True
            cur_heading = s[4:].strip()
            continue
        if s.startswith("### "):
            _flush_block()
            capture = False
            continue
        if capture:
            cur_body.append(line)

    _flush_block()
    if not blocks:
        return None

    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = EXTRACT_DIR / f"{date_iso}_Magistrat_Extrakt.md"
    out_lines: list[str] = [
        "---",
        f'title: "Magistrats-Extrakt: {title}"',
        f'published_date: "{date_iso}"',
        'gremium: "Magistrat in der Stadtverordnetenversammlung Darmstadt"',
        f'volltranskript: "Transkripte/{transcript_path.name}"',
        "---",
        "",
        f"# Magistrats-Extrakt – {title}",
        "",
        f"- **Sitzungsdatum:** {date_iso}",
        f"- **Volltranskript:** [../{transcript_path.name}](../{transcript_path.name})",
        f"- **Erfasste Magistrats-/Fragestunden-Blöcke:** {len(blocks)}",
        "",
    ]

    for time_label, heading, body_lines in blocks:
        out_lines.append(f"## {heading} ({time_label})")
        out_lines.append("")
        out_lines.extend(body_lines)
        out_lines.append("")

    out_path.write_text("\n".join(out_lines).rstrip() + "\n", encoding="utf-8")
    return out_path


def build_markdown_from_vtt(
    timed_lines: list[tuple[int | None, str]],
    date_iso: str,
    title: str,
    gremium: str,
    source_note: str,
    block_minutes: int = 15,
) -> str:
    """Erstellt strukturiertes Markdown mit YAML-Frontmatter, Zeitabschnitten und Magistrats-Tags."""
    block_seconds = block_minutes * 60
    buckets: dict[int, list[str]] = {}
    first_sec = next((s for s, _ in timed_lines if s is not None), 0)

    for sec, line in timed_lines:
        rel = max(0, (sec - first_sec)) if sec is not None else 0
        bucket_idx = rel // block_seconds
        buckets.setdefault(bucket_idx, []).append(line)

    out: list[str] = [
        "---",
        f'title: "{title}"',
        f'published_date: "{date_iso}"',
        f'gremium: "{gremium}"',
        'quelle: "Livestream-Untertitel (WebVTT, automatisch erstellt)"',
        "---",
        "",
        f"# {title}",
        "",
        f"- **Datum:** {date_iso}",
        f"- **Gremium:** {gremium}",
        f"- **Hinweis:** {source_note}",
        "",
    ]

    for b_idx in sorted(buckets):
        start_m = b_idx * block_minutes
        end_m = (b_idx + 1) * block_minutes
        h1, m1 = divmod(start_m, 60)
        h2, m2 = divmod(end_m, 60)
        out.append(f"## Abschnitt {h1:02d}:{m1:02d}–{h2:02d}:{m2:02d}")
        out.append("")
        paragraphs = format_paragraphs(" ".join(buckets[b_idx]))
        out.extend(annotate_paragraphs_with_tags(paragraphs))

    return "\n".join(out).rstrip() + "\n"


def read_docx_text(docx_path: Path) -> str:
    """Liest den reinen Text aus einer .docx-Datei ohne externe Abhängigkeiten."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(docx_path) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    paras = ["".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in root.findall(".//w:p", ns)]
    return "\n".join(x.strip() for x in paras if x.strip())


def build_markdown_from_text(
    raw_text: str,
    date_iso: str,
    title: str,
    gremium: str,
    source_note: str,
    paras_per_section: int = 10,
) -> str:
    """Bereinigt einen bestehenden Transkript-Rohtext als Markdown mit Magistrats-Tags."""
    paragraphs = format_paragraphs(raw_text)
    out: list[str] = [
        "---",
        f'title: "{title}"',
        f'published_date: "{date_iso}"',
        f'gremium: "{gremium}"',
        'quelle: "Livestream-Untertitel (automatisch erstellt)"',
        "---",
        "",
        f"# {title}",
        "",
        f"- **Datum:** {date_iso}",
        f"- **Gremium:** {gremium}",
        f"- **Hinweis:** {source_note}",
        "",
    ]

    for i in range(0, len(paragraphs), paras_per_section):
        sec_no = (i // paras_per_section) + 1
        out.append(f"## Teil {sec_no}")
        out.append("")
        out.extend(annotate_paragraphs_with_tags(paragraphs[i : i + paras_per_section]))

    return "\n".join(out).rstrip() + "\n"


def sync_single_event(
    event_id: str,
    date_iso: str,
    title: str,
    gremium: str,
    out_path: Path,
    workers: int = 12,
) -> int:
    """Lädt ein einzelnes video.taxi-Event per HLS-Untertitel-Playlist und speichert Transkript + Extrakt."""
    vtt_urls = resolve_video_taxi_vtt_urls(event_id)
    segments = download_vtt_urls(vtt_urls, workers=workers)
    timed_lines = deduplicate_timed_lines(segments)
    if not timed_lines:
        raise RuntimeError(f"Keine Untertitel-Texte in {len(vtt_urls)} VTT-Segmenten von {event_id} gefunden.")

    md_content = build_markdown_from_vtt(
        timed_lines=timed_lines,
        date_iso=date_iso,
        title=title,
        gremium=gremium,
        source_note=(
            f"Extrahiert aus https://media.video.taxi/embed/{event_id} ({len(vtt_urls)} VTT-Segmente, "
            "automatische Live-Untertitel ohne Gewähr für Erkennungsfehler)."
        ),
    )
    out_path.write_text(md_content, encoding="utf-8")
    generate_magistrat_extract(out_path)
    return len(md_content)


def main() -> int:
    parser = argparse.ArgumentParser(description="Stavo-Livestream-Untertitel extrahieren und annotieren.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sync-archive", action="store_true", help="Alle auf darmstadt.de/livestream-archiv verlinkten Sitzungen laden.")
    mode.add_argument("--event-id", help="video.taxi Event-ID oder Embed-URL (z. B. 'RGXoYwYpoYxS').")
    mode.add_argument("--url", help="Beliebige VTT-Segment-URL der Sitzung (z. B. '..._00355.vtt').")
    mode.add_argument("--import-docx", type=Path, help="Bestehenden .docx-Untertitel-Export bereinigt importieren.")
    mode.add_argument("--enrich-existing", action="store_true", help="Alle vorhandenen Transkripte nachbereinigen, taggen und Extrakte erzeugen.")

    parser.add_argument("--date", help="Sitzungsdatum im Format YYYY-MM-DD (erforderlich bei --event-id/--url/--import-docx).")
    parser.add_argument("--title", help="Dokumenttitel.")
    parser.add_argument("--gremium", default="Stadtverordnetenversammlung Darmstadt", help="Gremienname.")
    parser.add_argument("--end-num", type=int, default=None, help="Optionale maximale Segmentnummer (nur --url).")
    parser.add_argument("--workers", type=int, default=12, help="Parallele Worker (Standard: 12).")
    parser.add_argument("--force", action="store_true", help="Bereits vorhandene Transkripte überschreiben.")
    parser.add_argument("--out", type=Path, default=None, help="Optionaler Ausgabepfad (.md).")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if args.enrich_existing:
        files = sorted(OUT_DIR.glob("*.md"))
        updated = 0
        extracts = 0
        for md_path in files:
            raw = md_path.read_text(encoding="utf-8")
            enriched = enrich_markdown_document(raw)
            md_path.write_text(enriched, encoding="utf-8")
            updated += 1
            ext = generate_magistrat_extract(md_path)
            if ext:
                extracts += 1
                print(f"[OK] {md_path.name} -> {ext.name}")
            else:
                print(f"[OK] {md_path.name} (kein Magistrats-Tag erkannt)")
        print(f"Nachbereinigung abgeschlossen: {updated} Transkripte, {extracts} Magistrats-Extrakte.")
        return 0

    if args.sync_archive:
        events = fetch_darmstadt_archive_events()
        if not events:
            raise RuntimeError("Keine Sitzungen auf den Livestream-Seiten gefunden")
        print(f"Archiv-Einträge gefunden: {len(events)}")
        saved = 0
        skipped = 0
        errors = 0
        for date_iso, event_id, label in events:
            out_path = OUT_DIR / f"{date_iso}_Stavo_Sitzung.md"
            if out_path.exists() and not args.force:
                print(f"[SKIP] {out_path.name} existiert bereits ({label})")
                skipped += 1
                continue
            title = f"{label} ({date_iso}, Livestream-Transkript)"
            try:
                size = sync_single_event(
                    event_id=event_id,
                    date_iso=date_iso,
                    title=title,
                    gremium=args.gremium,
                    out_path=out_path,
                    workers=args.workers,
                )
                print(f"[OK]   {out_path.name} ({size} Zeichen) <- {event_id}")
                saved += 1
            except Exception as exc:
                print(f"[ERR]  {date_iso} ({event_id}): {exc}", file=sys.stderr)
                errors += 1
        print(f"Archiv-Sync fertig: {saved} gespeichert, {skipped} übersprungen, {errors} Fehler.")
        return 0 if errors == 0 else 1

    if not args.date or not re.match(r"^\d{4}-\d{2}-\d{2}$", args.date):
        print("Fehler: --date muss im Format YYYY-MM-DD angegeben werden.", file=sys.stderr)
        return 2

    title = args.title or f"{args.gremium} – Sitzung vom {args.date} (Livestream-Transkript)"
    out_path = args.out or (OUT_DIR / f"{args.date}_Stavo_Sitzung.md")

    if args.event_id:
        size = sync_single_event(
            event_id=args.event_id,
            date_iso=args.date,
            title=title,
            gremium=args.gremium,
            out_path=out_path,
            workers=args.workers,
        )
        print(f"Transkript gespeichert: {out_path} ({size} Zeichen)")
        return 0

    if args.import_docx:
        if not args.import_docx.exists():
            print(f"Fehler: Datei nicht gefunden: {args.import_docx}", file=sys.stderr)
            return 2
        raw_text = read_docx_text(args.import_docx)
        md_content = build_markdown_from_text(
            raw_text=raw_text,
            date_iso=args.date,
            title=title,
            gremium=args.gremium,
            source_note=f"Bereinigter Import aus {args.import_docx.name} (automatische Live-Untertitel ohne Gewähr für Erkennungsfehler).",
        )
    else:
        base_url, init_num, width = parse_vtt_url(args.url)
        segments, start_seg, end_seg = download_vtt_session(
            base_url=base_url,
            initial_num=init_num,
            width=width,
            end_num=args.end_num,
            workers=args.workers,
        )
        timed_lines = deduplicate_timed_lines(segments)
        if not timed_lines:
            print("Fehler: Keine Untertitel-Texte extrahiert (prüfe URL/JWT-Ablaufzeit).", file=sys.stderr)
            return 1
        md_content = build_markdown_from_vtt(
            timed_lines=timed_lines,
            date_iso=args.date,
            title=title,
            gremium=args.gremium,
            source_note=f"Extrahiert aus VTT-Segmenten {start_seg:0{width}d}–{end_seg:0{width}d} (automatische Live-Untertitel ohne Gewähr für Erkennungsfehler).",
        )

    out_path.write_text(md_content, encoding="utf-8")
    generate_magistrat_extract(out_path)
    print(f"Transkript gespeichert: {out_path} ({len(md_content)} Zeichen)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
