import asyncio
import json
import unittest
from datetime import datetime, timezone

from tests import FIXTURES

from calories import tools
from calories.clock import local_now, utc_offset
from calories.importer import import_text
from calories.sqlite_store import SqliteStore
from calories.web import route

SAMPLE = (FIXTURES / "sample-log.md").read_text(encoding="utf-8")
EVENING = datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc)
TOKEN = "test-token-0123456789"


def store():
    s = SqliteStore()
    s.create_schema()
    asyncio.run(s.batch(import_text(SAMPLE, "sample-log.md")[2]))
    return s


def call(s, method, path, body=None, headers=None):
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    return asyncio.run(
        route(method, f"https://example.test{path}", headers.get, json.dumps(body) if body is not None else "", s, TOKEN,
              now=lambda: EVENING)
    )


def rpc(s, method, params=None, message_id=1):
    message = {"jsonrpc": "2.0", "method": method}
    if message_id is not None:
        message["id"] = message_id
    if params is not None:
        message["params"] = params
    return call(s, "POST", f"/mcp/{TOKEN}", message)


class ProtocolTest(unittest.TestCase):
    def test_initialize(self):
        status, headers, body = rpc(store(), "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        self.assertEqual(status, 200)
        result = json.loads(body)["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertIn("tools", result["capabilities"])
        self.assertIn("2,000 kcal", result["instructions"])

    def test_an_unknown_version_gets_the_newest(self):
        _, _, body = rpc(store(), "initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(json.loads(body)["result"]["protocolVersion"], "2025-11-25")

    def test_a_notification_gets_202(self):
        status, _, body = rpc(store(), "notifications/initialized", message_id=None)
        self.assertEqual((status, body), (202, ""))

    def test_tools_list(self):
        _, _, body = rpc(store(), "tools/list")
        names = [t["name"] for t in json.loads(body)["result"]["tools"]]
        self.assertEqual(names, [t["name"] for t in tools.TOOLS])
        for tool in json.loads(body)["result"]["tools"]:
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_tools_call(self):
        _, _, body = rpc(store(), "tools/call", {"name": "log_food", "arguments": {"items": [{"food": "Walnuts, 20 g"}]}})
        result = json.loads(body)["result"]
        self.assertFalse(result["isError"])
        self.assertIn("Walnuts, 20 g: 135 (label)", result["content"][0]["text"])

    def test_bad_arguments_are_a_tool_error(self):
        _, _, body = rpc(store(), "tools/call", {"name": "log_weight", "arguments": {"weight": "heavy"}})
        result = json.loads(body)["result"]
        self.assertTrue(result["isError"])
        self.assertIn("weight should be a number", result["content"][0]["text"])

    def test_an_unknown_tool(self):
        _, _, body = rpc(store(), "tools/call", {"name": "nope", "arguments": {}})
        self.assertEqual(json.loads(body)["error"]["code"], -32602)

    def test_an_unknown_method(self):
        _, _, body = rpc(store(), "sampling/createMessage")
        self.assertEqual(json.loads(body)["error"]["code"], -32601)

    def test_not_json(self):
        status, _, body = asyncio.run(route("POST", f"https://x/mcp/{TOKEN}", {}.get, "{nope", store(), TOKEN))
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"]["code"], -32700)

    def test_a_batch(self):
        s = store()
        batch = [{"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/initialized"}]
        status, _, body = call(s, "POST", f"/mcp/{TOKEN}", batch)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), [{"jsonrpc": "2.0", "id": 1, "result": {}}])

    def test_get_is_not_offered(self):
        status, headers, _ = call(store(), "GET", f"/mcp/{TOKEN}")
        self.assertEqual((status, headers.get("allow")), (405, "POST"))


class AuthTest(unittest.TestCase):
    def test_a_wrong_token_in_the_path(self):
        status, _, _ = rpc_with_path("/mcp/wrong", "ping")
        self.assertEqual(status, 404)

    def test_a_bearer_token(self):
        status, _, _ = call(store(), "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(status, 200)

    def test_no_token(self):
        status, _, _ = call(store(), "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(status, 401)

    def test_no_token_configured_means_closed(self):
        status, _, _ = asyncio.run(route("POST", "https://x/mcp/anything", {}.get, "{}", store(), None))
        self.assertEqual(status, 404)
        status, _, _ = asyncio.run(route("POST", "https://x/mcp", {"authorization": "Bearer "}.get, "{}", store(), ""))
        self.assertEqual(status, 401)

    def test_the_api_needs_the_token(self):
        self.assertEqual(call(store(), "GET", "/api/overview")[0], 401)
        status, _, body = call(store(), "GET", "/api/overview", headers={"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["today"], "2026-03-03")

    def test_the_api_runs_a_tool(self):
        status, _, body = call(store(), "POST", "/api/tool", {"name": "day_summary", "arguments": {}}, {"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(status, 200)
        self.assertIn("1,180 of 2,000", json.loads(body)["text"])

    def test_health(self):
        self.assertEqual(call(store(), "GET", "/health")[0], 200)


def rpc_with_path(path, method):
    return call(store(), "POST", path, {"jsonrpc": "2.0", "id": 1, "method": method})


class ClockTest(unittest.TestCase):
    def test_daylight_time(self):
        winter = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
        summer = datetime(2026, 7, 15, 12, tzinfo=timezone.utc)
        self.assertEqual(utc_offset("America/Toronto", winter).total_seconds() / 3600, -5)
        self.assertEqual(utc_offset("America/Toronto", summer).total_seconds() / 3600, -4)
        self.assertEqual(utc_offset("Calgary", summer).total_seconds() / 3600, -6)
        self.assertEqual(utc_offset("America/Regina", summer).total_seconds() / 3600, -6)

    def test_the_changeover(self):
        # 2026: daylight time from Mar 8, 07:00 UTC to Nov 1, 06:00 UTC in Toronto.
        self.assertEqual(local_now("America/Toronto", datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc)).hour, 1)
        self.assertEqual(local_now("America/Toronto", datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)).hour, 3)
        self.assertEqual(local_now("America/Toronto", datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc)).hour, 1)
        self.assertEqual(local_now("America/Toronto", datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)).hour, 1)


if __name__ == "__main__":
    unittest.main()
