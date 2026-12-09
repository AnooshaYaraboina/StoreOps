"""A minimal, spec-shaped implementation of the Agent2Agent (A2A) protocol over JSON-RPC 2.0.

Implemented:
* Agent Card discovery at `/.well-known/agent-card.json`
* `message/send`  - start a task, or continue one that is `input-required`
* `tasks/get`     - fetch task state
* `tasks/cancel`  - cancel a task
* Task lifecycle: submitted -> working -> input-required -> completed | failed | canceled | rejected

Because this is plain JSON-RPC over HTTP, agents written with different frameworks
(Command uses LangGraph, the specialists use the StoreOps native runtime) interoperate.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from . import config
from .auth import AuthError, bearer, mint_service_token, verify_service_token, verify_user_token
from .limits import Budget, LimitExceeded, budget_var
from .tracing import adopt, emit_event, outgoing_headers, service, span

log = logging.getLogger("storeops.a2a")

PROTOCOL_VERSION = "0.3.0"
TERMINAL = {"completed", "failed", "canceled", "rejected"}
USER_TOKEN_HEADER = "x-user-token"


# ---------------------------------------------------------------------------------------------
# message / task helpers
# ---------------------------------------------------------------------------------------------
def text_part(t: str) -> dict:
    return {"kind": "text", "text": t}


def data_part(d: dict) -> dict:
    return {"kind": "data", "data": d}


def make_message(role: str, text_: str | None = None, data: dict | None = None, **extra) -> dict:
    parts = []
    if text_:
        parts.append(text_part(text_))
    if data is not None:
        parts.append(data_part(data))
    return {"kind": "message", "role": role, "messageId": uuid.uuid4().hex, "parts": parts, **extra}


def message_text(msg: dict | None) -> str:
    if not msg:
        return ""
    return "\n".join(p.get("text", "") for p in msg.get("parts", []) if p.get("kind") == "text")


def message_data(msg: dict | None) -> dict:
    out: dict = {}
    for p in (msg or {}).get("parts", []):
        if p.get("kind") == "data" and isinstance(p.get("data"), dict):
            out.update(p["data"])
    return out


def task_result(task: dict) -> tuple[str, dict]:
    """Collapse a task's artifacts (or status message) into (text, data)."""
    txt, data = [], {}
    for a in task.get("artifacts", []):
        for p in a.get("parts", []):
            if p.get("kind") == "text":
                txt.append(p["text"])
            elif p.get("kind") == "data":
                data.update(p["data"])
    sm = task.get("status", {}).get("message")
    if not txt and sm:
        txt.append(message_text(sm))
    if sm:
        data = {**message_data(sm), **data}
    return "\n".join(txt), data


@dataclass
class Result:
    state: str  # completed | input-required | failed | rejected | canceled
    text: str = ""
    data: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------------------------
# task store - each agent persists tasks in its OWN database (Golden Rule 3)
# ---------------------------------------------------------------------------------------------
class TaskStore:
    def __init__(self, owner: str):
        self.engine = create_engine(config.database_url(f"agent_{owner}"))
        with self.engine.begin() as c:
            c.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS a2a_tasks (id VARCHAR(64) PRIMARY KEY, context_id VARCHAR(64), "
                    "state VARCHAR(32), body TEXT, updated_at FLOAT)"
                )
            )

    def get(self, task_id: str) -> dict | None:
        with self.engine.begin() as c:
            row = c.execute(text("SELECT body FROM a2a_tasks WHERE id=:i"), {"i": task_id}).first()
        return json.loads(row[0]) if row else None

    def put(self, task: dict) -> None:
        body = json.dumps(task, default=str)
        with self.engine.begin() as c:
            n = c.execute(
                text("UPDATE a2a_tasks SET state=:s, body=:b, updated_at=:u WHERE id=:i"),
                {"s": task["status"]["state"], "b": body, "u": time.time(), "i": task["id"]},
            ).rowcount
            if not n:
                c.execute(
                    text("INSERT INTO a2a_tasks (id, context_id, state, body, updated_at) VALUES (:i,:c,:s,:b,:u)"),
                    {"i": task["id"], "c": task["contextId"], "s": task["status"]["state"], "b": body, "u": time.time()},
                )

    def recent(self, limit: int = 50) -> list[dict]:
        with self.engine.begin() as c:
            rows = c.execute(text("SELECT body FROM a2a_tasks ORDER BY updated_at DESC LIMIT :l"), {"l": limit}).all()
        return [json.loads(r[0]) for r in rows]


# ---------------------------------------------------------------------------------------------
# server
# ---------------------------------------------------------------------------------------------
@dataclass
class Incoming:
    task: dict
    message: dict
    caller: str
    user_token: str | None
    resumed: bool

    @property
    def text(self) -> str:
        return message_text(self.message)

    @property
    def data(self) -> dict:
        return message_data(self.message)

    @property
    def user(self):
        if not self.user_token:
            return None
        try:
            return verify_user_token(self.user_token)
        except AuthError:
            return None


Handler = Callable[[Incoming], Awaitable[Result]]


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def build_a2a_app(card: dict, handler: Handler, allowed_callers: set[str]) -> FastAPI:
    """FastAPI app exposing one agent over A2A."""
    name = card["name"].lower().split()[0]
    store = TaskStore(name)
    app = FastAPI(title=card["name"])
    app.state.chaos_down = False
    app.state.store = store

    @app.get("/.well-known/agent-card.json")
    async def agent_card():
        return card

    @app.get("/health")
    async def health():
        if app.state.chaos_down:
            return JSONResponse({"status": "down"}, status_code=503)
        return {"status": "ok", "agent": card["name"]}

    @app.post("/admin/chaos")
    async def chaos(req: Request):
        caller = _auth(req)
        if caller != "gateway":
            return JSONResponse({"error": "forbidden"}, status_code=403)
        app.state.chaos_down = bool((await req.json()).get("down"))
        return {"down": app.state.chaos_down}

    @app.get("/admin/tasks")
    async def tasks(req: Request):
        if _auth(req) != "gateway":
            return JSONResponse({"error": "forbidden"}, status_code=403)
        return store.recent()

    def _auth(req: Request) -> str:
        return verify_service_token(bearer(req.headers.get("authorization")))

    @app.post("/")
    async def rpc(req: Request):
        if app.state.chaos_down:  # simulated outage for demo scenario E
            return JSONResponse({"error": "service unavailable"}, status_code=503)
        body = await req.json()
        rid = body.get("id")
        try:
            try:
                caller = _auth(req)
            except AuthError as e:
                raise RpcError(-32003, f"unauthorized: {e}")
            if caller not in allowed_callers:
                raise RpcError(-32003, f"caller '{caller}' may not call {card['name']}")
            adopt(req.headers)
            budget_var.set(Budget.from_headers(req.headers))
            method, params = body.get("method"), body.get("params") or {}
            if method == "message/send":
                result = await _send(params, caller, req.headers.get(USER_TOKEN_HEADER))
            elif method == "tasks/get":
                result = store.get(params.get("id", "")) or _raise(RpcError(-32001, "task not found"))
            elif method == "tasks/cancel":
                result = _cancel(params.get("id", ""))
            else:
                raise RpcError(-32601, f"method not found: {method}")
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except RpcError as e:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": e.code, "message": e.message}}

    def _set_state(task: dict, state: str, msg: dict | None = None) -> None:
        task["status"] = {"state": state, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if msg:
            task["status"]["message"] = msg
        store.put(task)
        emit_event("task.state", agent=name, task_id=task["id"], state=state)

    def _cancel(task_id: str) -> dict:
        task = store.get(task_id) or _raise(RpcError(-32001, "task not found"))
        if task["status"]["state"] in TERMINAL:
            raise RpcError(-32002, "task is not cancelable")
        _set_state(task, "canceled")
        return task

    async def _send(params: dict, caller: str, user_token: str | None) -> dict:
        msg = params.get("message") or {}
        task_id = msg.get("taskId")
        resumed = False
        if task_id:
            task = store.get(task_id) or _raise(RpcError(-32001, "task not found"))
            if task["status"]["state"] != "input-required":
                raise RpcError(-32002, f"task is {task['status']['state']}, not input-required")
            resumed = True
        else:
            task = {
                "kind": "task",
                "id": uuid.uuid4().hex,
                "contextId": msg.get("contextId") or uuid.uuid4().hex,
                "history": [],
                "artifacts": [],
                "metadata": {"caller": caller, "trace_id": outgoing_headers()["x-trace-id"]},
            }
            _set_state(task, "submitted")
        task["history"].append(msg)
        _set_state(task, "working")
        inc = Incoming(task=task, message=msg, caller=caller, user_token=user_token, resumed=resumed)
        budget = budget_var.get()
        async with span(f"a2a.{name}.task", kind="agent", task_id=task["id"], caller=caller, resumed=resumed) as attrs:
            try:
                res = await asyncio.wait_for(handler(inc), timeout=budget.remaining_s if budget else config.A2A_TIMEOUT_S)
            except asyncio.TimeoutError:
                res = Result("failed", "Timed out before finishing.", {"error": "timeout"})
            except LimitExceeded as e:
                res = Result("failed", f"Stopped: {e}", {"error": "limit_exceeded"})
            except Exception as e:  # never leak a stack trace to the caller
                log.exception("handler failed")
                res = Result("failed", f"Internal error: {type(e).__name__}", {"error": str(e)[:300]})
            attrs["state"] = res.state
        reply = make_message("agent", res.text, res.data, taskId=task["id"], contextId=task["contextId"])
        task["history"].append(reply)
        if res.state in ("completed",):
            task["artifacts"].append(
                {"artifactId": uuid.uuid4().hex, "name": "result", "parts": reply["parts"]}
            )
        _set_state(task, res.state, reply)
        return task

    return app


def _raise(e: Exception):
    raise e


# ---------------------------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------------------------
class AgentUnavailable(Exception):
    pass


_http: httpx.AsyncClient | None = None


def _client() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient()
    return _http


async def get_card(agent: str, timeout: float = 3.0) -> dict:
    r = await _client().get(f"{config.agent_url(agent)}/.well-known/agent-card.json", timeout=timeout)
    r.raise_for_status()
    return r.json()


async def call_agent(
    agent: str,
    method: str,
    params: dict,
    *,
    user_token: str | None = None,
    timeout: float | None = None,
    budget: Budget | None = None,
) -> dict:
    """Low-level JSON-RPC call. Raises AgentUnavailable on transport problems."""
    headers = {"Authorization": f"Bearer {mint_service_token(service(), 600)}", **outgoing_headers()}
    if budget:
        headers.update(budget.headers())
    if user_token:
        headers[USER_TOKEN_HEADER] = user_token
    payload = {"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": method, "params": params}
    t = timeout or (budget.remaining_s if budget else config.A2A_TIMEOUT_S)
    try:
        r = await _client().post(f"{config.agent_url(agent)}/", json=payload, headers=headers, timeout=t)
    except (httpx.TransportError, httpx.TimeoutException) as e:
        raise AgentUnavailable(f"{agent}: {type(e).__name__}") from e
    if r.status_code >= 500:
        raise AgentUnavailable(f"{agent}: HTTP {r.status_code}")
    body = r.json()
    if "error" in body:
        raise RpcError(body["error"]["code"], body["error"]["message"])
    return body["result"]


async def send_message(
    agent: str,
    text_: str | None = None,
    data: dict | None = None,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    user_token: str | None = None,
    timeout: float | None = None,
    budget: Budget | None = None,
) -> dict:
    msg = make_message("user", text_, data)
    if task_id:
        msg["taskId"] = task_id
    if context_id:
        msg["contextId"] = context_id
    async with span(f"a2a.call.{agent}", kind="a2a-client", agent=agent, resume=bool(task_id)):
        return await call_agent(agent, "message/send", {"message": msg}, user_token=user_token, timeout=timeout, budget=budget)
