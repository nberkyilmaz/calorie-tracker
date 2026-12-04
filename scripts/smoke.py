"""Talk to a running connector the way an MCP client does, and print what comes back.

    python scripts/smoke.py https://calorie-tracker.example.workers.dev   (token from data/.token)
    python scripts/smoke.py http://127.0.0.1:8787 --token ...

Read-only unless --write, which logs a test item and removes it again.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def post(url: str, message: dict, headers: dict | None = None) -> tuple[int, dict | None, float]:
    data = json.dumps(message).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            "user-agent": "calorie-tracker-smoke/1.0",
            **(headers or {}),
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            return response.status, (json.loads(body) if body else None), time.perf_counter() - started
    except urllib.error.HTTPError as error:
        return error.code, {"body": error.read().decode("utf-8", "replace")}, time.perf_counter() - started


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("--token", default=None)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    token = args.token or (ROOT / "data" / ".token").read_text(encoding="utf-8").strip()
    url = args.base.rstrip("/") + "/mcp/" + token
    failures = 0
    counter = iter(range(1, 1000))

    def rpc(method: str, params: dict | None = None, notify: bool = False):
        message = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
        if not notify:
            message["id"] = next(counter)
        return post(url, message)

    def show(label: str, status: int, body, seconds: float, expect: int = 200) -> dict | None:
        nonlocal failures
        ok = status == expect and not (body or {}).get("error")
        failures += 0 if ok else 1
        print(f"{'ok ' if ok else 'BAD'} {label:<28} {status} {seconds * 1000:6.0f} ms")
        return body

    status, body, took = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "1"}})
    body = show("initialize", status, body, took)
    if body:
        print("    instructions:", body["result"]["instructions"][:160], "...")
    show("notifications/initialized", *rpc("notifications/initialized", notify=True), expect=202)
    status, body, took = rpc("tools/list")
    body = show("tools/list", status, body, took)
    offered = [t["name"] for t in body["result"]["tools"]] if body and "result" in body else []
    print(f"    {len(offered)} tools:", ", ".join(offered))

    calls = [
        ("day_summary", {"date": "2026-11-25", "detail": False}),
        ("progress", {}),
        ("weekly_review", {"date": "2026-11-23"}),
        ("find_food", {"query": "greek yoghurt", "grams": 150}),
        ("what_fits", {"kcal_left": 300, "protein_short": 25}),
        ("friend_message", {"date": "2026-11-25"}),
        ("about_me", {}),
        ("lift_progress", {"day": "next"}),
    ]
    if args.write:
        calls += [
            ("log_food", {"items": [{"food": "Smoke test, 10 g", "kcal": 65}], "date": "2026-11-25"}),
            ("remove_entry", {"entry_id": "last"}),
        ]
    for name, arguments in (call for call in calls if call[0] in offered):  # not everyone keeps every part
        status, body, took = rpc("tools/call", {"name": name, "arguments": arguments})
        body = show(f"tools/call {name}", status, body, took)
        if body and "result" in body:
            result = body["result"]
            if result.get("isError"):
                failures += 1
                print("    TOOL ERROR")
            print("    " + result["content"][0]["text"][:400])

    status, body, took = post(args.base.rstrip("/") + "/mcp/not-the-token", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    show("wrong token is refused", status, None, took, expect=404)
    print("all good" if not failures else f"{failures} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
