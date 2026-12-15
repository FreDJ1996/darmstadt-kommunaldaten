#!/usr/bin/env python3
"""Read the public Darmstadt OParl paper collection.

The city embeds consultations in papers, and public agenda items with resolutionFile.text
in meetings. Only Stavo minutes count toward plenary outcomes. A resolution file can
also document a deferral. Its publication date is distinct from the meeting date.
An absent answer, or a reference to an inquiry in another paper, cannot establish
that an inquiry is open. The mirror has different IDs and collection coverage.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import fcntl
import json
import math
import os
from itertools import chain, islice
from pathlib import Path
import re
import shutil
import sqlite3
import statistics
import sys
import time
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests

USER_AGENT = "darmstadt-kommunaldaten/1.0 (+https://github.com/FreDJ1996/darmstadt-kommunaldaten)"
BERLIN = ZoneInfo("Europe/Berlin")
BASE = "https://darmstadt.gremien.info/oparl"
PAPERS = BASE + "/body/WD/paper"
PLENUM = BASE + "/organization/Stavo/meeting"
OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "ris"
OUTPUTS = ("papers_current.json", "runs.jsonl")
DEADLINES = {"kleine_anfrage": 21, "grosse_anfrage": 28, "dringliche_grosse_anfrage": 28}
MOTIONS = {"antrag", "pruefauftrag"}
COMMON_KEYS = ("paper_id", "reference", "title", "paper_type", "category", "date", "year",
               "originators", "web_url", "oparl_url", "first_seen_utc", "last_seen_utc")
INQUIRY_KEYS = ("deadline_days", "answer_status", "answer_date", "answer_source", "answer_days", "overdue")
MOTION_KEYS = ("motion_status", "decision_date", "decision_text", "followup_references")
RELATED = ("relatedPaper", "superordinatedPaper", "subordinatedPaper")
ANSWER = re.compile(r"\b(?:beantwortung|antwort(?:schreiben)?|stellungnahme des magistrats zur anfrage)\b", re.I)
REFERENCE = re.compile(r"(?<![\w/-])(?:(?:SV|V)-)?(\d{4}/\d{4})(?![\w/-])", re.I)
ACCESS = re.compile(r"login|sign.?in|anmeld|captcha|challenge|access denied|password|"
                    r"verify you are human|checking your browser|zu viele anfragen", re.I)
# Titles can include submitted contact information. Discard the whole label on a match.
CONTACT = re.compile(r"@|%40|mailto:|(?<!\d)0\d{7,}(?!\d)|(?:telefon|tel\.|mobil|fax|wohnhaft|wohnanschrift)\s*[:+\d]|"
                     r"(?<!\w)(?:\+\d|00\d|\(?0\d{2,5}\)?[ /-])(?:[\d ()/-]*\d){4}|"
                     r"\b\d{5}\s+[A-ZÄÖÜ]|\b[\wäöüß-]*(?:straße|strasse|str\.|weg|platz|gasse|allee|ring)"
                     r"\s+\d+\w?\b", re.I)


class Barrier(RuntimeError):
    """Zugangssperre. Keine weiteren Abrufe."""


@contextmanager
def data_lock():
    # Verzeichnissperre ohne Lockdatei. Parallelstarts sehen denselben Commit vollständig.
    fd = os.open(OUT_DIR.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def source_rows(path):
    """Liefert Datensätze mit physischer Startzeile, auch aus mehrzeiligen JSON-Arrays."""
    if not path.exists():
        return
    if path.suffix == ".jsonl":
        with path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                try:
                    yield number, json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{number}: {exc.msg}") from exc
        return

    content = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    whitespace = re.compile(r"[ \n\t\r]*")
    pos = whitespace.match(content).end()
    line = 1 + content.count("\n", 0, pos)
    if content[pos:pos + 1] != "[":
        raise ValueError(f"{path}:{line}: JSON-Array erwartet")

    def advance(start):
        nonlocal pos, line
        end = whitespace.match(content, start).end()
        line += content.count("\n", pos, end)
        pos = end

    advance(pos + 1)
    if content[pos:pos + 1] != "]":
        while True:
            try:
                row, end = decoder.raw_decode(content, pos)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{exc.lineno}: {exc.msg}") from exc
            yield line, row
            advance(end)
            if content[pos:pos + 1] == "]":
                break
            if content[pos:pos + 1] != ",":
                raise ValueError(f"{path}:{line}: Komma oder Array-Ende erwartet")
            advance(pos + 1)
    advance(pos + 1)
    if pos != len(content):
        raise ValueError(f"{path}:{line}: Unerwarteter Inhalt nach JSON-Array")


def label(value):
    s = " ".join(value.split()) if isinstance(value, str) else ""
    return "[redigiert]" if CONTACT.search(s) else s


def day(value):
    if not value:
        return None
    if "T" in value:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=BERLIN)
        d = stamp.astimezone(BERLIN).date()
    else:
        d = date.fromisoformat(value)
    return None if d == date(1970, 1, 1) else d


def public_url(url):
    if not isinstance(url, str) or re.search(r"[?#\s]", url) or CONTACT.search(url):
        return None
    resource = r"(?:paper|meeting|organization|agendaItem)/(?:[\w|-]|%7[Cc])+"
    collection = r"(?:body/WD/paper|organization/Stavo/meeting)(?:/page/\d+)?"
    return url if re.fullmatch(re.escape(BASE) + rf"/(?:{resource}|{collection})", url) else None



class Client:
    def __init__(self, session):
        self.session = session
        self.session.headers["User-Agent"] = USER_AGENT
        self.last = 0.0

    def get(self, url):
        if not public_url(url) or "/agendaItem/" in url:
            raise ValueError("Unexpected OParl resource URL")
        time.sleep(max(0, self.last + 0.35 - time.monotonic()))
        try:
            r = self.session.get(url, timeout=30, allow_redirects=False)
        finally:
            self.last = time.monotonic()
        if (r.status_code in {401, 403, 429} or r.headers.get("cf-mitigated", "").lower() == "challenge"
                or ACCESS.search(r.headers.get("Location", ""))):
            raise Barrier(f"Access barrier (HTTP {r.status_code})")
        if not r.content.lstrip().startswith(b"{") and ACCESS.search(r.text):
            raise Barrier("Challenge or login required")
        if r.is_redirect:
            raise ValueError("Unexpected OParl redirect")
        r.raise_for_status()
        obj = r.json()
        if not isinstance(obj, dict):
            raise ValueError("Expected OParl object")
        if any(ACCESS.search(str(obj.get(key, ""))) for key in ("error", "errors", "message", "detail")):
            raise Barrier("OParl access barrier")
        if not (str(obj.get("type", "")).startswith("https://schema.oparl.org/")
                or isinstance(obj.get("data"), list)) and ACCESS.search(r.text):
            raise Barrier("OParl access barrier")
        return obj


def papers(client, since, deleted_ids=None):
    page = client.get(PAPERS)
    # Inspect the page already fetched, then try the recent end of the collection.
    # Dates are not guaranteed monotonic, so never stop at a date boundary.
    pagination = page["pagination"]
    total_pages = pagination["totalPages"]
    max_total = pagination["totalElements"]
    seen = set()
    scanned_rows = 0
    number = 1
    while number <= total_pages:
        block = page if number == 1 else client.get(PAPERS + f"/page/{number}")
        current = block["pagination"]
        if (current["currentPage"] != number or not isinstance(block["data"], list)):
            raise Incomplete("Inconsistent OParl pagination")
        max_total = max(max_total, current["totalElements"])
        current_total_pages = current["totalPages"]
        if current_total_pages > total_pages:
            total_pages = current_total_pages
        if number < current_total_pages and not block["data"]:
            raise Incomplete("Incomplete OParl collection")
        scanned_rows += len(block["data"])
        seen_before = len(seen)
        for paper in reversed(block["data"]):
            url = paper["id"]
            if paper.get("deleted"):
                seen.add(url)
                if deleted_ids is not None:
                    deleted_ids.add(url)
                continue
            if url in seen:
                continue
            seen.add(url)
            submitted = day(paper.get("date"))
            if submitted and submitted >= since:
                yield paper
        if block["data"] and len(seen) == seen_before:
            raise Incomplete("Repeated OParl page")
        number += 1
    min_required = max_total if max_total < 20 else int(max_total * 0.95)
    if scanned_rows < min_required:
        raise Incomplete("Incomplete OParl collection")


def category(p):
    t = label(p.get("paperType")).casefold()
    name = " ".join((p.get("name") or "").casefold().split())
    for prefix, kind in (("dringliche grosse anfrage", "dringliche_grosse_anfrage"),
                         ("grosse anfrage", "grosse_anfrage"), ("kleine anfrage", "kleine_anfrage")):
        if t.startswith(prefix) or name.startswith(prefix):
            return kind
    if t in {"prüfantrag", "prüfauftrag"}:
        return "pruefauftrag"
    if t.endswith("antrag") or (t == "stadtverordnetenvorlage" and
                               re.match(r"(?:antrag|prüfauftrag|prüfantrag|dringlichkeitsantrag) ", name)):
        proposal = ((p.get("mainFile") or {}).get("text") or "").casefold().partition("begründung:")[0]
        if re.search(r"\bprüf(?:auftrag|antrag)\b", name + " " + proposal):
            return "pruefauftrag"
        return "antrag"
    if t.startswith("bericht") or re.match(r"(rückbericht|abschlussbericht|bericht des magistrats)\b", name):
        return "bericht"
    return "magistratsvorlage" if t == "magistratsvorlage" else "other"


def originators(p, kind, org_name):
    names = {org_name(o) for o in p.get("originatorOrganization", [])}
    if not names:
        if kind == "magistratsvorlage" or p.get("paperType") == "Magistratsvorlage":
            names.add("Magistrat")
        elif m := re.match(r"(?:.*?antrag|(?:dringliche )?(?:kleine|große) anfrage) der "
                           r"(fraktion(?:en)? .+?|[\wÜÄÖüäöß &/-]+?-Fraktion) vom\b",
                           label(p.get("name")), re.I):
            names.add(m[1].strip())
        elif kind in DEADLINES and (m := re.search(r"(?:stadtve?|stv)\..*?\(([^()]{1,60})\)\s+vom\b",
                                                   label(p.get("name")), re.I)):
            names.add(m[1])
        elif p.get("originatorPerson"):
            names.add("Stadtverordnete/r" if kind == "kleine_anfrage" else "Person (RIS)")
    return sorted(filter(None, names))


def result(text):
    """Recognize unambiguous recorded decisions. Ignore draft motions and multiple votes."""
    text = " ".join((text or "").split()).casefold()
    if "(v-nr." in text:
        text = text.split("(v-nr.", 1)[1].partition(")")[2]
    if "es wird beantragt:" in text:
        draft = text.rsplit("es wird beantragt:", 1)[1]
        decision = re.split(r"\b(?:beschluss|abstimmungsergebnis|beschlussfassung)\s*:\s*", draft, maxsplit=1)
        if len(decision) == 1:
            return "unknown", None
        text = decision[1]
    if re.search(r"\bnicht\b[^.!?;]{0,150}\b(?:überwiesen|verwiesen|angenommen|zurückgezogen)\b", text):
        return "unknown", None
    text = text.strip().rstrip(".!")
    rules = (
        (r"^zurückgezogen[.!]?$|\bder (?:prüfauftrag|antrag) (?:wird|wurde|ist) "
         r"(?:[^.!?;]{0,100} )?zurückgezogen\b", "withdrawn", "Zurückgezogen"),
        (r"^(?:angenommen|zugestimmt)$|\bdem antrag wird (?:einstimmig |mehrheitlich )?zugestimmt\b|"
         r"\bwird dem antrag (?:mit der prämisse )?zugestimmt\b|\bder antrag wird (?:einstimmig |mehrheitlich )?angenommen\b",
         "decided_adopted", "Angenommen"),
        (r"^abgelehnt$|\bder antrag wird (?:einstimmig |mehrheitlich )?abgelehnt\b|\bdem antrag wird nicht zugestimmt\b",
         "decided_rejected", "Abgelehnt"),
        (r"^(?:überwiesen|verwiesen)$|\bder antrag wird [^.]{0,150}\b(?:verwiesen|überwiesen)\b|"
         r"\bder antrag wird [^.]{0,120}in geschäftsordnungs(?:ge)?mäßige behandlung gegeben\b",
         "referred", "Verwiesen"),
        (r"^erledigt$|\bder (?:prüfauftrag|antrag) ist (?:damit )?erledigt\b", "reported_done", "Erledigt"),
        (r"\bder antrag wird [^.]{0,120}zurückgestellt\b", "open", None),
    )
    matches = [(s, v) for pattern, s, v in rules if re.search(pattern, text)]
    return matches[0] if len(matches) == 1 else ("unknown", None)


class Evidence:
    def __init__(self, client):
        self.client = client
        self.meetings = {}
        self.organizations = {}
        self.linked_papers = {}

    def org_name(self, org):
        if isinstance(org, dict):
            return label(org.get("name"))
        if org not in self.organizations:
            self.organizations[org] = label(self.client.get(org).get("name"))
        return self.organizations[org]

    def cache_meeting(self, obj, alias_url=None):
        items = {}
        if not obj.get("cancelled") and not obj.get("deleted"):
            for a in obj.get("agendaItem", []):
                if a.get("public") is False or a.get("deleted"):
                    continue
                file = a.get("resolutionFile") or {}
                text = a.get("result") or a.get("resolutionText") or a.get("resolution") or file.get("text") or ""
                if not isinstance(text, str):
                    text = ""
                items[a["id"]] = (result(text), bool(re.search(
                    r"\b(?:die anfrage (?:wird|wurde) (?:durch den magistrat )?beantwortet|"
                    r"der magistrat beantwortet die anfrage)\b", text, re.I)))
        entry = day(obj.get("start")), items
        mid = obj["id"]
        self.meetings[mid] = entry
        if "/meeting/ni_" in mid:
            self.meetings.setdefault(mid.replace("/meeting/ni_", "/meeting/", 1), entry)
        if alias_url:
            self.meetings[alias_url] = entry

    def meeting(self, url):
        if url not in self.meetings:
            self.cache_meeting(self.client.get(url), alias_url=url)
        return self.meetings[url]

    def plenary(self, p):
        for c in p.get("consultation", []):
            if BASE + "/organization/Stavo" not in c.get("organization", []):
                continue
            when, items = self.meeting(c["meeting"])
            if c.get("agendaItem") in items and when:
                verdict, answered = items[c["agendaItem"]]
                yield when, verdict, answered

    def links(self, p):
        for field in RELATED:
            for obj in p.get(field, []):
                if isinstance(obj, str):
                    if obj not in self.linked_papers:
                        self.linked_papers[obj] = paper_metadata(self.client.get(obj))
                    obj = self.linked_papers[obj]
                if not obj.get("deleted"):
                    yield obj


def paper_metadata(p):
    return {k: p.get(k) for k in ("id", "reference", "name", "date", "paperType", "deleted")}


def is_answer(p):
    return ANSWER.match(p.get("paperType") or "") or ANSWER.match(p.get("name") or "")


def inquiry(p, evidence, start, today, deadline):
    candidates = []
    for f in [p.get("mainFile"), *p.get("auxiliaryFile", [])]:
        if f and not f.get("deleted") and ANSWER.search(f.get("name", "")):
            source = "main_file" if f is p.get("mainFile") else "auxiliary_file"
            candidates.append((day(f.get("date")), source))
    for obj in evidence.links(p):
        if is_answer(obj):
            candidates.append((day(obj.get("date")), "related_paper"))
    for when, _, answered in evidence.plenary(p):
        if answered:
            candidates.append((when, "consultation"))
    candidates = [(d, source) for d, source in candidates if d is None or start <= d <= today]
    dated = sorted((d, source) for d, source in candidates if d)
    answered, source = dated[0] if dated else (None, candidates[0][1] if candidates else "none")
    acknowledged = p.get("acknowledged", False)
    if not dated and acknowledged:
        for field in ("meeting_date", "resolution_date"):
            try:
                candidate = day(p.get(field))
            except (TypeError, ValueError):
                continue
            if candidate:
                acknowledged = start <= candidate <= today
                if acknowledged:
                    answered, source = candidate, "consultation_meeting"
                break
        if acknowledged and source == "none":
            source = "consultation"
    status = "answered" if candidates or acknowledged else "unknown"
    if status == "unknown" and str(p.get("status", "")).casefold() in {"offen", "unbeantwortet"}:
        status = "open"
        source = "consultation" if "acknowledged" in p else "status"
    days = (answered - start).days if answered else None
    return dict(deadline_days=deadline, answer_status=status, answer_source=source,
                answer_date=answered.isoformat() if answered else None, answer_days=days,
                overdue=days > deadline if days is not None else status == "open" and (today - start).days > deadline)


MONTHS = "januar februar märz april mai juni juli august september oktober november dezember".split()
ACKNOWLEDGED = re.compile(r"(?:beantwortung|antwort)\b[^.]{0,130}zur kenntnis", re.I)


def submission_date(title):
    match = re.search(r"\bvom\s+(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\b", title, re.I)
    if match:
        return date(int(match[3]), int(match[2]), int(match[1]))
    match = re.search(r"\bvom\s+(\d{1,2})\.\s*([a-zä]+)\s+(\d{4})\b", title.casefold())
    if match and match[2] in MONTHS:
        return date(int(match[3]), MONTHS.index(match[2]) + 1, int(match[1]))
    return None


def agenda_inquiry_pages(client, since, today, evidence):
    """Some inquiries exist only as unlinked public agenda items, with no paper reference."""
    url = PLENUM
    total_pages = None
    seen_pages = set()
    seen_items = set()
    while url:
        if url in seen_pages:
            raise Incomplete("Cyclic Stavo meeting pagination")
        seen_pages.add(url)
        page = client.get(url)
        number = len(seen_pages)
        next_url = page["links"].get("next")
        if "pagination" in page:
            pagination = page["pagination"]
            total_pages = max(total_pages or 0, pagination["totalPages"])
            if pagination["currentPage"] != number or (total_pages and number > total_pages):
                raise Incomplete("Inconsistent Stavo meeting page number")
        if total_pages is not None:
            expected_next = PLENUM + f"/page/{number + 1}" if number < total_pages else None
            if next_url != expected_next:
                raise Incomplete("Incomplete Stavo meeting pagination")
        records = []
        for meeting in page["data"]:
            if evidence is not None:
                evidence.cache_meeting(meeting)
            when = day(meeting.get("start"))
            if not when or not since <= when <= today or meeting.get("cancelled") or meeting.get("deleted"):
                continue
            for item in meeting.get("agendaItem", []):
                if not item.get("public") or item.get("deleted") or item.get("consultation"):
                    continue
                title = item.get("name", "")
                instrument = re.sub(r"^beantwortung\s+(?:der\s+)?", "", title, flags=re.I)
                kind = category({"name": instrument})
                if kind not in DEADLINES:
                    continue
                submitted = submission_date(title)
                if not submitted or not since <= submitted <= when or item["id"] in seen_items:
                    continue
                seen_items.add(item["id"])
                paper_type = {"kleine_anfrage": "Kleine Anfrage", "grosse_anfrage": "Große Anfrage",
                              "dringliche_grosse_anfrage": "Dringliche Große Anfrage"}[kind]
                resolution = item.get("resolutionFile") or {}
                text = resolution.get("text") or ""
                records.append(dict(
                    id=item["id"], name=title, paperType=paper_type, date=submitted.isoformat(),
                    meeting_date=when.isoformat(), resolution_date=resolution.get("date"),
                    auxiliaryFile=item.get("auxiliaryFile", []),
                    status="offen" if re.search(r"beantwortung (?:noch )?nicht vorliegt", text, re.I) else "",
                    acknowledged=bool(ACKNOWLEDGED.search(text)) and "nicht vorliegt" not in text.casefold(),
                ))
        yield records
        url = next_url


def agenda_inquiries(client, since, today, evidence=None):
    yield from chain.from_iterable(agenda_inquiry_pages(client, since, today, evidence))


def snapshot_papers(client, evidence, since, today, limit, deleted_ids):
    if not limit:
        yield from agenda_inquiries(client, since, today, evidence)
        yield from papers(client, since, deleted_ids)
        return
    # Recent unlinked inquiries appear on the first Stavo page. Try papers
    # before paging through older meetings to fill the rest of a small sample.
    pages = agenda_inquiry_pages(client, since, today, evidence)
    yield from islice(chain(next(pages, []), papers(client, since, deleted_ids), chain.from_iterable(pages)), limit)


def title_withdrawal(title):
    """Return a withdrawal event, retaining an unknown event date as None."""
    match = re.search(r"\bzurückgezogen(?:\s+am\s+(\d{1,2}\.\d{1,2}\.\d{4}))?[.!]?\s*$", title, re.I)
    if not match or re.search(r"\b(?:nicht|soll|sollen|falls|wenn)\b[^.!?;]*$", title[:match.start()], re.I):
        return None
    preceding = re.search(r"\bam (\d{1,2}\.\d{1,2}\.\d{4})\b[^.!?;]*$", title[:match.start()], re.I)
    raw_date = match[1] or (preceding[1] if preceding else None)
    try:
        when = datetime.strptime(raw_date, "%d.%m.%Y").date() if raw_date else None
    except ValueError:
        when = None
    return when, ("withdrawn", "Zurückgezogen")


def normalize(p, evidence, stamp):
    kind = category(p)
    start = day(p["date"])
    today = stamp.astimezone(BERLIN).date()
    url = p["id"]
    if not public_url(url):
        raise ValueError("Invalid paper resource URL")
    paper_id = url.rsplit("/", 1)[1]
    if re.fullmatch(re.escape(BASE) + r"/agendaItem/[\w%|-]+", url):
        paper_id = "agenda:" + paper_id
    elif not re.fullmatch(re.escape(BASE) + r"/paper/\d+", url):
        raise ValueError("Invalid paper ID")
    row = dict(paper_id=paper_id, reference=label(p.get("reference")), title=label(p.get("name")),
               paper_type=label(p.get("paperType")), category=kind, date=start.isoformat(), year=start.year,
               originators=originators(p, kind, evidence.org_name), web_url=public_url(p.get("web")),
               oparl_url=url, first_seen_utc=stamp.isoformat(), last_seen_utc=stamp.isoformat())
    if kind in DEADLINES:
        row.update(inquiry(p, evidence, start, today, DEADLINES[kind]))
    if kind in MOTIONS:
        events = sorted((when, verdict) for when, verdict, _ in evidence.plenary(p) if start <= when <= today)
        when, (status, text) = events[-1] if events else (None, ("unknown", None))
        withdrawal = title_withdrawal(p.get("name") or "")
        if withdrawal:
            withdrawn_on, verdict = withdrawal
            if (withdrawn_on is None or start <= withdrawn_on <= today
                    and (when is None or when <= withdrawn_on or status == "unknown")):
                when, (status, text) = withdrawn_on, verdict
        row.update(motion_status=status, decision_date=when.isoformat() if when and text else None,
                   decision_text=text, followup_references=[])
    return project(row)


class Incomplete(RuntimeError):
    """Collection changed during pagination, or a required detail could not be read."""


def link_answers(rows, answers, today):
    inquiries = {row["oparl_url"]: row for row in rows if row["category"] in DEADLINES}
    for answer, urls in answers:
        for url in urls:
            row = inquiries.get(url)
            if not row or not row["date"] <= answer["date"] <= today.isoformat():
                continue
            if row["answer_date"] and row["answer_date"] <= answer["date"]:
                continue
            days = (day(answer["date"]) - day(row["date"])).days
            row.update(answer_status="answered", answer_source="related_paper", answer_date=answer["date"],
                       answer_days=days, overdue=days > row["deadline_days"])


REPORT_CONTEXT = re.compile(r"\b(?:prüfungsergebnis|(?:abschluss|rück)?bericht(?:svorlage)?|umsetzung|"
                            r"zum antrag|hier:\s*(?:prüfauftrag|antrag)|zu\s+(?:sv|v)-)\b", re.I)


def report_candidate(kind, title):
    return kind == "bericht" or (kind not in MOTIONS and kind not in DEADLINES and REPORT_CONTEXT.search(title))


def link_reports(rows, reports):
    by_ref = defaultdict(list)
    by_url = {row["oparl_url"]: row for row in rows if row["category"] in MOTIONS}
    for motion in by_url.values():
        match = REFERENCE.fullmatch(motion["reference"])
        if match:
            by_ref[match[1]].append(motion)
    for report, links in reports:
        targets = {url for url in links if url in by_url}
        if not targets and REPORT_CONTEXT.search(report["title"]):
            refs = set(REFERENCE.findall(report["title"]))
            if len(refs) == 1:
                matches = by_ref[refs.pop()]
                if len(matches) == 1:
                    targets.add(matches[0]["oparl_url"])
        for url in targets:
            motion = by_url[url]
            if report["reference"] and report["date"] >= motion["date"]:
                refs = set(motion["followup_references"])
                refs.add(report["reference"])
                motion["followup_references"] = sorted(refs)
                completion = re.search(r"\b(?:abschlussbericht|prüfauftrag erledigt)\b", report["title"], re.I)
                if (completion and motion.get("motion_status") != "withdrawn"
                        and report["date"] >= (motion.get("decision_date") or "")):
                    motion.update(motion_status="reported_done", decision_text="Beantwortet/Bericht",
                                  decision_date=report["date"])


def project(row):
    fields = COMMON_KEYS
    if row["category"] in DEADLINES:
        fields += INQUIRY_KEYS
    if row["category"] in MOTIONS:
        fields += MOTION_KEYS
    clean = {key: row[key] for key in fields}
    for key in ("title", "paper_type", "reference", "decision_text"):
        if clean.get(key) is not None:
            clean[key] = label(clean[key])
    for key in ("originators", "followup_references"):
        if key in clean:
            if not isinstance(clean[key], list):
                raise ValueError(f"Expected array for {key}")
            clean[key] = [label(value) for value in clean[key]]
    for key in ("web_url", "oparl_url"):
        clean[key] = public_url(clean[key])
    return clean


def finish_pending(out):
    pending = out / ".pending"
    if pending.exists():
        for name in OUTPUTS:
            if (pending / name).exists():
                (pending / name).replace(out / name)
        pending.rmdir()


def persist(out, rows, run):
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as directory:
        stage = Path(directory)
        papers_file, log_file = (stage / name for name in OUTPUTS)
        papers_file.write_text(json.dumps([project(r) for r in rows], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        old_log = out / log_file.name
        with log_file.open("wb") as target:
            if old_log.exists():
                with old_log.open("rb") as source:
                    shutil.copyfileobj(source, target)
                    if source.tell():
                        source.seek(-1, 2)
                        if source.read(1) != b"\n":
                            target.write(b"\n")
            target.write((json.dumps(run, ensure_ascii=False) + "\n").encode())
        for path in (papers_file, log_file):
            path.chmod(0o644)
        stage.replace(out / ".pending")
        finish_pending(out)


def snapshot(since, limit, dry_run):
    with data_lock():
        if dry_run and (OUT_DIR / ".pending").exists():
            raise ValueError("Interrupted write: run a regular snapshot first")
        if not dry_run:
            finish_pending(OUT_DIR)
        stamp = datetime.now(timezone.utc)
        path = OUT_DIR / OUTPUTS[0]
        current = {row["paper_id"]: project(row) for _, row in source_rows(path)}
        deleted_ids = set()
        fetched, reports, answers = [], [], []
        with requests.Session() as session:
            client = Client(session)
            evidence = Evidence(client)
            for p in snapshot_papers(client, evidence, since, stamp.astimezone(BERLIN).date(), limit, deleted_ids):
                row = normalize(p, evidence, stamp)
                old = current.get(row["paper_id"])
                if old:
                    row["first_seen_utc"] = old["first_seen_utc"]
                current[row["paper_id"]] = row
                fetched.append(row)
                if is_answer(p):
                    answers.append((row, [obj["id"] for obj in evidence.links(p)]))
                if report_candidate(row["category"], row["title"]):
                    links = [obj["id"] if isinstance(obj, dict) else obj
                             for field in RELATED for obj in p.get(field, [])
                             if not isinstance(obj, dict) or not obj.get("deleted")]
                    reports.append((row, links))
                elif row["category"] in MOTIONS:
                    for obj in evidence.links(p):
                        if report_candidate(category(obj), label(obj.get("name"))) and obj.get("date"):
                            report = dict(reference=label(obj.get("reference")), title=label(obj.get("name")),
                                          date=obj["date"])
                            reports.append((report, [row["oparl_url"]]))
        if not limit:
            for url in deleted_ids:
                if re.fullmatch(re.escape(BASE) + r"/paper/\d+", url):
                    current.pop(url.rsplit("/", 1)[1], None)
        link_answers(current.values(), answers, stamp.astimezone(BERLIN).date())
        link_reports(current.values(), reports)
        run = dict(run_id=str(uuid4()), timestamp_utc=stamp.isoformat(), timestamp_local=stamp.astimezone(BERLIN).isoformat(),
                   source=PAPERS, meeting_source=PLENUM, since=since.isoformat(), limit=limit, partial_limit=bool(limit), total_papers=len(fetched),
                   by_category=Counter(r["category"] for r in fetched),
                   by_answer_status=Counter(r["answer_status"] for r in fetched if "answer_status" in r),
                   by_motion_status=Counter(r["motion_status"] for r in fetched if "motion_status" in r))
        summary = dict(run)
        if dry_run:
            summary["sample"] = fetched[:3]
            summary["sample_answer_days"] = [r["answer_days"] for r in fetched if r.get("answer_days") is not None][:5]
        else:
            persist(OUT_DIR, sorted(current.values(), key=lambda r: (r["date"], r["reference"], r["paper_id"])), run)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0


RUN_SCHEMA = """run_id TEXT PRIMARY KEY NOT NULL, timestamp_utc TEXT NOT NULL, timestamp_local TEXT NOT NULL,
    source TEXT, meeting_source TEXT, since TEXT, limit_val INTEGER, total_papers INTEGER, by_category_json TEXT"""
PAPER_SCHEMA = """paper_id TEXT PRIMARY KEY NOT NULL, reference TEXT, title TEXT, paper_type TEXT, category TEXT,
    date TEXT NOT NULL, year INTEGER NOT NULL, originators_json TEXT, web_url TEXT, oparl_url TEXT, first_seen_utc TEXT,
    last_seen_utc TEXT, deadline_days INTEGER, answer_status TEXT, answer_date TEXT, answer_source TEXT,
    answer_days INTEGER, overdue INTEGER, motion_status TEXT, decision_date TEXT, decision_text TEXT,
    followup_references_json TEXT"""


def database_row(table, source):
    if not isinstance(source, dict):
        raise ValueError("Expected JSON object")
    if table == "runs":
        keys = ("run_id", "timestamp_utc", "timestamp_local", "source", "meeting_source", "since", "total_papers")
        row = {key: source[key] for key in keys}
        row.update(limit_val=source["limit"], by_category_json=json.dumps(source["by_category"], ensure_ascii=False))
    else:
        row = project(source)
        for key in ("originators", "followup_references"):
            if key in row:
                if not isinstance(row[key], list):
                    raise ValueError(f"Expected array for {key}")
                row[key + "_json"] = json.dumps(row.pop(key), ensure_ascii=False)
    return row


def build_db():
    target = OUT_DIR.parent / "ris.sqlite"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as stage:
        temp = Path(stage) / target.name
        with closing(sqlite3.connect(temp)) as db, db:
            for table, filename, schema in (("papers", OUTPUTS[0], PAPER_SCHEMA), ("runs", OUTPUTS[1], RUN_SCHEMA)):
                db.execute(f"CREATE TABLE {table} ({schema})")
                columns = [field[1] for field in db.execute(f"PRAGMA table_info({table})")]
                insert = f"INSERT INTO {table} VALUES ({', '.join('?' for _ in columns)})"
                path = OUT_DIR / filename
                for line, source in source_rows(path):
                    try:
                        row = database_row(table, source)
                        db.execute(insert, [row.get(key) for key in columns])
                    except (KeyError, ValueError, TypeError, sqlite3.Error, OverflowError) as exc:
                        raise ValueError(f"{path}:{line}: {exc}") from exc
            for key in ("category", "year", "answer_status", "motion_status", "overdue", "date"):
                db.execute(f"CREATE INDEX papers_{key} ON papers({key})")
        temp.chmod(0o644)
        temp.replace(target)
    return target


def inquiry_metrics(rows, deadline=None):
    counts = Counter(row["answer_status"] for row in rows)
    dated = [r for r in rows if r["answer_status"] == "answered" and r["answer_days"] is not None]
    durations = sorted(r["answer_days"] for r in dated)
    late = sum(r["answer_days"] > r["deadline_days"] for r in dated)
    n = len(durations)
    metrics = dict(total=len(rows), answered_count=counts["answered"], answered_dated_count=n,
                   overdue_answered_count=late, on_time_rate=(n - late) / n if n else None,
                   median_answer_days=statistics.median(durations) if n else None,
                   p90_answer_days=durations[math.ceil(0.9 * n) - 1] if n else None)
    if deadline is not None:
        metrics.update(deadline_days=deadline, open_count=counts["open"], unknown_count=counts["unknown"],
                       overdue_open_count=sum(r["answer_status"] == "open" and r["overdue"] for r in rows))
    return metrics


def open_item(row, reference):
    keys = ("paper_id", "reference", "title", "paper_type", "category", "date", "web_url", "oparl_url")
    item = {key: row[key] for key in keys}
    item.update(originators=json.loads(row["originators_json"]), days_open=(reference - date.fromisoformat(row["date"])).days)
    return item


def inquiries_overview(papers, reference):
    small, large, overdue = [], [], []
    years = defaultdict(list)
    for row in papers:
        if row["category"] not in DEADLINES:
            continue
        row = dict(row)
        start = day(row["date"])
        status = row["answer_status"]
        row["overdue"] = status == "open" and (reference - start).days > row["deadline_days"]
        if status == "answered":
            answered = day(row["answer_date"])
            row["answer_days"] = (answered - start).days if answered else None
            row["overdue"] = bool(answered and row["answer_days"] > row["deadline_days"])
        group = small if row["category"] == "kleine_anfrage" else large
        group.append(row)
        years[row["year"]].append(row)
        if row["answer_status"] == "open" and row["overdue"]:
            item = open_item(row, reference)
            item["days_overdue"] = item["days_open"] - row["deadline_days"]
            overdue.append(item)
    return dict(kleine_anfragen=inquiry_metrics(small, 21), grosse_anfragen=inquiry_metrics(large, 28),
                by_year={str(y): inquiry_metrics(rows) for y, rows in sorted(years.items())},
                open_overdue_inquiries=sorted(overdue, key=lambda r: (-r["days_overdue"], r["date"], r["paper_id"])))


def motions_overview(papers, reference):
    categories, statuses = Counter(), Counter()
    open_motions = []
    with_report = 0
    for row in papers:
        category = row["category"]
        if category not in MOTIONS:
            continue
        status = row["motion_status"]
        has_report = bool(json.loads(row["followup_references_json"]))
        categories[category] += 1
        statuses[status] += 1
        with_report += has_report
        if status in ("open", "referred") or (category == "pruefauftrag" and status == "decided_adopted" and not has_report):
            item = open_item(row, reference)
            item.update(motion_status=status, decision_date=row["decision_date"])
            open_motions.append(item)
    open_motions.sort(key=lambda r: (r["date"], r["paper_id"]))
    status_names = ("open", "decided_adopted", "decided_rejected", "referred", "reported_done", "withdrawn", "unknown")
    overview = dict(total=sum(categories.values()), pruefauftraege_total=categories["pruefauftrag"],
                    antraege_total=categories["antrag"], by_motion_status={s: statuses[s] for s in status_names},
                    with_followup_report_count=with_report, open_motions=open_motions[:200],
                    open_motions_total=len(open_motions))
    for age in (90, 180, 365):
        overview[f"open_or_referred_gt_{age}d"] = sum(r["days_open"] > age for r in open_motions)
    return overview


def export_kpi():
    with closing(sqlite3.connect(build_db())) as db:
        db.row_factory = sqlite3.Row
        rows = list(db.execute("SELECT * FROM papers"))
        runs = list(db.execute("SELECT timestamp_utc, timestamp_local, since, limit_val FROM runs"))
    now = datetime.now(timezone.utc)
    latest = max(runs, key=lambda r: datetime.fromisoformat(r["timestamp_utc"]), default=None)
    reference = (datetime.fromisoformat(latest["timestamp_utc"]) if latest else now).astimezone(BERLIN).date()
    dates = [r["date"] for r in rows]
    observations = [r["last_seen_utc"] for r in rows if r["last_seen_utc"]]
    summary = dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(BERLIN).isoformat(),
                   run_count=len(runs), paper_count=len(rows),
                   date_range=dict(min_date=min(dates, default=None), max_date=max(dates, default=None),
                                   last_run_local=latest["timestamp_local"] if latest else None,
                                   last_run_since=latest["since"] if latest else None,
                                   last_run_limit=latest["limit_val"] if latest else None,
                                   oldest_last_seen_utc=min(observations, default=None)),
                   inquiries_overview=inquiries_overview(rows, reference), motions_overview=motions_overview(rows, reference))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT_DIR) as stage:
        temp = Path(stage) / "kpi_summary.json"
        temp.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.chmod(0o644)
        temp.replace(OUT_DIR / temp.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--build-db", action="store_true")
    parser.add_argument("--export-kpi", action="store_true")
    parser.add_argument("--since", type=date.fromisoformat, default=date(2021, 4, 1))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not (args.snapshot or args.build_db or args.export_kpi):
        parser.error("Choose --snapshot, --build-db or --export-kpi")
    if args.dry_run and not args.snapshot:
        parser.error("--dry-run requires --snapshot")
    if args.since > datetime.now(BERLIN).date():
        parser.error("--since must not be in the future")
    if args.limit < 0:
        parser.error("--limit must be nonnegative")
    try:
        status = 0
        if args.snapshot:
            try:
                status = snapshot(args.since, args.limit, args.dry_run)
            except Incomplete as exc:
                print(exc, file=sys.stderr)
                status = 3
        if status == 0 and (args.build_db or args.export_kpi) and (not args.snapshot or (OUT_DIR / OUTPUTS[0]).exists()):
            OUT_DIR.parent.mkdir(parents=True, exist_ok=True)
            with data_lock():
                finish_pending(OUT_DIR)
                if args.export_kpi:
                    export_kpi()
                else:
                    build_db()
        return status
    except (Barrier, ValueError, OSError, requests.RequestException, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
