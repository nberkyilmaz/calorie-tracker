"""The Cloudflare Worker: the connector and the dashboard's API, on D1.

The dashboard's files (web/) are served by Workers static assets before this runs; every
other path comes here. The token is the Worker secret MCP_TOKEN.
"""

from workers import Response, WorkerEntrypoint

from calories.d1 import D1Store
from calories.web import route


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        method = request.method
        body = await request.text() if method in ("POST", "PUT", "PATCH") else ""
        token = getattr(self.env, "MCP_TOKEN", None)
        status, headers, out = await route(
            method, request.url, request.headers.get, body, D1Store(self.env.DB), str(token) if token else None
        )
        return Response(out, status=status, headers=headers)
