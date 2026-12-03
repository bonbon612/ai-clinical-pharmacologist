"""Async client used by the Streamlit MCP inspector."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcp import StdioServerParameters
from mcp.client import Client
from mcp.client.sse import sse_client

ROOT = Path(__file__).resolve().parents[1]
REMOTE_CACHE_TTL_SECONDS = 300
TOTAL_OPERATION_TIMEOUT_SECONDS = 12.0
_REMOTE_CACHE: dict[str, tuple[float, Any]] = {}


@dataclass
class Exchange:
    request: dict
    response: dict


def _model(value: Any) -> dict:
    if hasattr(value, "model_dump"):
        return value.model_dump(by_alias=True, exclude_none=True)
    return value if isinstance(value, dict) else {"value": value}


def _server(source: str, network_url: str):
    if source == "stdio":
        return StdioServerParameters(command=sys.executable, args=["-m", "clinical_mcp.server"], cwd=str(ROOT))
    # A URL string selects Streamable HTTP in the SDK. Legacy SSE needs its own transport.
    if source == "network" and urlsplit(network_url).path.rstrip("/").endswith("/sse"):
        return sse_client(network_url)
    return network_url


async def list_tools(source: str, network_url: str) -> tuple[list[dict], Exchange]:
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    cache_key = f"tools:{network_url}" if source == "remote" else ""
    if cache_key and (cached := _cache_get(cache_key)) is not None:
        return cached
    result = await _client_operation(source, network_url, "list")
    data = _model(result)
    value = (data.get("tools", []), Exchange(request, {"jsonrpc": "2.0", "id": 1, "result": data}))
    if cache_key:
        _cache_put(cache_key, value)
    return value


async def call_tool(source: str, network_url: str, name: str, arguments: dict) -> tuple[dict, Exchange]:
    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
    cache_key = ""
    if source == "remote":
        cache_key = f"call:{network_url}:{name}:{json.dumps(arguments, ensure_ascii=False, sort_keys=True)}"
        if (cached := _cache_get(cache_key)) is not None:
            return cached
    result = await _client_operation(source, network_url, "call", name, arguments)
    data = _model(result)
    if data.get("isError") or data.get("is_error"):
        raise RuntimeError(_content_text(data) or "MCP tool error")
    value = (_structured(data), Exchange(request, {"jsonrpc": "2.0", "id": 2, "result": data}))
    if cache_key:
        _cache_put(cache_key, value)
    return value


async def _client_operation(source: str, url: str, operation: str,
                            name: str = "", arguments: dict | None = None):
    last_error = None
    deadline = time.monotonic() + TOTAL_OPERATION_TIMEOUT_SECONDS
    for attempt in range(3):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            # Include connection setup and teardown in the shared retry budget.
            async with asyncio.timeout(remaining):
                async with Client(_server(source, url)) as client:
                    if operation == "list":
                        return await client.list_tools()
                    return await client.call_tool(name, arguments or {})
        except Exception as exc:  # retries are deliberate at the network boundary
            last_error = exc
            if attempt < 2:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(0.35 * (attempt + 1), remaining))
    raise RuntimeError(f"MCP недоступен после 3 попыток: {last_error}")


def _cache_get(key: str):
    item = _REMOTE_CACHE.get(key)
    if not item:
        return None
    created_at, value = item
    if time.monotonic() - created_at > REMOTE_CACHE_TTL_SECONDS:
        _REMOTE_CACHE.pop(key, None)
        return None
    return value


def _cache_put(key: str, value: Any) -> None:
    _REMOTE_CACHE[key] = (time.monotonic(), value)


def _structured(result: dict) -> dict:
    structured = result.get("structuredContent") or result.get("structured_content")
    if isinstance(structured, dict):
        return structured
    text = _content_text(result)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"value": value}
    except (json.JSONDecodeError, TypeError):
        return {"text": text}


def _content_text(result: dict) -> str:
    return "\n".join(item.get("text", "") for item in result.get("content", [])
                     if isinstance(item, dict) and item.get("type") == "text")
