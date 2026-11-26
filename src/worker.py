"""The Cloudflare Worker: the connector and the dashboard's API, on D1.

The dashboard's files (web/) are served by Workers static assets before this runs; every
other path comes here. The token is the Worker secret MCP_TOKEN.

Every hour the cron trigger asks whether it is the owner's nudge hour (9 pm their time by
default, wherever they are) and, if a ntfy topic is set as the secret NTFY_TOPIC, pushes the
day's total to the phone. Without that secret the cron does nothing.
"""

from js import Object, fetch
from pyodide.ffi import to_js
from workers import Response, WorkerEntrypoint

from calories.d1 import D1Store
from calories.service import Tracker
from calories.web import route


def _secret(env, name):
    value = getattr(env, name, None)
    return str(value) if value else None


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        method = request.method
        body = await request.text() if method in ("POST", "PUT", "PATCH") else ""
        status, headers, out = await route(
            method, request.url, request.headers.get, body, D1Store(self.env.DB), _secret(self.env, "MCP_TOKEN")
        )
        return Response(out, status=status, headers=headers)

    async def scheduled(self, *args):
        topic = _secret(self.env, "NTFY_TOPIC")
        if not topic:
            return
        tracker = Tracker(D1Store(self.env.DB))
        if not await tracker.nudge_due():
            return
        note = await tracker.evening_note()
        options = {
            "method": "POST",
            "body": note.text,
            "headers": {"Title": "Today's food", "Tags": "fork_and_knife", "Priority": "default"},
        }
        await fetch(f"https://ntfy.sh/{topic}", to_js(options, dict_converter=Object.fromEntries))
