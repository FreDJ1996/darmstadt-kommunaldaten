#!/usr/bin/env python3
"""Erfasst Namensnennungen und zugeordnete direkte Rede im Darmstädter Pressearchiv."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import unquote, urljoin

import requests
from bs4 import BeautifulSoup

from sync_presse import HEADERS, LIST_URL, parse_german_date
from sync_ris_kpi import BERLIN, Barrier, source_rows

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "presse_kpi"
ARTICLE_KEYS = ("slug", "url", "date", "title", "mentions")
OUTPUTS = ("articles_current.json", "runs.jsonl")
DETAIL = LIST_URL + "/einzelansicht/"
PUBLIC = re.compile(re.escape(LIST_URL) + r"(?:/seite-[1-9]\d*|/einzelansicht/[\w-]+)?")
ACCESS = re.compile(r"captcha|challenge|login|sign.?in|anmeldeseite|access denied|just a moment|zugriff verweigert", re.I)


def person(name, role, party, titles, first=None, is_ob=False):
    given, surname = name.rsplit(" ", 1)
    first = first or re.escape(given)
    pattern = rf"\b(?:(?:{titles})\s+(?:(?:{first})\s+)?|(?:{first})\s+){surname}\b"
    return dict(name=name, role=role, party=party, is_ob=is_ob, pattern=re.compile(pattern, re.I))


PEOPLE = {
    "hanno_benz": person("Hanno Benz", "Oberbürgermeister", "SPD", "Oberbürgermeister|OB", is_ob=True),
    "barbara_akdeniz": person("Barbara Akdeniz", "Bürgermeisterin", "Grüne", "Bürgermeisterin|Stadträtin|Sozialdezernentin"),
    "andre_schellenberg": person("André Schellenberg", "Stadtkämmerer", "CDU", "Stadtkämmerer|Stadtrat|Finanzdezernent"),
    "michael_kolmer": person("Michael Kolmer", "Stadtrat", "Grüne", "Stadtrat|Dezernent|Umweltdezernent|Klimaschutzdezernent|Klimadezernent|"
                        "Mobilitätsdezernent|Planungsdezernent|Grünflächendezernent"),
    "holger_kloetzner": person("Holger Klötzner", "Stadtrat", "Volt", "Stadtrat|Dezernent|Schuldezernent|Digitalisierungsdezernent|Digitaldezernent|Bildungsdezernent"),
    "paul_georg_wandrey": person("Paul Georg Wandrey", "Stadtrat", "CDU", "Stadtrat|Dezernent|Verkehrsdezernent|Baudezernent", r"Paul(?:\s+Georg)?"),
    "jochen_partsch": person("Jochen Partsch", "Oberbürgermeister a. D.", "Grüne", "Oberbürgermeister|OB", is_ob=True),
}

QUOTE = re.compile(r'„[^“”]+[“”]|"[^"]+"|»[^«]+«')
VERB = (r"(?:sagt[e]?|erklärt[e]?|betont[e]?|unterstreicht|unterstrich|freut[e]?|hebt|hob|führt[e]?|"
        r"ergänzt[e]?|stellt[e]?|appelliert[e]?|dankt[e]?|weist|wies|kündigt[e]?|teilt[e]?)")
# Nur die unmittelbar an das Zitat anschließende Redeeinleitung auswerten.
SPEAKER = r"(?P<who>@[a-z_]+@)"
PARTICLE = r"(?:\s+(?:sich|hervor|aus|klar|(?:darauf\s+)?hin|an|mit))?"
LEAD = re.compile(SPEAKER + r"(?:\s*:\s*|\s+" + VERB + PARTICLE + r"\s*[.!:–-]?\s*)$", re.I)
AFTER = re.compile(r"^\s*[,–.\-]?\s*(?:(?:das|dies|dazu)\s+)?(?:so|" + VERB + ")" +
                   PARTICLE + r"\s+(?:(?:der|die)\s+)?" + SPEAKER, re.I)



def mentions(title, teaser, body):
    fields = (title, teaser, body)
    marked = "\n\n".join(fields)
    found = {}
    for key, info in PEOPLE.items():
        pattern = info["pattern"]
        counts = [len(pattern.findall(field)) for field in fields]
        if sum(counts):
            found[key] = dict(person_id=key, mention_count=sum(counts), in_title=bool(sum(counts[:2])), quoted=False)
            marked = pattern.sub("@" + key + "@", marked)
    for quote in QUOTE.finditer(marked):
        for speaker in (LEAD.search(marked[:quote.start()]), AFTER.match(marked[quote.end():])):
            if speaker and (key := speaker["who"][1:-1]) in found:
                found[key]["quoted"] = True
    return list(found.values())


class Incomplete(RuntimeError):
    """Unerwartete oder unvollständige Archivstruktur."""


class Client:
    def __init__(self, session):
        self.session = session
        self.last = 0

    def get(self, url):
        if not PUBLIC.fullmatch(unquote(url)):
            raise ValueError(f"Unzulässige Presse-URL: {url}")
        time.sleep(max(0, self.last + 0.35 - time.monotonic()))
        try:
            response = self.session.get(url, headers=HEADERS, timeout=30, allow_redirects=False)
        finally:
            self.last = time.monotonic()
        if (response.status_code in {401, 403, 429} or response.headers.get("cf-mitigated") == "challenge"
                or ACCESS.search(response.headers.get("Location", ""))):
            raise Barrier(f"Zugangssperre bei {url} (HTTP {response.status_code})")
        soup = BeautifulSoup(response.content, "lxml")
        if (any(ACCESS.search(tag.get_text(" ", strip=True)) for tag in soup.select("title,h1") if
                not tag.find_parent(class_="news-single")) or soup.select_one(
                    'input[type=password], #challenge-form, .g-recaptcha, form[action*="login"]')
                or (not soup.select_one(".news-single,.news-list-view") and ACCESS.search(response.text))):
            raise Barrier(f"Zugangssperre bei {url}")
        if 300 <= response.status_code < 400:
            raise Incomplete(f"Unerwartete Weiterleitung bei {url}")
        response.raise_for_status()
        return soup


def published(container):
    tag = container.select_one("time")
    value = parse_german_date(tag.get_text(" ", strip=True) if tag else "")
    if value == "unbekannt":
        raise Incomplete("Veröffentlichungsdatum fehlt")
    return value


def overview(soup):
    listing = soup.select_one(".news-list-view")
    if not listing:
        raise Incomplete("Presseübersicht fehlt")
    rows = []
    for card in listing.select(".article"):
        link = card.select_one('a[href*="/einzelansicht/"]')
        if not link:
            raise Incomplete("Artikellink fehlt")
        url = urljoin(LIST_URL, link["href"])
        if not PUBLIC.fullmatch(unquote(url)) or not url.startswith(DETAIL):
            raise ValueError(f"Ungültiger Artikellink: {url}")
        rows.append((url, published(card)))
    if not rows:
        raise Incomplete("Leere Presseübersicht")
    pages = [int(m[1]) for a in listing.select("nav a[href]") if (m := re.search(r"/seite-(\d+)$", a["href"]))]
    return rows, max(pages, default=1)


def parse_article(url, soup):
    container = soup.select_one(".news-single")
    if not container or not container.h1:
        raise Incomplete(f"Artikelüberschrift fehlt: {url}")
    body = container.select_one(".news-description-text, .news-text-wrap")
    if not body:
        raise Incomplete(f"Artikeltext fehlt: {url}")
    title = container.h1.get_text(" ", strip=True)
    teaser = container.select_one(".teaser-text")
    paragraphs = body.find_all(["p", "li", "h2", "h3"])
    text = "\n\n".join(p.get_text(" ", strip=True) for p in paragraphs if not p.find_parent(["li", "p"]))
    return dict(slug=url[len(DETAIL):], url=url, date=published(container), title=title,
                mentions=mentions(title, teaser.get_text(" ", strip=True) if teaser else "",
                                  text or body.get_text(" ", strip=True)))


def articles():
    path = OUT_DIR / OUTPUTS[0]
    rows = {}
    for line, source in source_rows(path):
        try:
            row = {k: source[k] for k in ARTICLE_KEYS}
            date.fromisoformat(row["date"])
            row["mentions"] = [{k: mention[k] for k in ("person_id", "in_title", "mention_count", "quoted")}
                               for mention in row["mentions"]]
            ids = [m["person_id"] for m in row["mentions"]]
            if len(set(ids)) != len(ids) or set(ids) - PEOPLE.keys() or row["slug"] in rows:
                raise ValueError("Doppelte oder unbekannte Kennung")
            rows[row["slug"]] = row
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
    return rows


@contextmanager
def data_lock():
    fd = os.open(OUT_DIR.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def finish_pending():
    stage = OUT_DIR / ".pending"
    if stage.exists():
        for name in OUTPUTS:
            if (stage / name).exists():
                (stage / name).replace(OUT_DIR / name)
        stage.rmdir()


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o644)


def persist(rows, run):
    OUT_DIR.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT_DIR) as tmp:
        stage = Path(tmp)
        write_json(stage / OUTPUTS[0], sorted(rows.values(), key=lambda r: (r["date"], r["slug"])))
        path = stage / OUTPUTS[1]
        old = OUT_DIR / path.name
        with path.open("wb") as target:
            if old.exists() and old.stat().st_size:
                with old.open("rb") as source:
                    shutil.copyfileobj(source, target)
                    source.seek(-1, 2)
                    if source.read() != b"\n":
                        target.write(b"\n")
            target.write((json.dumps(run) + "\n").encode())
        path.chmod(0o644)
        stage.replace(OUT_DIR / ".pending")
        finish_pending()


def snapshot(since, limit, full, dry_run):
    rows = articles()
    fetched = pages = 0
    visited = set()
    observed = Counter()
    quoted = Counter()
    with requests.Session() as session:
        client = Client(session)
        while True:
            pages += 1
            url = LIST_URL if pages == 1 else f"{LIST_URL}/seite-{pages}"
            cards, last = overview(client.get(url))
            if all(day < since for _, day in cards):
                break
            for url, day in cards:
                slug = url[len(DETAIL):]
                if day < since or slug in visited or (slug in rows and not full):
                    continue
                row = parse_article(url, client.get(url))
                if row["date"] != day:
                    raise Incomplete(f"Datum weicht von Übersicht ab: {url}")
                rows[slug] = row
                visited.add(slug)
                for mention in row["mentions"]:
                    observed[mention["person_id"]] += 1
                    quoted[mention["person_id"]] += int(mention["quoted"])
                fetched += 1
                if fetched == limit:
                    break
            if pages >= last or (limit and fetched == limit):
                break
    now = datetime.now(timezone.utc)
    run = dict(timestamp_utc=now.isoformat(), timestamp_local=now.astimezone(BERLIN).isoformat(),
               since=since, full=full, max_articles=limit, pages=pages, fetched=fetched, article_count=len(rows))
    if not dry_run:
        persist(rows, run)
    print(json.dumps(dict(**run, dry_run=dry_run, mentioned=observed, quoted=quoted), ensure_ascii=False))


SCHEMA = """
CREATE TABLE runs(timestamp_utc TEXT PRIMARY KEY NOT NULL, timestamp_local TEXT NOT NULL,
                  since TEXT, full INTEGER, max_articles INTEGER, pages INTEGER, fetched INTEGER, article_count INTEGER);
CREATE TABLE articles(slug TEXT PRIMARY KEY NOT NULL, url TEXT, date TEXT, year INTEGER, month TEXT,
                      title TEXT, has_any_dezernent INTEGER, has_ob INTEGER, has_non_ob INTEGER, ob_exclusive INTEGER);
CREATE TABLE mentions(slug TEXT REFERENCES articles, person_id TEXT, name TEXT, role TEXT, is_ob INTEGER,
                      party TEXT, in_title INTEGER, mention_count INTEGER, quoted INTEGER, PRIMARY KEY(slug, person_id));
CREATE INDEX articles_date ON articles(date);
CREATE INDEX articles_month ON articles(month);
CREATE INDEX mentions_person ON mentions(person_id, slug);
"""


def build_db():
    db = OUT_DIR.with_suffix(".sqlite")
    with TemporaryDirectory(dir=db.parent) as tmp:
        staged = Path(tmp) / db.name
        with closing(sqlite3.connect(staged)) as conn, conn:
            conn.executescript(SCHEMA)
            path = OUT_DIR / OUTPUTS[1]
            for line, run in source_rows(path):
                try:
                    conn.execute("INSERT INTO runs VALUES(:timestamp_utc,:timestamp_local,:since,:full,"
                                 ":max_articles,:pages,:fetched,:article_count)", run)
                except sqlite3.Error as exc:
                    raise ValueError(f"{path}:{line}: {exc}") from exc
            for row in articles().values():
                day = row["date"]
                hits = row["mentions"]
                roles = {PEOPLE[m["person_id"]]["is_ob"] for m in hits}
                conn.execute("INSERT INTO articles VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (row["slug"], row["url"], day, int(day[:4]), day[:7], row["title"],
                              bool(hits), True in roles, False in roles, roles == {True}))
                for m in hits:
                    p = PEOPLE[m["person_id"]]
                    conn.execute("INSERT INTO mentions VALUES(?,?,?,?,?,?,?,?,?)",
                                 (row["slug"], m["person_id"], p["name"], p["role"], p["is_ob"],
                                  p["party"], m["in_title"], m["mention_count"], m["quoted"]))
        staged.chmod(0o644)
        staged.replace(db)
    return db


def share(numerator, denominator):
    return numerator / denominator if denominator else None


def export_kpi():
    db = build_db()
    totals = Counter()
    years, months = {}, {}
    persons = {key: dict(person_id=key, name=p["name"], role=p["role"], is_ob=p["is_ob"], party=p["party"],
                         articles_mentioned=0, articles_in_title=0, articles_quoted=0,
                         exclusive_articles=0, total_mentions=0) for key, p in PEOPLE.items()}
    with closing(sqlite3.connect(db)) as conn:
        count, last = conn.execute("SELECT COUNT(*), MAX(timestamp_utc) FROM runs").fetchone()
        last_local = conn.execute("SELECT timestamp_local FROM runs WHERE timestamp_utc=?", (last,)).fetchone()
        low, high = conn.execute("SELECT MIN(date),MAX(date) FROM articles").fetchone()
        for year, month, has_any, ob, non_ob, exclusive in conn.execute(
                "SELECT year,month,has_any_dezernent,has_ob,has_non_ob,ob_exclusive FROM articles ORDER BY date"):
            counts = dict(total_articles=1, articles_with_any_dezernent=has_any, ob_articles=ob, non_ob_articles=non_ob)
            months.setdefault(month, Counter()).update(counts)
            counts["ob_exclusive_articles"] = exclusive
            years.setdefault(str(year), Counter()).update(counts)
            totals.update(counts)
            totals["both_ob_and_non_ob_articles"] += ob and non_ob
            totals["non_ob_exclusive_articles"] += non_ob and not ob
        by_period = {period: dict.fromkeys(PEOPLE, 0) for period in (*months, *years)}
        for key, title, quotes, n, year, month, speakers in conn.execute("""
                SELECT person_id,in_title,quoted,mention_count,year,month,people.n
                FROM mentions JOIN articles USING(slug)
                JOIN (SELECT slug,COUNT(*) n FROM mentions GROUP BY slug) people USING(slug)"""):
            p = persons[key]
            p["articles_mentioned"] += 1
            p["articles_in_title"] += title
            p["articles_quoted"] += quotes
            p["total_mentions"] += n
            p["exclusive_articles"] += speakers == 1
            for period in (str(year), month):
                by_period[period][key] += 1
    overview_keys = ("total_articles", "articles_with_any_dezernent", "ob_articles", "non_ob_articles",
                     "ob_exclusive_articles", "non_ob_exclusive_articles", "both_ob_and_non_ob_articles")
    overall = {key: totals[key] for key in overview_keys}
    overall["ob_share_of_all_articles"] = share(totals["ob_articles"], totals["total_articles"])
    for group in (overall, *years.values(), *months.values()):
        group["ob_share_of_dezernent_articles"] = share(group["ob_articles"], group["articles_with_any_dezernent"])
    for period, group in (*months.items(), *years.items()):
        group["by_person"] = by_period[period]
    for p in persons.values():
        p["share_of_all_articles"] = share(p["articles_mentioned"], totals["total_articles"])
        p["share_of_dezernent_articles"] = share(p["articles_mentioned"], totals["articles_with_any_dezernent"])
    now = datetime.now(timezone.utc)
    result = dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(BERLIN).isoformat(),
                  article_count=totals["total_articles"], run_count=count,
                  date_range=dict(min_date=low, max_date=high, last_run_local=last_local[0] if last_local else None),
                  overview=overall, by_person=persons, by_year=years, by_month=months)
    OUT_DIR.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT_DIR) as tmp:
        path = Path(tmp) / "kpi_summary.json"
        write_json(path, result)
        path.replace(OUT_DIR / path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("snapshot", "build-db", "export-kpi", "full", "dry-run"):
        parser.add_argument("--" + option, action="store_true")
    parser.add_argument("--since", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--max-articles", type=int, default=0)
    args = parser.parse_args()
    if not (args.snapshot or args.build_db or args.export_kpi):
        parser.error("--snapshot, --build-db oder --export-kpi erforderlich")
    if args.full and not args.snapshot:
        parser.error("--full benötigt --snapshot")
    if args.dry_run and (not args.snapshot or args.build_db or args.export_kpi):
        parser.error("--dry-run nur mit --snapshot ohne Ausgabeoptionen")
    if args.max_articles < 0 or args.since > datetime.now(BERLIN).date():
        parser.error("Ungültiges Limit oder Startdatum")
    try:
        with data_lock():
            if args.dry_run and (OUT_DIR / ".pending").exists():
                raise Incomplete("Unvollständiger Schreibvorgang; regulären Lauf ausführen")
            finish_pending()
            if args.snapshot:
                snapshot(args.since.isoformat(), args.max_articles, args.full, args.dry_run)
            if args.export_kpi:
                export_kpi()
            elif args.build_db:
                build_db()
    except Incomplete as exc:
        print(exc, file=sys.stderr)
        return 3
    except (Barrier, ValueError, OSError, requests.RequestException, sqlite3.Error) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
