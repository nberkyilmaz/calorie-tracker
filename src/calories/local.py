"""Running the connector on this machine: over HTTP (with the dashboard) or over stdio.

The HTTP server is the standard library's. Requests get a thread each (a browser opens
connections it may not use for a while), and take turns at the database.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .mcp import handle_message
from .service import Tracker
from .sqlite_store import SqliteStore
from .web import route

WEB = Path(__file__).resolve().parents[2] / "web"


def serve(db: Path, port: int, token: str | None) -> int:
    store = SqliteStore(db, threads=True)
    store.create_schema()
    turn = threading.Lock()
    token = token or os.environ.get("CALORIES_TOKEN") or secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(length).decode("utf-8") if length else ""
            path = self.path.split("?")[0]
            if self.command == "GET" and not path.startswith(("/api/", "/mcp", "/health")):
                return self._static(path)
            with turn:
                status, headers, out = asyncio.run(
                    route(self.command, f"http://localhost{self.path}", self.headers.get, body, store, token)
                )
            self._send(status, headers, out.encode("utf-8"))

        def _static(self, path: str) -> None:
            target = (WEB / (path.lstrip("/") or "index.html")).resolve()
            if WEB.resolve() not in target.parents and target != WEB.resolve() or not target.is_file():
                return self._send(404, {"content-type": "text/plain"}, b"not found")
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, {"content-type": kind}, target.read_bytes())

        def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_DELETE = do_OPTIONS = _answer

        def log_message(self, fmt: str, *args) -> None:  # keep the token out of the terminal
            sys.stderr.write(f"{self.command} {self.path.split('/mcp/')[0]} {args[1] if len(args) > 1 else ''}\n")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Dashboard  http://127.0.0.1:{port}/#token={token}")
    print(f"Connector  http://127.0.0.1:{port}/mcp/{token}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        store.close()
    return 0


def stdio(db: Path) -> int:
    """One JSON-RPC message per line in, one per line out (the MCP stdio transport)."""
    store = SqliteStore(db)
    store.create_schema()

    async def loop() -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            batch = message if isinstance(message, list) else [message]
            for item in batch:
                response = await handle_message(item, Tracker(store))
                if response is not None:
                    sys.stdout.write(json.dumps(response) + "\n")
                    sys.stdout.flush()

    asyncio.run(loop())
    store.close()
    return 0
