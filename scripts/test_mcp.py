#!/usr/bin/env python3
"""Automatisierte End-to-End-Testsuite für den MCP-Server 'darmstadt-data' über stdio.

Testet sowohl Content-Length-Framing als auch Newline-delimited JSON gegen eine SQLite-DB
(Default: data/darmstadt.db oder per --db übergebener Pfad).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import selectors
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_SCRIPT = REPO_ROOT / "mcp_server" / "server.py"
DEFAULT_DB = REPO_ROOT / "data" / "darmstadt.db"

EXPECTED_TOOLS = {
    "search_knowledge",
    "search_program",
    "get_document_section",
    "get_stat_summary",
    "get_beteiligung_data",
    "search_datasets",
    "list_sources",
    "reindex_knowledge",
}


class StdioMCPClient:
    """Hilfs-Client für echte JSON-RPC-Kommunikation über stdin/stdout eines Subprozesses."""

    def __init__(self, db_path: Path, framing: str = "newline", timeout: float = 15.0) -> None:
        self.db_path = db_path
        self.framing = framing
        self.timeout = timeout
        self._buf = bytearray()
        self._next_id = 1
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER_SCRIPT), "--db", str(db_path)],
            cwd=str(REPO_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert self.proc.stdin is not None
        assert self.proc.stdout is not None
        assert self.proc.stderr is not None
        self._stdout_fd = self.proc.stdout.fileno()
        self._sel = selectors.DefaultSelector()
        self._sel.register(self._stdout_fd, selectors.EVENT_READ)

    def __enter__(self) -> StdioMCPClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> tuple[int, str]:
        self._sel.close()
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        stderr_data = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
        rc = self.proc.wait(timeout=5)
        return rc, stderr_data

    def send_raw_message(self, payload: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if self.framing == "content-length":
            packet = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
        else:
            packet = body + b"\n"
        self.proc.stdin.write(packet)
        self.proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send_raw_message(msg)
        resp = self.read_response()
        assert resp.get("id") == req_id, f"Unerwartete Antwort-ID: erwartet {req_id}, erhalten {resp}"
        return resp

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.send_raw_message(msg)

    def _fill_buffer(self, deadline: float) -> bool:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Timeout nach {self.timeout}s beim Warten auf MCP-Antwort")
        events = self._sel.select(timeout=remaining)
        if not events:
            raise TimeoutError(f"Timeout nach {self.timeout}s beim Warten auf MCP-Antwort")
        chunk = os.read(self._stdout_fd, 65536)
        if not chunk:
            return False
        self._buf.extend(chunk)
        return True

    def read_response(self) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        if self.framing == "content-length":
            return self._read_content_length(deadline)
        return self._read_newline(deadline)

    def _read_newline(self, deadline: float) -> dict[str, Any]:
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                line = bytes(self._buf[:nl]).strip()
                del self._buf[: nl + 1]
                if not line:
                    continue
                return json.loads(line.decode("utf-8"))
            if not self._fill_buffer(deadline):
                raise EOFError("Unerwartetes EOF vom MCP-Server (Newline-Framing)")

    def _read_content_length(self, deadline: float) -> dict[str, Any]:
        sep_len = 4
        while True:
            idx = self._buf.find(b"\r\n\r\n")
            if idx != -1:
                sep_len = 4
                break
            idx = self._buf.find(b"\n\n")
            if idx != -1:
                sep_len = 2
                break
            if not self._fill_buffer(deadline):
                raise EOFError("Unerwartetes EOF beim Lesen der Content-Length-Header")

        header_bytes = bytes(self._buf[:idx]).decode("ascii", errors="strict")
        del self._buf[: idx + sep_len]

        content_length: int | None = None
        for line in header_bytes.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                if k.strip().lower() == "content-length":
                    content_length = int(v.strip())
        assert content_length is not None, f"Content-Length-Header in Antwort fehlt: {header_bytes!r}"

        while len(self._buf) < content_length:
            if not self._fill_buffer(deadline):
                raise EOFError("Unerwartetes EOF beim Lesen des Content-Length-Bodys")

        body_bytes = bytes(self._buf[:content_length])
        del self._buf[:content_length]
        return json.loads(body_bytes.decode("utf-8"))


def call_tool(client: StdioMCPClient, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
    params: dict[str, Any] = {"name": name, "arguments": arguments or {}}
    resp = client.request("tools/call", params)
    assert "result" in resp, f"tools/call '{name}' lieferte keinen result-Block: {resp}"
    res = resp["result"]
    is_error = bool(res.get("isError", False))
    content = res.get("content", [])
    assert isinstance(content, list) and len(content) >= 1, f"Leerer content bei '{name}': {res}"
    text = content[0].get("text", "")
    if is_error:
        return True, text
    return False, json.loads(text)


def test_content_length_handshake(db_path: Path) -> None:
    print("[1/12] Teste Content-Length-Framing Handshake + Ping ...")
    client = StdioMCPClient(db_path, framing="content-length")
    try:
        init_resp = client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test_mcp", "version": "1.0"},
            },
        )
        res = init_resp["result"]
        assert res["protocolVersion"] == "2024-11-05"
        assert res["serverInfo"]["name"] == "darmstadt-data"
        assert "tools" in res["capabilities"]
        assert "resources" in res["capabilities"]

        client.notify("notifications/initialized")
        ping_resp = client.request("ping")
        assert ping_resp["result"] == {}
    finally:
        rc, stderr = client.close()
    assert rc == 0, f"Server exit code {rc}, stderr: {stderr}"
    assert "Traceback" not in stderr, f"Traceback in stderr:\n{stderr}"


def run_e2e_suite(db_path: Path) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"Datenbank existiert nicht: {db_path}")

    test_content_length_handshake(db_path)

    client = StdioMCPClient(db_path, framing="newline")
    try:
        print("[2/12] Teste Newline-JSON initialize, notifications/initialized & ping ...")
        init_resp = client.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test_mcp", "version": "1.0"},
            },
        )
        res = init_resp["result"]
        assert res["protocolVersion"] == "2025-03-26"
        assert res["serverInfo"]["name"] == "darmstadt-data"
        assert "tools" in res["capabilities"] and "resources" in res["capabilities"]

        client.notify("notifications/initialized")
        ping_resp = client.request("ping")
        assert ping_resp["result"] == {}

        print("[3/12] Teste tools/list (alle 8 Tools & Schemata) ...")
        tools_resp = client.request("tools/list")
        tools = tools_resp["result"]["tools"]
        tool_names = {t["name"] for t in tools}
        missing = EXPECTED_TOOLS - tool_names
        assert not missing, f"Fehlende MCP-Tools: {missing}"
        for t in tools:
            assert isinstance(t.get("description"), str) and t["description"]
            assert isinstance(t.get("inputSchema"), dict) and t["inputSchema"].get("type") == "object"

        print("[4/12] Teste resources/list & resources/read (darmstadt-data://sources) ...")
        res_list = client.request("resources/list")["result"]["resources"]
        uris = {r["uri"] for r in res_list}
        assert "darmstadt-data://sources" in uris, f"darmstadt-data://sources fehlt in {uris}"
        read_res = client.request("resources/read", {"uri": "darmstadt-data://sources"})["result"]
        src_payload = json.loads(read_res["contents"][0]["text"])
        assert src_payload["totals"]["documents"] > 0

        print("[5/12] Teste list_sources (Übersicht & Kategorie-Filter) ...")
        err, sources = call_tool(client, "list_sources")
        assert not err, sources
        assert len(sources["categories"]) >= 1
        assert len(sources["documents"]) >= 1
        first_cat = sources["categories"][0]["category"]
        err, sources_cat = call_tool(client, "list_sources", {"category": first_cat})
        assert not err, sources_cat
        assert len(sources_cat["documents"]) >= 1
        assert "sha256" in sources_cat["documents"][0]

        print("[6/12] Teste search_program ('Tempo 30', 'KPI', Kapitel-Filter) ...")
        err, prog_t30 = call_tool(client, "search_program", {"query": "Tempo 30"})
        assert not err, prog_t30
        if sources["totals"]["program_items"] > 0:
            assert prog_t30["count"] >= 1, f"Keine Treffer für 'Tempo 30': {prog_t30}"
            joined_t30 = " ".join(
                f"{r['title']} {r['content']} {r['snippet']}" for r in prog_t30["results"]
            )
            assert "Tempo" in joined_t30 and "30" in joined_t30

            err, prog_kpi = call_tool(client, "search_program", {"query": "KPI"})
            assert not err, prog_kpi
            assert prog_kpi["count"] >= 1, f"Keine Treffer für 'KPI': {prog_kpi}"

            err, prog_ch1 = call_tool(client, "search_program", {"query": "Tempo 30", "chapter": "1"})
            assert not err, prog_ch1
            assert prog_ch1["count"] >= 1, f"Keine Treffer für 'Tempo 30' in Kapitel 1: {prog_ch1}"
        else:
            assert prog_t30["count"] == 0, f"Erwartete 0 Treffer ohne Wahlprogramm: {prog_t30}"
            print("        (Hinweis: program_items=0 im öffentlichen Modus – leerer Suchlauf OK)")

        print("[7/12] Teste search_knowledge ('Entschädigungssatzung', 'Beteiligungsbericht') ...")
        err, sk_entsch = call_tool(client, "search_knowledge", {"query": "Entschädigungssatzung"})
        assert not err, sk_entsch
        assert sk_entsch["count"] >= 1, f"Keine Treffer für 'Entschädigungssatzung': {sk_entsch}"
        top_ent = sk_entsch["results"][0]
        assert "entschädigung" in f"{top_ent['title']} {top_ent['doc_id']} {top_ent['source_path']}".lower()

        err, sk_bet = call_tool(client, "search_knowledge", {"query": "Beteiligungsbericht"})
        assert not err, sk_bet
        assert sk_bet["count"] >= 1, f"Keine Treffer für 'Beteiligungsbericht': {sk_bet}"

        print("[8/12] Teste FTS5-Sonderzeichen-Sicherheit ('§ 55', 'E-Mobilität', 'CO2-Steuer', Operatoren) ...")
        err, sk_55 = call_tool(client, "search_knowledge", {"query": "§ 55"})
        assert not err, sk_55
        assert sk_55["count"] >= 1, f"Keine Treffer für '§ 55': {sk_55}"

        for special_q in ("E-Mobilität", "CO2-Steuer", "NOT OR AND (Test)/§"):
            err, sk_sp = call_tool(client, "search_knowledge", {"query": special_q})
            assert not err, f"Syntaxfehler bei Sonderzeichen-Query {special_q!r}: {sk_sp}"

        print("[9/12] Teste get_document_section (±window Nachbar-Chunks & Seitenauflösung) ...")
        sample_hit = sk_bet["results"][0]
        err, sec = call_tool(
            client,
            "get_document_section",
            {
                "doc_id": sample_hit["doc_id"],
                "section_or_page": sample_hit["section_or_page"],
                "window": 1,
            },
        )
        assert not err, sec
        assert len(sec["chunks"]) >= 1
        assert sum(1 for c in sec["chunks"] if c["is_target"]) == 1

        # Falls section_or_page mit "S. <N>" beginnt, auch reines "<N>" testen
        m_page = re.match(r"^S\.\s*(\d+)$", sample_hit["section_or_page"].strip(), re.IGNORECASE)
        if m_page:
            err, sec_num = call_tool(
                client,
                "get_document_section",
                {"doc_id": sample_hit["doc_id"], "section_or_page": m_page.group(1), "window": 0},
            )
            assert not err, sec_num
            assert sec_num["target_chunk_index"] == sec["target_chunk_index"]

        print("[10/12] Teste get_stat_summary ...")
        err, stats_all = call_tool(client, "get_stat_summary", {})
        assert not err, stats_all
        assert "metrics" in stats_all and "available_topics" in stats_all and "document_hits" in stats_all
        err, stats_q = call_tool(client, "get_stat_summary", {"query": "Einwohner"})
        assert not err, stats_q
        if stats_q["metrics_count"] > 0:
            m0 = stats_q["metrics"][0]
            for key in ("metric_id", "topic", "label", "period", "value"):
                assert key in m0, f"Feld {key} fehlt in stat_metrics-Treffer: {m0}"
        else:
            print("        (Hinweis: stat_metrics hat 0 Treffer für 'Einwohner' – Phase-2-Daten evtl. noch leer)")

        print("        Teste get_beteiligung_data ...")
        if any(c["category"] == "beteiligungsbericht" for c in sources["categories"]):
            err, bet = call_tool(client, "get_beteiligung_data", {
                "company": "Klinikum Darmstadt GmbH", "metric": "Jahresergebnis", "year_from": 2024, "year_to": 2024})
            assert not err, bet
            assert [(r["wert"], r["seite_pdf"]) for r in bet["results"]] == [("-9039", 351)], bet
            err, bet = call_tool(client, "get_beteiligung_data", {"company": "HSE"})
            assert not err, bet
            assert "entega_ag" in {g["einheit_id"] for g in bet["gesellschaften"]}, bet
            err, bet = call_tool(client, "get_beteiligung_data", {"art": "unbekannt"})
            assert err, bet
            err, old = call_tool(client, "search_knowledge", {"query": "Klinikum", "limit": 10})
            assert not err, old
            assert old["results"][0]["category"] != "beteiligungsbericht", old
        else:
            print("        (Hinweis: Kategorie beteiligungsbericht nicht im Index)")

        print("[11/12] Teste search_datasets ...")
        err, ds = call_tool(client, "search_datasets", {"query": "Verkehr"})
        assert not err, ds
        assert "results" in ds and "count" in ds
        if ds["count"] > 0:
            d0 = ds["results"][0]
            for key in ("portal", "dataset_id", "title", "url"):
                assert key in d0, f"Feld {key} fehlt in datasets_fts-Treffer: {d0}"
        else:
            print("        (Hinweis: datasets_fts hat 0 Treffer für 'Verkehr' – Phase-4-Katalog evtl. noch leer)")

        print("[12/12] Teste Fehlerbehandlung & Server-Stabilität ...")
        err, empty_err = call_tool(client, "search_knowledge", {"query": ""})
        assert err, f"Leere Query sollte isError=True liefern, erhielt: {empty_err}"

        unk_resp = client.request("nonexistent/method", {})
        assert "error" in unk_resp and unk_resp["error"]["code"] == -32601

        ping_after = client.request("ping")
        assert ping_after["result"] == {}
    finally:
        rc, stderr = client.close()

    assert rc == 0, f"MCP-Server beendete mit Exit-Code {rc}, stderr:\n{stderr}"
    assert "Traceback" not in stderr, f"Traceback in stderr:\n{stderr}"
    print(f"\nALLE 12 MCP-END-TO-END-TESTS ERFOLGREICH BESTANDEN ({db_path}).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="End-to-End-Testsuite für mcp_server/server.py")
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB),
        help="Pfad zur SQLite-Testdatenbank (Default: data/darmstadt.db)",
    )
    args = parser.parse_args(argv)
    run_e2e_suite(Path(args.db).expanduser().resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
