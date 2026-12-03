"""The Cloudflare Worker: the connector and the dashboard's API, on D1.

The dashboard's files (web/) are served by Workers static assets before this runs; every
other path comes here.

Each person has a database and a token of their own: the binding DB with the secret MCP_TOKEN,
and for more people DB_2 with MCP_TOKEN_2, and so on. The token says whose log a request is for.

Every hour the cron trigger asks, for each person with a ntfy topic (the secret NTFY_TOPIC,
NTFY_TOPIC_2, ...), whether it is their nudge hour (9 pm their time by default, wherever they
are) and if so pushes the day's total to their phone. Without a topic it does nothing.
"""

from js import Object, fetch
from pyodide.ffi import to_js
from workers import Response, WorkerEntrypoint

from calories.d1 import D1Store
from calories.service import Tracker
from calories.web import route, whose

SUFFIXES = ("", "_2", "_3", "_4")


def _secret(env, name):
    value = getattr(env, name, None)
    return str(value) if value else None


def _people(env):
    """(token, store, ntfy topic) for everyone who has a database here."""
    return [
        (_secret(env, "MCP_TOKEN" + suffix), D1Store(getattr(env, "DB" + suffix)), _secret(env, "NTFY_TOPIC" + suffix))
        for suffix in SUFFIXES
        if getattr(env, "DB" + suffix, None)
    ]


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        method = request.method
        body = await request.text() if method in ("POST", "PUT", "PATCH") else ""
        token, store = whose(request.url, request.headers.get, [person[:2] for person in _people(self.env)])
        status, headers, out = await route(method, request.url, request.headers.get, body, store, token)
        return Response(out, status=status, headers=headers)

    async def scheduled(self, *args):
        for _, store, topic in _people(self.env):
            if topic:
                await self.nudge(Tracker(store), topic)

    async def nudge(self, tracker, topic):
        if not await tracker.nudge_due():
            return
        note = await tracker.evening_note()
        options = {
            "method": "POST",
            "body": note.text,
            "headers": {"Title": "Today's food", "Tags": "fork_and_knife", "Priority": "default"},
        }
        await fetch(f"https://ntfy.sh/{topic}", to_js(options, dict_converter=Object.fromEntries))
