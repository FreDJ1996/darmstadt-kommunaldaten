"""Katalogisiert öffentliche Darmstädter Haushaltsvorlagen und lädt die zugehörigen Dokumente."""
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/berichte/haushalt"
CACHE = OUT / "mandari_pdfs"
PAPERS = "https://oparl.mandari.de/oparl/v1/body/f105f260-3c05-5c93-b39a-09f5dcf01a7a/papers"
TOPIC = re.compile(r"haushaltssatzung|haushaltsplan|doppelhaushalt|nachtragshaushalt|nachtragssatzung|mittelfristige[snm]? investitionsprogramm|finanzstatusbericht|haushaltsausgabereste|haushaltssicherungskonzept|finanzcontrolling.berich|^haushalt (?:der |20)|^jahresabschluss (?:der wissenschaftsstadt|der stadt darmstadt|20)", re.I)


def get(url):
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1, status_forcelist=[429, 502, 503, 504])))
        response = session.get(url, timeout=90)
        response.raise_for_status()
        return response


def page(number):
    return get(f"{PAPERS}?page={number}").json()["data"]


def atomic_write(target, content):
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        tmp.write(content)
    Path(tmp.name).replace(target)


def download(doc):
    target = CACHE / (doc["id"] + doc["endung"])
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == doc["sha256"]:
        return
    content = get(doc["url"]).content
    if (doc["endung"] == ".pdf" and not content.startswith(b"%PDF")) or (doc["sha256"] and hashlib.sha256(content).hexdigest() != doc["sha256"]):
        raise ValueError(f'Ungültiges Dokument: {doc["url"]}')
    atomic_write(target, content)


def main():
    first = get(PAPERS).json()
    papers = first["data"]
    with ThreadPoolExecutor(4) as pool:
        for batch in pool.map(page, range(2, first["pagination"]["totalPages"] + 1)):
            papers.extend(batch)
    if len({p["id"] for p in papers}) != first["pagination"]["totalElements"]:
        raise RuntimeError("Unvollständige OParl-Paginierung")
    rows = []
    docs = {}
    for p in sorted(papers, key=lambda p: (p.get("date", ""), p["id"])):
        if p.get("deleted") or not TOPIC.search(p.get("name", "")):
            continue
        files = []
        for f in [p.get("mainFile"), *p.get("auxiliaryFile", [])]:
            if not f or f.get("deleted"):
                continue
            suffix = {"application/pdf": ".pdf", "application/msword": ".doc",
                      "application/vnd.ms-excel": ".xls"}.get(f.get("mimeType"), ".bin")
            doc = dict(endung=suffix, id=f["id"].split("/")[-1], name=f["name"], url=f["downloadUrl"], sha256=f.get("mandari:sha256"))
            files.append(doc)
            docs[doc["id"]] = doc
        rows.append(dict(id=p["id"], titel=p["name"], datum=p.get("date"), az=p.get("reference"), dokumente=files))
    print(f"{len(rows)} Vorgänge, {len(docs)} Dokumente", flush=True)
    CACHE.mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(download, docs.values()))
    atomic_write(OUT / "mandari.json", (json.dumps(rows, ensure_ascii=False, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
