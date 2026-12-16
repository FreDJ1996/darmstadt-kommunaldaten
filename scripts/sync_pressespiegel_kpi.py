"""Aggregate local press reviews. Extracted source material stays in memory."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from sync_presse_kpi import PEOPLE, share
from sync_ris_kpi import BERLIN

PDF_DIR = Path("/home/fredi/Documents/volt-darmstadt-stavo/data/pressespiegel")
OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "presse_kpi"
FILENAME = re.compile(r"(\d{4}-\d{2}-\d{2})_.*Pressespiegel.*\.pdf")
HEADER = re.compile(r"^(?:\f)?[^\n|]{3,90}(?:\|\s*|\s+vom\s+)\d{2}\.\d{2}\.\d{4}\b.*$", re.M)
FACTIONS = {
    "volt": re.compile(r"(?<![A-Za-zÄÖÜäöüß])\bVolt\b(?![\s-]*(?:ampere|meter|zahl))", re.I),
    "gruene": re.compile(r"\b(?:Bündnis\s*90\s*/\s*Die\s+Grünen|Die\s+Grünen|Grüne[nr]?)\b"),
    "cdu": re.compile(r"\bCDU\b"),
    "spd": re.compile(r"\bSPD\b"),
    "linke": re.compile(r"\b(?:Die\s+Linke[n]?|Linkspartei|Linksfraktion)\b"),
    "fdp": re.compile(r"\bFDP\b"),
    "afd": re.compile(r"\bAfD\b"),
    "uffbasse": re.compile(r"\bUFFBASSE\b", re.I),
    "uwiga_wgd": re.compile(r"\b(?:UWIGA|WGD)\b"),
}
UNIT = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:kilo|milli|mega)?Volt\b", re.I)
PERSON_PATTERNS = {key: info["pattern"] for key, info in PEOPLE.items()}


def split_articles(text):
    chunks = HEADER.split(text)
    bodies = chunks[1:] if len(chunks) > 1 else chunks
    return [body for body in bodies if body.strip()]


def count_mentions(article, patterns):
    counts = {}
    for key, pattern in patterns.items():
        field = UNIT.sub(" ", article) if key == "volt" else article
        hits = len(pattern.findall(field))
        if hits:
            counts[key] = hits
    return counts


class Period:
    def __init__(self):
        self.overview = Counter(dict.fromkeys((
            "pdf_count article_count articles_with_any_dezernent ob_articles non_ob_articles "
            "ob_exclusive_articles non_ob_exclusive_articles both_ob_and_non_ob_articles "
            "articles_with_any_faction volt_with_kloetzner_articles volt_without_kloetzner_articles"
        ).split(), 0))
        self.entities = {
            group: {key: Counter(dict.fromkeys(("articles_mentioned", "issues_mentioned",
                                                "exclusive_articles", "total_mentions"), 0))
                    for key in patterns}
            for group, patterns in (("by_person", PEOPLE), ("by_faction", FACTIONS))
        }

    def add_issue(self, articles):
        totals = self.overview
        totals["pdf_count"] += 1
        totals["article_count"] += len(articles)
        seen = {"by_person": set(), "by_faction": set()}
        for people, factions in articles:
            for group, hits in (("by_person", people), ("by_faction", factions)):
                seen[group].update(hits)
                for key, mentions in hits.items():
                    row = self.entities[group][key]
                    row["articles_mentioned"] += 1
                    row["total_mentions"] += mentions
                    row["exclusive_articles"] += len(hits) == 1
            roles = {PEOPLE[key]["is_ob"] for key in people}
            totals["articles_with_any_dezernent"] += bool(roles)
            totals["ob_articles"] += True in roles
            totals["non_ob_articles"] += False in roles
            totals["both_ob_and_non_ob_articles"] += len(roles) == 2
            totals["ob_exclusive_articles"] += roles == {True}
            totals["non_ob_exclusive_articles"] += roles == {False}
            totals["articles_with_any_faction"] += bool(factions)
            if "volt" in factions:
                key = "volt_with_kloetzner_articles" if "holger_kloetzner" in people else "volt_without_kloetzner_articles"
                totals[key] += 1
        for group, keys in seen.items():
            for key in keys:
                self.entities[group][key]["issues_mentioned"] += 1

    def summary(self):
        result = dict(self.overview)
        for group, kind in (("by_person", "dezernent"), ("by_faction", "faction")):
            result[group] = {}
            for key, counts in self.entities[group].items():
                n = counts["articles_mentioned"]
                result[group][key] = {
                    **counts, "share_of_all_articles": share(n, result["article_count"]),
                    f"share_of_{kind}_articles": share(n, result[f"articles_with_any_{kind}"]),
                    "share_of_issues": share(counts["issues_mentioned"], result["pdf_count"]),
                }
        volt = result["by_faction"]["volt"]
        for key in ("volt_with_kloetzner_articles", "volt_without_kloetzner_articles"):
            volt[key] = result[key]
        return dict(result, volt_articles=volt["articles_mentioned"], volt_mentions=volt["total_mentions"],
                    volt_issues=volt["issues_mentioned"], volt_share_of_all_articles=volt["share_of_all_articles"],
                    volt_share_of_faction_articles=volt["share_of_faction_articles"],
                    ob_share_of_all_articles=share(result["ob_articles"], result["article_count"]),
                    ob_share_of_dezernent_articles=share(result["ob_articles"], result["articles_with_any_dezernent"]))


def summarize(pdf_dir):
    paths = sorted(path for path in pdf_dir.glob("*.pdf") if path.is_file())
    if not paths:
        raise RuntimeError("PDF directory missing or contains no PDFs")
    overall = Period()
    years, months, dates = {}, {}, []
    for path in paths:
        match = FILENAME.fullmatch(path.name)
        if not match or not path.stat().st_size:
            continue
        day = match[1]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        extracted = subprocess.run(["pdftotext", str(path.resolve()), "-"], stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, encoding="utf-8")
        if extracted.returncode:
            raise RuntimeError(f"pdftotext failed for issue dated {day}")
        articles = [(count_mentions(body, PERSON_PATTERNS), count_mentions(body, FACTIONS))
                    for body in split_articles(extracted.stdout)]
        if not articles:
            continue
        dates.append(day)
        overall.add_issue(articles)
        for periods, key in ((years, day[:4]), (months, day[:7])):
            if key not in periods:
                periods[key] = Period()
            periods[key].add_issue(articles)
    overview = overall.summary()
    people = overview.pop("by_person")
    factions = overview.pop("by_faction")
    now = datetime.now(timezone.utc)
    return dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(BERLIN).isoformat(),
                source_note="Aggregierte Auswertung lokaler Pressespiegel-PDFs; keine Artikeltexte",
                pdf_count=len(dates), article_count=overview["article_count"],
                date_range=dict(min_date=min(dates, default=None), max_date=max(dates, default=None)),
                overview=overview, by_person=people, by_faction=factions,
                by_year={k: v.summary() for k, v in years.items()},
                by_month={k: v.summary() for k, v in months.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-dir", type=Path, default=PDF_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--export-kpi", action="store_true")
    parser.add_argument("--build-db", action="store_true")
    args = parser.parse_args(argv)
    if not (args.export_kpi or args.build_db):
        parser.error("specify --export-kpi or --build-db")
    payload = json.dumps(summarize(args.pdf_dir), ensure_ascii=False, indent=2, allow_nan=False)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out_dir) as tmp:
        if args.build_db:
            db = Path(tmp) / "pressespiegel_kpi.sqlite"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE summary (aggregate_json TEXT NOT NULL)")
                conn.execute("INSERT INTO summary VALUES (?)", (payload,))
            db.replace(args.out_dir / db.name)
        if args.export_kpi:
            target = Path(tmp) / "pressespiegel_summary.json"
            target.write_text(payload + "\n", encoding="utf-8")
            target.chmod(0o644)
            target.replace(args.out_dir / target.name)


if __name__ == "__main__":
    main()
