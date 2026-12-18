"""Collect Instagram profile posts locally and publish aggregate statistics only."""
import argparse
import base64
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

from sync_presse_kpi import BERLIN, PEOPLE, mentions, share
from sync_pressespiegel_kpi import FACTIONS, UNIT

ACCOUNT = "wissenschaftsstadt_darmstadt"
PROFILE_URL = f"https://www.instagram.com/{ACCOUNT}/"
DATA = Path(__file__).resolve().parents[1] / "data/presse_kpi"
HANDLES = {
    **{key: (key.replace("_", ""), key.replace("_", ".")) for key in PEOPLE},
    "hanno_benz": ("hannobenz", "hanno.benz", "obbenz", "ob.benz"),
    "jochen_partsch": ("jochenpartsch", "jochen.partsch", "obpartsch", "ob.partsch"),
}
HANDLE = re.compile(r"(?<![\w@])@([a-z0-9_]+(?:\.[a-z0-9_]+)*)", re.I)
HANDLE_OWNER = {alias: key for key, aliases in HANDLES.items() for alias in aliases}
VOLT_TAG = re.compile(r"(?<!\w)[@#]voltdarmstadt\b(?!\.\w)", re.I)


def count_caption(caption):
    people = Counter({m["person_id"]: m["mention_count"] for m in mentions("", "", caption)})
    for alias in HANDLE.findall(caption):
        if key := HANDLE_OWNER.get(alias.lower()):
            people[key] += 1
    volts = len(VOLT_TAG.findall(caption)) + len(FACTIONS["volt"].findall(UNIT.sub(" ", caption)))
    return people, volts


def merge_posts(index, rows):
    for row in rows:
        key = row["shortcode"]
        if key not in index or row["caption"].strip():
            index[key] = row


def extract_posts_from_payload(payload, account=None):
    posts = {}

    def visit(obj):
        if isinstance(obj, list):
            for item in obj:
                visit(item)
        elif isinstance(obj, dict):
            code = obj.get("code") or obj.get("shortcode")
            stamp = obj.get("taken_at", obj.get("taken_at_timestamp"))
            if isinstance(code, str) and re.fullmatch(r"[\w-]+", code, re.ASCII) and isinstance(stamp, (int, float)):
                owner = obj.get("user") or obj.get("owner") or {}
                if account and isinstance(owner, dict) and owner.get("username") not in (None, account):
                    return
                day = datetime.fromtimestamp(stamp, BERLIN).date().isoformat()
                caption = obj.get("caption")
                text = caption.get("text") if isinstance(caption, dict) else None
                edge = obj.get("edge_media_to_caption") or {}
                edges = edge.get("edges") if isinstance(edge, dict) else None
                if not text and isinstance(edges, list) and edges and isinstance(edges[0], dict):
                    node = edges[0].get("node")
                    text = node.get("text") if isinstance(node, dict) else None
                merge_posts(posts, [dict(shortcode=code, url=f"https://www.instagram.com/p/{code}/",
                                         date=day, caption=text if isinstance(text, str) else "")])
                return  # Carousel children are media within this post.
            for item in obj.values():
                visit(item)

    visit(payload)
    return list(posts.values())


def build_summary(rows):
    posts = {}
    merge_posts(posts, rows)
    overview = dict.fromkeys(("post_count posts_with_any_dezernent ob_posts non_ob_posts ob_exclusive_posts "
                              "non_ob_exclusive_posts both_ob_and_non_ob_posts volt_posts volt_with_kloetzner_posts "
                              "volt_without_kloetzner_posts volt_mentions").split(), 0)
    people = {key: dict(person_id=key, **{k: info[k] for k in ("name", "role", "party", "is_ob")},
                        posts=0, mentions=0, exclusive_posts=0) for key, info in PEOPLE.items()}
    years, months = defaultdict(Counter), defaultdict(Counter)
    days = []
    for row in posts.values():
        day = date.fromisoformat(row["date"]).isoformat()
        days.append(day)
        counts, volt = count_caption(row["caption"])
        ob = any(PEOPLE[key]["is_ob"] for key in counts)
        other = any(not PEOPLE[key]["is_ob"] for key in counts)
        with_holger = "holger_kloetzner" in counts
        common = dict(post_count=1, ob_posts=int(ob), non_ob_posts=int(other), volt_posts=int(bool(volt)))
        years[day[:4]].update(common)
        months[day[:7]].update(common, volt_without_kloetzner_posts=int(bool(volt) and not with_holger))
        for key, value in common.items():
            overview[key] += value
        overview["posts_with_any_dezernent"] += bool(counts)
        overview["both_ob_and_non_ob_posts"] += ob and other
        overview["ob_exclusive_posts"] += ob and not other
        overview["non_ob_exclusive_posts"] += other and not ob
        overview["volt_mentions"] += volt
        if volt:
            overview["volt_with_kloetzner_posts" if with_holger else "volt_without_kloetzner_posts"] += 1
        for key, n in counts.items():
            people[key]["posts"] += 1
            people[key]["mentions"] += n
            people[key]["exclusive_posts"] += len(counts) == 1
    named = overview["posts_with_any_dezernent"]
    overview["ob_share_of_dezernent_posts"] = share(overview["ob_posts"], named)
    overview["ob_share_of_all_posts"] = share(overview["ob_posts"], len(posts))
    for p in people.values():
        p["share_of_dezernent_posts"] = share(p["posts"], named)

    def era_stats(start_day, end_day):
        subset = [r for r in posts.values() if start_day <= date.fromisoformat(r["date"]).isoformat() <= end_day]
        era_months = {r["date"][:7] for r in subset}
        c = Counter()
        for r in subset:
            counts, _ = count_caption(r["caption"])
            ob = any(PEOPLE[k]["is_ob"] for k in counts)
            other = any(not PEOPLE[k]["is_ob"] for k in counts)
            c["posts_with_any_dezernent"] += int(bool(counts))
            c["ob_posts"] += int(ob)
            c["ob_exclusive_posts"] += int(ob and not other)
            c["jochen_partsch_posts"] += int("jochen_partsch" in counts)
            c["hanno_benz_posts"] += int("hanno_benz" in counts)
        m_count = len(era_months)
        d_count = c["posts_with_any_dezernent"]
        dates = [r["date"] for r in subset]
        return dict(
            from_date=start_day,
            to_date=max(dates, default=end_day) if subset else end_day,
            post_count=len(subset),
            months_covered=m_count,
            posts_with_any_dezernent=d_count,
            ob_posts=c["ob_posts"],
            ob_exclusive_posts=c["ob_exclusive_posts"],
            jochen_partsch_posts=c["jochen_partsch_posts"],
            hanno_benz_posts=c["hanno_benz_posts"],
            ob_share_of_all_posts=share(c["ob_posts"], len(subset)),
            ob_share_of_dezernent_posts=share(c["ob_posts"], d_count),
            ob_posts_per_month=round(c["ob_posts"] / m_count, 2) if m_count else None,
        )

    now = datetime.now(timezone.utc)
    max_day = max(days, default=now.astimezone(BERLIN).date().isoformat())
    return dict(generated_at_utc=now.isoformat(), generated_at_local=now.astimezone(BERLIN).isoformat(),
                account="@" + ACCOUNT, post_count=len(posts), date_range=dict(min=min(days, default=None),
                max=max(days, default=None)), overview=overview,
                ob_comparison=dict(
                    jochen_partsch=era_stats("2020-01-01", "2023-06-23"),
                    hanno_benz=era_stats("2023-06-24", max_day),
                ),
                by_person=list(people.values()),
                by_month=[dict(month=k, **v) for k, v in sorted(months.items())],
                by_year=[dict(year=k, **v) for k, v in sorted(years.items())])


class WebSocket:
    """Local CDP client. One reader, serialized masked writes, fragmented text support."""
    def __init__(self, url):
        target = urlsplit(url)
        if target.scheme != "ws" or target.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("Kein lokaler Debugger")
        self.sock = socket.create_connection((target.hostname, target.port), timeout=5)
        self.stream = self.sock.makefile("rb")
        self.lock = threading.Lock()
        try:
            key = base64.b64encode(os.urandom(16)).decode()
            self.sock.sendall((f"GET {target.path} HTTP/1.1\r\nHost: {target.netloc}\r\nUpgrade: websocket\r\n"
                               f"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n\r\n").encode())
            status = self.stream.readline().split()
            headers = {}
            while (line := self.stream.readline()) not in (b"\r\n", b""):
                name, value = line.split(b":", 1)
                headers[name.lower()] = value.strip()
            accept = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
            if (status[1:2] != [b"101"] or headers.get(b"sec-websocket-accept") != base64.b64encode(accept)
                    or headers.get(b"upgrade", b"").lower() != b"websocket"
                    or b"upgrade" not in headers.get(b"connection", b"").lower().split(b", ")):
                raise ConnectionError("WebSocket-Handshake fehlgeschlagen")
            self.sock.settimeout(None)
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.stream.close()
        self.sock.close()

    def send(self, opcode, data):
        size = len(data)
        header = bytes([0x80 | opcode])
        if size < 126:
            header += bytes([0x80 | size])
        elif size <= 65535:
            header += b"\xfe" + struct.pack("!H", size)
        else:
            header += b"\xff" + struct.pack("!Q", size)
        mask = os.urandom(4)
        with self.lock:
            self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def read(self, n):
        data = self.stream.read(n)
        if len(data) != n:
            raise ConnectionError("Debugger-Verbindung beendet")
        return data

    def message(self):
        parts = bytearray()
        fragmented = False
        while True:
            flags, size = self.read(2)
            op = flags & 15
            if flags & 112 or size & 128 or (op >= 8 and (size > 125 or not flags & 128)):
                raise ConnectionError("Ungültiger WebSocket-Frame")
            if size == 126:
                size, = struct.unpack("!H", self.read(2))
            elif size == 127:
                size, = struct.unpack("!Q", self.read(8))
            data = self.read(size)
            if op == 8:
                self.send(8, data)
                raise ConnectionError("Debugger geschlossen")
            if op == 9:
                self.send(10, data)
                continue
            if op == 10:
                continue
            if op != (0 if fragmented else 1):
                raise ConnectionError("Unerwarteter WebSocket-Opcode")
            parts.extend(data)
            if flags & 128:
                return json.loads(parts)
            fragmented = True


class Timeline:
    def __init__(self, ws):
        self.ws = ws
        self.inbox = queue.Queue()
        self.profile_requests = set()
        self.pending = set()
        self.bodies = set()
        self.posts = {}
        self.sequence = 0
        threading.Thread(target=self.receive, daemon=True).start()

    def receive(self):
        try:
            while True:
                self.inbox.put(self.ws.message())
        except Exception as exc:
            self.inbox.put(exc)

    def send(self, method, **params):
        self.sequence += 1
        self.ws.send(1, json.dumps(dict(id=self.sequence, method=method, params=params)).encode())
        return self.sequence

    def handle(self, msg):
        method = msg.get("method")
        p = msg.get("params", {})
        rid = p.get("requestId")
        if method == "Network.requestWillBeSent":
            document = urlsplit(p.get("documentURL", ""))
            if document.hostname == "www.instagram.com" and document.path.strip("/") == ACCOUNT:
                self.profile_requests.add(rid)
            else:
                self.profile_requests.discard(rid)
        elif method == "Network.responseReceived" and rid in self.profile_requests:
            url = urlsplit(p["response"]["url"])
            if (url.hostname in ("www.instagram.com", "instagram.com", "i.instagram.com") and
                    url.path.startswith(("/api/graphql", "/graphql/query", "/api/v1/feed/user/",
                                         "/api/v1/users/web_profile_info/"))):
                self.pending.add(rid)
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.profile_requests.discard(rid)
            if rid not in self.pending:
                return
            self.pending.remove(rid)
            if method == "Network.loadingFinished":
                self.bodies.add(self.send("Network.getResponseBody", requestId=rid))
        elif msg.get("id") in self.bodies:
            self.bodies.remove(msg["id"])
            result = msg.get("result", {})
            body = result.get("body", "")
            if result.get("base64Encoded"):
                body = base64.b64decode(body)
            try:
                payload = json.loads(body)
            except ValueError:
                return
            merge_posts(self.posts, extract_posts_from_payload(payload, account=ACCOUNT))

    def pump(self, seconds, reply=None):
        end = time.monotonic() + seconds
        while (remaining := end - time.monotonic()) > 0:
            try:
                msg = self.inbox.get(timeout=remaining)
            except queue.Empty:
                break
            if isinstance(msg, Exception):
                raise msg
            if reply is not None and msg.get("id") == reply:
                if "error" in msg:
                    raise RuntimeError(msg["error"]["message"])
                return msg["result"]
            self.handle(msg)
        if reply is not None:
            raise TimeoutError("Keine Antwort vom Debugger")

    def call(self, method, **params):
        return self.pump(10, self.send(method, **params))

    def evaluate(self, expression):
        return self.call("Runtime.evaluate", expression=expression, returnByValue=True)["result"].get("value")

    def collect(self, args, on_progress=None):
        for domain in ("Page", "Runtime", "Network"):
            self.call(domain + ".enable")
        self.call("Page.navigate", url=PROFILE_URL)
        deadline = time.monotonic() + 8
        while not self.posts and time.monotonic() < deadline:
            self.pump(.5)
            if "/accounts/login" in self.evaluate("location.href"):
                break
        if not self.posts:
            if not self.evaluate("location.href.includes('/accounts/login') || !!document.body?.innerText.trim()"):
                raise RuntimeError("Instagram hat keine Profilseite geladen")
            print(f"Bitte im geöffneten Chromium-Fenster bei Instagram einloggen (warte bis zu {args.login_timeout} s)...",
                  file=sys.stderr, flush=True)
            deadline = time.monotonic() + args.login_timeout
            while not self.posts and time.monotonic() < deadline:
                self.pump(.5)
                if self.evaluate("location.hostname === 'www.instagram.com' && location.pathname === '/'"):
                    self.call("Page.navigate", url=PROFILE_URL)
            if not self.posts:
                raise TimeoutError("Keine Profilbeiträge nach Ablauf der Anmeldefrist")
        unchanged = 0
        last_checkpoint = 0
        try:
            while (len(self.posts) < args.max_posts and min(p["date"] for p in self.posts.values()) > args.since
                   and unchanged < 10):
                before = len(self.posts)
                self.evaluate("window.scrollBy(0, -300); window.scrollTo(0, document.body.scrollHeight);")
                self.pump(1.4)
                unchanged = unchanged + 1 if len(self.posts) == before else 0
                oldest = min(p["date"] for p in self.posts.values())
                print(f"Instagram: {len(self.posts)} Beiträge bis {oldest}", file=sys.stderr, flush=True)
                if on_progress and len(self.posts) - last_checkpoint >= 200:
                    on_progress(list(self.posts.values()))
                    last_checkpoint = len(self.posts)
        finally:
            if on_progress and self.posts:
                on_progress(list(self.posts.values()))
        return list(self.posts.values())


def collect_browser(args, on_progress=None):
    profile = args.profile.expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    command = [args.browser, f"--remote-debugging-port={port}", f"--user-data-dir={profile}"]
    if args.headless:
        command.append("--headless=new")
    proc = subprocess.Popen([*command, "about:blank"])
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Chromium beendet. Ist das Profil bereits geöffnet?")
            try:
                with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as response:
                    tabs = json.load(response)
            except OSError:
                time.sleep(.2)
                continue
            tab = next((t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
            if tab:
                ws = WebSocket(tab["webSocketDebuggerUrl"])
                try:
                    return Timeline(ws).collect(args, on_progress=on_progress)
                finally:
                    ws.close()
            time.sleep(.2)
        raise TimeoutError("Chromium-Debugger nicht erreichbar")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w") as stream:
        tmp = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-browser", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--since", type=lambda s: date.fromisoformat(s).isoformat(), default="2023-01-01")
    parser.add_argument("--max-posts", type=int, default=400)
    parser.add_argument("--login-timeout", type=int, default=180)
    parser.add_argument("--browser", default="/snap/bin/chromium")
    snap_common = Path("~/snap/chromium/common").expanduser()
    default_profile = snap_common / "darmstadt-ig-profile" if snap_common.is_dir() else Path("~/.cache/darmstadt-ig-profile")
    parser.add_argument("--profile", type=Path, default=default_profile)
    parser.add_argument("--input", type=Path, default=DATA / "instagram_posts.json")
    parser.add_argument("--export-kpi", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not (args.collect_browser or args.export_kpi):
        parser.error("--collect-browser oder --export-kpi erforderlich")
    if args.max_posts <= 0 or args.login_timeout < 0:
        parser.error("Ungültiges Beitragslimit oder Anmeldefrist")
    posts = {}
    if args.input.exists():
        merge_posts(posts, json.loads(args.input.read_text(encoding="utf-8")))
    elif not args.collect_browser:
        parser.error(f"Lokale Eingabedatei fehlt: {args.input}")
    if args.collect_browser:
        def checkpoint(rows):
            if not args.dry_run:
                merge_posts(posts, rows)
                write_json(args.input, list(posts.values()))
        merge_posts(posts, collect_browser(args, on_progress=checkpoint))
        if not args.dry_run:
            write_json(args.input, list(posts.values()))
    if args.export_kpi:
        summary = build_summary(posts.values())
        if not args.dry_run:
            write_json(DATA / "instagram_summary.json", summary)
    print(f"{len(posts)} eindeutige Beiträge")


if __name__ == "__main__":
    main()
