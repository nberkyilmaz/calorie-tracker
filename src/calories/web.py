"""The HTTP routes, shared by the Cloudflare Worker and the local server.

    POST /mcp/<token>     the connector (Streamable HTTP; the token can also come as a Bearer header on /mcp)
    GET  /api/overview    everything the dashboard draws          (Bearer token)
    GET  /api/export      the whole log as Markdown, readable and importable again (Bearer token)
    GET  /api/backup      every table, a page at a time, for `cli.py backup`; POST once the copy is checked
    GET  /api/nudge       the evening note, as the 9 pm push would send it (Bearer token)
    POST /api/tool        run one tool by name, from the dashboard (Bearer token)
    GET  /health          is it up

Without a token configured, nothing but /health answers.
"""

from __future__ import annotations

import hmac
import json
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from . import backup, tools
from .export import export_markdown
from .mcp import handle_post
from .once import Once
from .service import Tracker
from .store import Store

JSON_HEADERS = {"content-type": "application/json; charset=utf-8", "cache-control": "no-store"}
Header = Callable[[str], str | None]
Response = tuple[int, dict[str, str], str]


def authorized(given: str | None, token: str | None) -> bool:
    if not token or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), token.encode("utf-8"))


def bearer(value: str | None) -> str | None:
    if value and value.lower().startswith("bearer "):
        return value[7:].strip()
    return None


def given_token(url: str, header: Header) -> str | None:
    path = urlsplit(url).path.rstrip("/")
    return path[len("/mcp/"):] if path.startswith("/mcp/") else bearer(header("authorization"))


def whose(url: str, header: Header, people: list[tuple[str | None, Store]]) -> tuple[str | None, Store]:
    """Each person has their own token and their own database, so the token alone says whose log
    this is. Without a match it is the first person's, whose token `route` then refuses."""
    given = given_token(url, header)
    matches = [person for person in people if authorized(given, person[0])]
    return (matches or people)[0]


def _json(status: int, payload: Any) -> Response:
    return status, dict(JSON_HEADERS), json.dumps(payload)


async def route(method: str, url: str, header: Header, body: str, store: Store, token: str | None,
                now: Callable | None = None) -> Response:
    path = urlsplit(url).path.rstrip("/") or "/"
    method = method.upper()

    if path == "/health":
        return _json(200, {"ok": True})

    if path == "/mcp" or path.startswith("/mcp/"):
        if not authorized(given_token(url, header), token):
            return _json(404 if path.startswith("/mcp/") else 401, {"error": "not found" if path.startswith("/mcp/") else "a token is needed"})
        if method == "POST":
            status, out = await handle_post(body, Tracker(Once(store), now))
            return (status, dict(JSON_HEADERS), out) if out is not None else (status, {}, "")
        return 405, {"allow": "POST"}, ""

    if path.startswith("/api/"):
        if not authorized(bearer(header("authorization")), token):
            return _json(401, {"error": "a token is needed"})
        tracker = Tracker(Once(store), now)
        if path == "/api/overview" and method == "GET":
            return _json(200, await tracker.overview())
        if path == "/api/export" and method == "GET":
            text = await export_markdown(tracker)
            stamp = (await tracker.today()).isoformat()
            return 200, {
                "content-type": "text/markdown; charset=utf-8",
                "content-disposition": f'attachment; filename="calorie-log-{stamp}.md"',
                "cache-control": "no-store",
            }, text
        if path == "/api/backup" and method == "GET":
            query = parse_qs(urlsplit(url).query)
            after = query.get("after", ["0"])[0]
            page = await backup.dump(store, query.get("table", [None])[0], int(after) if after.isdigit() else 0)
            return _json(200, page) if page else _json(404, {"error": "no such table"})
        if path == "/api/backup" and method == "POST":
            # A copy was made and checked: the dashboard says how old it is.
            stamp = (await tracker.today()).isoformat()
            await tracker.save_settings({"last_backup": stamp})
            return _json(200, {"last_backup": stamp})
        if path == "/api/nudge" and method == "GET":
            note = await tracker.evening_note()
            return _json(200, {"text": note.text, "due": await tracker.nudge_due()})
        if path == "/api/tool" and method == "POST":
            try:
                request = json.loads(body or "{}")
            except ValueError:
                return _json(400, {"error": "the body is not JSON"})
            name = request.get("name")
            if name not in tools.HANDLERS:
                return _json(404, {"error": f"no tool {name!r}"})
            try:
                reply = await tools.call(tracker, name, request.get("arguments") or {})
            except tools.ToolError as error:
                return _json(400, {"error": str(error)})
            return _json(200, {"text": reply.text, "data": reply.data, "error": reply.error})
        return _json(404, {"error": "not found"})

    return _json(404, {"error": "not found"})
