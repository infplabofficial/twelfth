"""The local app server: static page plus one read-only Cypher endpoint.

    python -m twelfth serve --store data/twelfth.rl --port 8000

The store is opened read-only, so the page's Cypher console can run any statement
and a write is refused by the engine rather than by a filter here.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import relate

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "docs"
MAX_BODY = 256 * 1024

LOCAL = threading.local()
STORE = os.environ.get("TWELFTH_STORE", str(ROOT / "data" / "twelfth.rl"))


def connection():
    conn = getattr(LOCAL, "conn", None)
    if conn is None or getattr(conn, "closed", False):
        conn = relate.connect(STORE, read_only=True)
        LOCAL.conn = conn
    return conn


def encode(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    for attribute in ("to_dict",):
        if hasattr(value, attribute):
            try:
                return value.to_dict()
            except Exception:  # noqa: BLE001 - fall through to repr
                pass
    if hasattr(value, "labels"):
        return {"labels": list(value.labels), **{k: encode(v) for k, v in dict(value).items()}}
    if hasattr(value, "type") and hasattr(value, "start_node"):
        return {
            "type": value.type,
            "start": value.start_node,
            "end": value.end_node,
            **{k: encode(v) for k, v in dict(value).items()},
        }
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if hasattr(value, "iso_format"):
        return value.iso_format()
    return str(value)


class Handler(SimpleHTTPRequestHandler):
    server_version = "Twelfth/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, fmt, *args):  # quieter console
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            try:
                conn = connection()
                players = conn.execute("MATCH (p:Player) RETURN count(p) AS n").single()["n"]
                edges = conn.execute("MATCH ()-[r:PASSED_TO]->() RETURN count(r) AS n").single()["n"]
                self._json(200, {"ok": True, "store": STORE, "players": players, "links": edges})
            except Exception as error:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(error)})
            return
        if path == "/config.js":
            body = b'window.TWELFTH_CONFIG = { backend: "http" };\n'
            self.send_response(200)
            self.send_header("content-type", "application/javascript; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.send_header("cache-control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/", "/index.html"):
            page = (WEB / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/query":
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("content-length") or 0)
        if length > MAX_BODY:
            self._json(413, {"error": "statement too large"})
            return
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
            statement = payload.get("statement") or ""
            params = payload.get("params") or {}
            if not statement.strip():
                self._json(400, {"error": "empty statement"})
                return
            cursor = connection().execute(statement, params)
            rows = [dict(row) for row in cursor]
            self._json(200, {
                "columns": list(cursor.columns),
                "rows": [{key: encode(value) for key, value in row.items()} for row in rows],
            })
        except Exception as error:  # noqa: BLE001 - relay engine errors to the page
            self._json(400, {"error": str(error)})


def serve(store: str | None = None, port: int = 8000, host: str = "127.0.0.1") -> None:
    global STORE
    if store:
        STORE = str(Path(store).resolve())
    if not Path(STORE).exists():
        raise SystemExit(f"no store at {STORE} — run: python -m twelfth build")
    # fail fast: a missing engine under the page should surface here, not in the browser
    connection().execute("MATCH (n) RETURN count(n) AS n").single()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Twelfth on http://{host}:{port}  ·  store {STORE}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--store", default=None)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    serve(args.store, args.port, args.host)
