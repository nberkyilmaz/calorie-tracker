"""A small Model Context Protocol server: JSON-RPC 2.0 over Streamable HTTP, stateless.

Each POST carries one message (or, from older clients, a batch) and gets the answer back
as plain JSON. There is no session and no server-to-client stream, which the protocol
allows, and which suits a Worker that keeps nothing between requests.
"""

from __future__ import annotations

import json
import traceback
from typing import Any

from . import tools
from .service import Tracker

SUPPORTED_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
SERVER_INFO = {"name": "calorie-tracker", "title": "Calorie tracker", "version": "0.2.0"}

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _error(message_id: Any, code: int, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": text}}


def _result(message_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def negotiate(requested: str | None) -> str:
    return requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]


async def handle_message(message: Any, tracker: Tracker) -> dict[str, Any] | None:
    """One JSON-RPC message in; the response, or None for a notification or a response."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "not a JSON-RPC 2.0 message")
    method = message.get("method")
    if method is None:
        return None  # a response to something we never asked: nothing to do
    message_id = message.get("id")
    notification = "id" not in message
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return None if notification else _error(message_id, INVALID_PARAMS, "params should be an object")
    try:
        if method == "initialize":
            result = {
                "protocolVersion": negotiate(params.get("protocolVersion")),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": await tracker.instructions(),
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tools.offered(await tracker.targets())}
        elif method == "tools/call":
            result = await _call_tool(params, tracker)
            if result is None:
                return _error(message_id, INVALID_PARAMS, f"unknown tool: {params.get('name')}")
        elif method == "resources/list":
            result = {"resources": []}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method == "prompts/list":
            result = {"prompts": []}
        elif method.startswith("notifications/"):
            return None
        else:
            return None if notification else _error(message_id, METHOD_NOT_FOUND, f"method not found: {method}")
    except Exception as error:  # the client gets a clean error; the log gets the detail
        traceback.print_exc()
        return None if notification else _error(message_id, INTERNAL_ERROR, f"{type(error).__name__}: {error}")
    return None if notification else _result(message_id, result)


async def _call_tool(params: dict[str, Any], tracker: Tracker) -> dict[str, Any] | None:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    if name not in tools.HANDLERS:
        return None
    try:
        reply = await tools.call(tracker, name, arguments)
    except tools.ToolError as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    except Exception as error:
        traceback.print_exc()
        return {"content": [{"type": "text", "text": f"Something went wrong: {type(error).__name__}: {error}"}], "isError": True}
    return {"content": [{"type": "text", "text": reply.text}], "isError": bool(reply.error)}


async def handle_post(body: str, tracker: Tracker) -> tuple[int, str | None]:
    """The body of an HTTP POST to the endpoint -> (status, JSON body or None for 202)."""
    try:
        message = json.loads(body)
    except ValueError:
        return 400, json.dumps(_error(None, PARSE_ERROR, "the body is not JSON"))
    if isinstance(message, list):
        if not message:
            return 400, json.dumps(_error(None, INVALID_REQUEST, "an empty batch"))
        responses = [r for r in [await handle_message(m, tracker) for m in message] if r is not None]
        return (200, json.dumps(responses)) if responses else (202, None)
    response = await handle_message(message, tracker)
    return (200, json.dumps(response)) if response is not None else (202, None)
