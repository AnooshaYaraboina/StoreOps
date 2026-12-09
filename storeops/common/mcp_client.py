"""MCP client used by agents (and the gateway, read-only) to call tools over Streamable HTTP."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from . import config
from .auth import mint_service_token
from .limits import current_budget
from .tracing import outgoing_headers, service, span


class ToolError(Exception):
    pass


def _headers(approval_token: str | None, user_token: str | None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {mint_service_token(service(), 300)}", **outgoing_headers()}
    if approval_token:
        h["x-approval-token"] = approval_token
    if user_token:
        h["x-user-token"] = user_token
    return h


def _parse(result) -> Any:
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    if result.is_error:
        raise ToolError(" ".join(texts) or "tool error")
    sc = getattr(result, "structured_content", None)
    if isinstance(sc, dict) and set(sc) == {"result"} and isinstance(sc["result"], str):
        texts = [sc["result"]]
    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except json.JSONDecodeError:
            return texts[0]
    out = []
    for t in texts:
        try:
            out.append(json.loads(t))
        except json.JSONDecodeError:
            out.append(t)
    return out


async def call_tool(
    server: str,
    tool: str,
    args: dict | None = None,
    *,
    approval_token: str | None = None,
    user_token: str | None = None,
    timeout: float | None = None,
    count_step: bool = True,
) -> Any:
    if count_step:
        current_budget().step(f"mcp:{server}.{tool}")
    async with span(f"mcp.call.{server}.{tool}", kind="mcp-client", server=server, tool=tool):
        hc = httpx2.AsyncClient(headers=_headers(approval_token, user_token), timeout=timeout or config.MCP_TIMEOUT_S)
        try:
            async def go():
                async with Client(streamable_http_client(config.mcp_url(server), http_client=hc)) as c:
                    return await c.call_tool(tool, args or {})

            raw = await asyncio.wait_for(go(), timeout=timeout or config.MCP_TIMEOUT_S)
        except (OSError, httpx2.HTTPError) as e:
            raise ToolError(f"{server} MCP server unreachable: {type(e).__name__}") from e
        except asyncio.TimeoutError as e:
            raise ToolError(f"{server}.{tool} timed out") from e
        except Exception as e:  # anyio wraps transport failures in ExceptionGroups
            raise ToolError(f"{server} MCP server unreachable") from e
        finally:
            await hc.aclose()
        return _parse(raw)


async def list_tools(server: str) -> list[dict]:
    hc = httpx2.AsyncClient(headers=_headers(None, None), timeout=5)
    try:
        async with Client(streamable_http_client(config.mcp_url(server), http_client=hc)) as c:
            res = await c.list_tools()
            return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in res.tools]
    finally:
        await hc.aclose()
