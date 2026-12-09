"""One trace ID follows a request across every agent and MCP server (Golden Rule 5).

Spans are sent (fire-and-forget) to the gateway, which stores them for the Traces page, and
optionally exported as OTLP/HTTP JSON to Jaeger or any OpenTelemetry collector.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx

from . import config
from .pii import mask

log = logging.getLogger("storeops.tracing")

SERVICE_NAME = contextvars.ContextVar("service_name", default=os.getenv("STOREOPS_SERVICE", "unknown"))
trace_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)
span_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("span_id", default=None)

TRACE_HEADER = "x-trace-id"
PARENT_HEADER = "x-parent-span-id"

_client: httpx.AsyncClient | None = None
_bg: set[asyncio.Task] = set()
_service = os.getenv("STOREOPS_SERVICE", "unknown")


def set_service(name: str) -> None:
    global _service
    _service = name


def service() -> str:
    return _service


def new_trace_id() -> str:
    return secrets.token_hex(16)


def current_trace_id() -> str:
    tid = trace_id_var.get()
    if not tid:
        tid = new_trace_id()
        trace_id_var.set(tid)
    return tid


def adopt(headers: dict[str, str] | Any) -> None:
    """Continue the caller's trace from incoming request headers."""
    tid = headers.get(TRACE_HEADER) if headers else None
    trace_id_var.set(tid or new_trace_id())
    span_id_var.set(headers.get(PARENT_HEADER) if headers else None)


def outgoing_headers() -> dict[str, str]:
    h = {TRACE_HEADER: current_trace_id()}
    if span_id_var.get():
        h[PARENT_HEADER] = span_id_var.get()  # type: ignore[assignment]
    return h


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=2.0)
    return _client


def fire_and_forget(coro) -> None:
    try:
        t = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        return
    _bg.add(t)
    t.add_done_callback(_bg.discard)


async def _post(url: str, payload: dict, headers: dict | None = None) -> None:
    try:
        await _http().post(url, json=payload, headers=headers)
    except Exception as e:  # tracing must never break the request
        log.debug("telemetry post failed: %s", e)


def _otlp(span: dict) -> dict:
    def attr(k, v):
        return {"key": k, "value": {"stringValue": str(v)}}

    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [attr("service.name", span["service"])]},
                "scopeSpans": [
                    {
                        "scope": {"name": "storeops"},
                        "spans": [
                            {
                                "traceId": span["trace_id"],
                                "spanId": span["span_id"],
                                "parentSpanId": span.get("parent_id") or "",
                                "name": span["name"],
                                "kind": 1,
                                "startTimeUnixNano": str(int(span["start"] * 1e9)),
                                "endTimeUnixNano": str(int(span["end"] * 1e9)),
                                "attributes": [attr(k, v) for k, v in span["attrs"].items()],
                                "status": {"code": 2 if span["status"] == "error" else 1},
                            }
                        ],
                    }
                ],
            }
        ]
    }


def export_span(span: dict) -> None:
    from .auth import mint_service_token

    fire_and_forget(
        _post(
            f"{config.GATEWAY_URL}/internal/spans",
            span,
            {"Authorization": f"Bearer {mint_service_token(_service, 120)}"},
        )
    )
    if config.OTLP_ENDPOINT:
        fire_and_forget(_post(f"{config.OTLP_ENDPOINT.rstrip('/')}/v1/traces", _otlp(span)))


@asynccontextmanager
async def span(name: str, kind: str = "internal", **attrs: Any):
    tid = current_trace_id()
    parent = span_id_var.get()
    sid = secrets.token_hex(8)
    token = span_id_var.set(sid)
    rec: dict[str, Any] = {
        "trace_id": tid,
        "span_id": sid,
        "parent_id": parent,
        "name": name,
        "kind": kind,
        "service": _service,
        "start": time.time(),
        "attrs": dict(attrs),
        "status": "ok",
    }
    try:
        yield rec["attrs"]
    except BaseException as e:
        rec["status"] = "error"
        rec["attrs"]["error"] = f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        span_id_var.reset(token)
        rec["end"] = time.time()
        rec["duration_ms"] = round((rec["end"] - rec["start"]) * 1000, 1)
        rec["attrs"] = mask({k: (v if isinstance(v, (int, float, bool)) else str(v)[:2000]) for k, v in rec["attrs"].items()})
        export_span(rec)


def emit_event(kind: str, **data: Any) -> None:
    """Live activity feed for the dashboard (SSE)."""
    from .auth import mint_service_token

    payload = {"kind": kind, "service": _service, "trace_id": current_trace_id(), "ts": time.time(), "data": mask(data)}
    fire_and_forget(
        _post(
            f"{config.GATEWAY_URL}/internal/events",
            payload,
            {"Authorization": f"Bearer {mint_service_token(_service, 120)}"},
        )
    )
