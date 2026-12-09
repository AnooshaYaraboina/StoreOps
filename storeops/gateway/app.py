"""FastAPI gateway: auth, SSE live feed, the Approvals center, read-only data APIs for the
dashboard, traces, audit, kill switch and the scheduled stock check.

The gateway is the only component allowed to resume an input-required task, and it mints
single-use approval tokens only after an authorised human approves.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from typing import Any

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Column, Float, MetaData, String, Table, Text, create_engine, insert, select, text, update

from storeops.common import a2a, config, mcp_client
from storeops.common.auth import (
    AuthError, User, bearer, mint_approval_token, mint_service_token, mint_user_token, verify_service_token, verify_user_token,
)
from storeops.common.limits import Budget, budget_var
from storeops.common.pii import mask
from storeops.common.tracing import new_trace_id, set_service, span, trace_id_var
from storeops.mcp_servers.permissions import MATRIX, as_table

log = logging.getLogger("storeops.gateway")
set_service("gateway")

# ------------------------------------------------------------------------------------------------
# storage (the gateway's own database)
# ------------------------------------------------------------------------------------------------
md = MetaData()
approvals_t = Table(
    "approvals", md,
    Column("id", String(40), primary_key=True), Column("agent", String(20)), Column("task_id", String(64)),
    Column("context_id", String(64)), Column("title", String(300)), Column("summary", Text), Column("actions", Text),
    Column("risk", String(10)), Column("details", Text), Column("status", String(16)), Column("created_at", Float),
    Column("decided_at", Float), Column("decided_by", String(80)), Column("note", Text), Column("trace_id", String(64)),
    Column("requested_for", String(80)), Column("outcome", Text),
)
events_t = Table(
    "events", md, Column("id", String(40), primary_key=True), Column("ts", Float), Column("kind", String(40)),
    Column("service", String(40)), Column("trace_id", String(64)), Column("data", Text),
)
spans_t = Table(
    "spans", md, Column("span_id", String(32), primary_key=True), Column("trace_id", String(64)), Column("parent_id", String(32)),
    Column("name", String(200)), Column("kind", String(20)), Column("service", String(40)), Column("start", Float),
    Column("end", Float), Column("duration_ms", Float), Column("status", String(10)), Column("attrs", Text),
)
settings_t = Table("settings", md, Column("key", String(40), primary_key=True), Column("value", Text))

engine = create_engine(config.database_url("gateway"))
md.create_all(engine)


def setting(key: str, default: Any = None) -> Any:
    with engine.begin() as c:
        row = c.execute(select(settings_t.c.value).where(settings_t.c.key == key)).first()
    return json.loads(row[0]) if row else default


def set_setting(key: str, value: Any) -> None:
    with engine.begin() as c:
        if c.execute(update(settings_t).where(settings_t.c.key == key).values(value=json.dumps(value))).rowcount == 0:
            c.execute(insert(settings_t).values(key=key, value=json.dumps(value)))


# ------------------------------------------------------------------------------------------------
# users (demo accounts; override with STOREOPS_USERS='name:password:role,...')
# ------------------------------------------------------------------------------------------------
def _hash(pw: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), b"storeops-demo-salt", 100_000).hex()


USERS: dict[str, tuple[str, str]] = {}
for entry in os.getenv("STOREOPS_USERS", "admin:admin123:admin,manager:manager123:manager,staff:staff123:staff,viewer:viewer123:viewer").split(","):
    name, pw, role = entry.split(":")
    USERS[name] = (_hash(pw), role)


def current_user(request: Request, token: str | None = Query(None)) -> User:
    raw = token
    if not raw:
        try:
            raw = bearer(request.headers.get("authorization"))
        except AuthError:
            raise HTTPException(401, "login required")
    try:
        return verify_user_token(raw)
    except AuthError as e:
        raise HTTPException(401, str(e))


def raw_user_token(request: Request) -> str | None:
    try:
        return bearer(request.headers.get("authorization"))
    except AuthError:
        return None


def service_caller(request: Request) -> str:
    try:
        return verify_service_token(bearer(request.headers.get("authorization")))
    except AuthError as e:
        raise HTTPException(401, str(e))


def require(cond: bool, msg: str = "forbidden") -> None:
    if not cond:
        raise HTTPException(403, msg)


# ------------------------------------------------------------------------------------------------
# live event bus (SSE)
# ------------------------------------------------------------------------------------------------
subscribers: set[asyncio.Queue] = set()


def publish(event: dict) -> None:
    with engine.begin() as c:
        c.execute(insert(events_t).values(id=uuid.uuid4().hex, ts=event.get("ts", time.time()), kind=event["kind"],
                                          service=event.get("service"), trace_id=event.get("trace_id"),
                                          data=json.dumps(event.get("data", {}), default=str)))
    for q in list(subscribers):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass


def local_event(kind: str, **data) -> None:
    publish({"kind": kind, "service": "gateway", "trace_id": trace_id_var.get(), "ts": time.time(), "data": mask(data)})


# ------------------------------------------------------------------------------------------------
# app
# ------------------------------------------------------------------------------------------------
app = FastAPI(title="StoreOps Gateway", version="1.0.0")
app.add_middleware(
    CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(","),
    allow_methods=["*"], allow_headers=["*"],
)


@app.middleware("http")
async def trace_mw(request: Request, call_next):
    trace_id_var.set(request.headers.get("x-trace-id") or new_trace_id())
    budget_var.set(Budget())
    resp = await call_next(request)
    resp.headers["x-trace-id"] = trace_id_var.get() or ""
    return resp


@app.get("/health")
async def health():
    return {"status": "ok", "llm_provider": __import__("storeops.common.llm", fromlist=["provider"]).provider()}


# ---- auth -----------------------------------------------------------------------------------------
class Login(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
async def login(body: Login):
    rec = USERS.get(body.username)
    if not rec or rec[0] != _hash(body.password):
        raise HTTPException(401, "invalid credentials")
    user = User(body.username, rec[1])
    return {"token": mint_user_token(user), "user": {"username": user.username, "role": user.role,
                                                     "can_approve": user.can_approve, "can_operate": user.can_operate}}


@app.get("/api/me")
async def me(user: User = Depends(current_user)):
    return {"username": user.username, "role": user.role, "can_approve": user.can_approve, "can_operate": user.can_operate}


# ---- talking to agents -------------------------------------------------------------------------------
async def ask_agent(agent: str, text_: str, data: dict | None, user_tok: str | None, context_id: str | None = None) -> dict:
    t0 = time.time()
    async with span(f"gateway.ask.{agent}", kind="server", agent=agent):
        try:
            task = await a2a.send_message(agent, text_, data or {}, user_token=user_tok, context_id=context_id,
                                          budget=budget_var.get(), timeout=config.REQUEST_TIMEOUT_S)
        except a2a.AgentUnavailable as e:
            raise HTTPException(503, f"{agent} agent unavailable: {e}")
        except a2a.RpcError as e:
            raise HTTPException(400, e.message)
    answer, data_out = a2a.task_result(task)
    return {"answer": answer, "data": data_out, "state": task["status"]["state"], "task_id": task["id"],
            "context_id": task["contextId"], "trace_id": trace_id_var.get(), "latency_ms": round((time.time() - t0) * 1000)}


class Chat(BaseModel):
    message: str
    session_id: str | None = None
    data: dict | None = None


@app.post("/api/chat")
async def chat(body: Chat, request: Request, user: User = Depends(current_user)):
    require(user.can_operate, "viewers cannot run agents")
    local_event("chat.request", user=user.username, message=body.message[:200])
    res = await ask_agent("command", body.message, body.data, raw_user_token(request), body.session_id)
    local_event("chat.response", route=res["data"].get("route"), latency_ms=res["latency_ms"])
    return res


@app.post("/api/tickets/{ticket_id}/process")
async def process_ticket(ticket_id: str, request: Request, user: User = Depends(current_user)):
    require(user.can_operate)
    return await ask_agent("command", f"Process support ticket {ticket_id}", {"skill": "process_ticket", "ticket_id": ticket_id}, raw_user_token(request))


@app.post("/api/inventory/stock-check")
async def stock_check(request: Request, user: User = Depends(current_user)):
    require(user.can_operate)
    return await ask_agent("command", "Run the scheduled stock check", {"skill": "stock_check"}, raw_user_token(request))


class KnowledgeQ(BaseModel):
    question: str


@app.post("/api/knowledge/ask")
async def knowledge_ask(body: KnowledgeQ, request: Request, user: User = Depends(current_user)):
    require(user.can_operate)
    return await ask_agent("command", body.question, {"skill": "answer_policy_question"}, raw_user_token(request))


class MarketingReq(BaseModel):
    skill: str  # review_themes | draft_description | draft_campaign
    sku: str | None = None
    category: str | None = None


@app.post("/api/marketing/run")
async def marketing_run(body: MarketingReq, request: Request, user: User = Depends(current_user)):
    require(user.can_operate)
    require(body.skill in ("review_themes", "draft_description", "draft_campaign"), "unknown skill")
    data = {"skill": body.skill, **({"sku": body.sku} if body.sku else {}), **({"category": body.category} if body.category else {})}
    label = {"review_themes": "Analyse review themes", "draft_description": f"Write a new description for {body.sku}",
             "draft_campaign": f"Draft a {body.category} campaign email"}[body.skill]
    return await ask_agent("command", label, data, raw_user_token(request))


class InsightReq(BaseModel):
    question: str
    category: str | None = None


@app.post("/api/insights/ask")
async def insights_ask(body: InsightReq, request: Request, user: User = Depends(current_user)):
    require(user.can_operate)
    return await ask_agent("command", body.question, {"skill": "run_analytics" if not body.category else "explain_sales_change",
                                                       **({"category": body.category} if body.category else {})}, raw_user_token(request))


# ---- approvals -------------------------------------------------------------------------------------
def row_to_approval(r) -> dict:
    d = dict(r._mapping)
    for k in ("actions", "details", "outcome"):
        d[k] = json.loads(d[k]) if d.get(k) else None
    return d


@app.post("/internal/approvals")
async def create_approval(request: Request, caller: str = Depends(service_caller)):
    body = await request.json()
    require(body.get("agent") == caller, "agents may only file approvals for themselves")
    for a in body["actions"]:  # an agent cannot ask for a write it has no permission for
        require(caller in MATRIX.get(a["server"], {}).get("write", set()), f"{caller} cannot write to {a['server']}")
    aid = "AP-" + uuid.uuid4().hex[:8].upper()
    with engine.begin() as c:
        c.execute(insert(approvals_t).values(
            id=aid, agent=caller, task_id=body["task_id"], context_id=body.get("context_id"), title=body["title"],
            summary=body.get("summary", ""), actions=json.dumps(body["actions"]), risk=body.get("risk", "medium"),
            details=json.dumps(body.get("details", {}), default=str), status="pending", created_at=time.time(),
            trace_id=body.get("trace_id"), requested_for=body.get("requested_for"),
        ))
    publish({"kind": "approval.created", "service": caller, "trace_id": body.get("trace_id"), "ts": time.time(),
             "data": {"approval_id": aid, "title": body["title"], "agent": caller}})
    return {"id": aid, "status": "pending"}


@app.get("/api/approvals")
async def list_approvals(status: str | None = None, user: User = Depends(current_user)):
    q = select(approvals_t).order_by(approvals_t.c.created_at.desc()).limit(200)
    if status:
        q = q.where(approvals_t.c.status == status)
    with engine.begin() as c:
        rows = [row_to_approval(r) for r in c.execute(q)]
    if not user.can_approve:
        rows = mask(rows)
    return rows


@app.get("/api/approvals/{aid}")
async def get_approval(aid: str, user: User = Depends(current_user)):
    with engine.begin() as c:
        r = c.execute(select(approvals_t).where(approvals_t.c.id == aid)).first()
    if not r:
        raise HTTPException(404, "not found")
    return row_to_approval(r) if user.can_approve else mask(row_to_approval(r))


class Decision(BaseModel):
    decision: str  # approve | reject
    note: str | None = None


@app.post("/api/approvals/{aid}/decide")
async def decide(aid: str, body: Decision, request: Request, user: User = Depends(current_user)):
    require(user.can_approve, "only managers and admins can approve")
    require(body.decision in ("approve", "reject"), "decision must be approve or reject")
    if setting("kill_switch", False) and body.decision == "approve":
        raise HTTPException(423, "kill switch is ON - approvals are frozen")
    with engine.begin() as c:
        r = c.execute(select(approvals_t).where(approvals_t.c.id == aid)).first()
        if not r:
            raise HTTPException(404, "not found")
        ap = row_to_approval(r)
        if ap["requested_for"] == user.username and user.role != "admin":
            raise HTTPException(403, "four-eyes rule: you cannot approve your own request")
        # atomic claim -> a double click or two managers can never execute an action twice
        claimed = c.execute(update(approvals_t).where(approvals_t.c.id == aid, approvals_t.c.status == "pending")
                            .values(status="executing", decided_by=user.username, decided_at=time.time(), note=body.note)).rowcount
    if not claimed:
        raise HTTPException(409, f"approval already {ap['status']}")
    trace_id_var.set(ap["trace_id"] or trace_id_var.get())
    approved = body.decision == "approve"
    tokens = [mint_approval_token(aid, user.username, a["server"], a["tool"], a["args"]) for a in ap["actions"]] if approved else []
    payload = {"approval": {"id": aid, "decision": "approved" if approved else "rejected", "approver": user.username,
                            "note": body.note, "tokens": tokens}}
    try:
        task = await a2a.send_message(ap["agent"], f"Approval {aid}: {payload['approval']['decision']}", payload,
                                      task_id=ap["task_id"], user_token=raw_user_token(request), budget=Budget())
        state = task["status"]["state"]
        txt, dat = a2a.task_result(task)
        outcome = {"state": state, "text": txt, "results": dat.get("results")}
    except (a2a.AgentUnavailable, a2a.RpcError) as e:
        state, outcome = "error", {"state": "error", "text": str(e)}
    final = ("executed" if state == "completed" else "failed") if approved else "rejected"
    if state == "error":
        final = "pending"  # agent unreachable: release the claim so it can be retried
    with engine.begin() as c:
        c.execute(update(approvals_t).where(approvals_t.c.id == aid).values(status=final, outcome=json.dumps(outcome, default=str)))
    local_event("approval.decided", approval_id=aid, decision=body.decision, by=user.username, status=final)
    return {"id": aid, "status": final, "outcome": outcome}


# ---- internal telemetry ---------------------------------------------------------------------------------
@app.post("/internal/events")
async def ingest_event(request: Request, caller: str = Depends(service_caller)):
    ev = await request.json()
    ev["service"] = caller
    publish(ev)
    return {"ok": True}


@app.post("/internal/spans")
async def ingest_span(request: Request, caller: str = Depends(service_caller)):
    s = await request.json()
    with engine.begin() as c:
        c.execute(insert(spans_t).values(
            span_id=s["span_id"], trace_id=s["trace_id"], parent_id=s.get("parent_id"), name=s["name"], kind=s.get("kind"),
            service=caller, start=s["start"], end=s["end"], duration_ms=s.get("duration_ms"), status=s.get("status"),
            attrs=json.dumps(s.get("attrs", {}), default=str),
        ))
    return {"ok": True}


@app.get("/internal/kill-switch")
async def kill_switch_internal(caller: str = Depends(service_caller)):
    return {"enabled": bool(setting("kill_switch", False))}


@app.get("/api/events")
async def sse(user: User = Depends(current_user)):
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    subscribers.add(q)

    async def gen():
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(ev, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            subscribers.discard(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/events/recent")
async def recent_events(limit: int = 100, user: User = Depends(current_user)):
    with engine.begin() as c:
        rows = c.execute(select(events_t).order_by(events_t.c.ts.desc()).limit(min(limit, 500))).all()
    return [dict(r._mapping) | {"data": json.loads(r.data or "{}")} for r in rows]


# ---- traces -------------------------------------------------------------------------------------------
@app.get("/api/traces")
async def traces(limit: int = 50, user: User = Depends(current_user)):
    with engine.begin() as c:
        rows = c.execute(text(
            "SELECT trace_id, MIN(start) AS start, MAX(\"end\") AS end_ts, COUNT(*) AS spans, "
            "SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors FROM spans GROUP BY trace_id ORDER BY start DESC LIMIT :l"
        ), {"l": min(limit, 200)}).all()
        out = []
        for r in rows:
            root = c.execute(select(spans_t.c.name, spans_t.c.service).where(spans_t.c.trace_id == r.trace_id)
                             .order_by(spans_t.c.start).limit(1)).first()
            svcs = [x[0] for x in c.execute(text("SELECT DISTINCT service FROM spans WHERE trace_id=:t"), {"t": r.trace_id})]
            cost = c.execute(text("SELECT attrs FROM spans WHERE trace_id=:t AND kind='llm'"), {"t": r.trace_id}).all()
            usd = sum(float(json.loads(a[0]).get("cost_usd", 0) or 0) for a in cost)
            out.append({"trace_id": r.trace_id, "start": r.start, "duration_ms": round((r.end_ts - r.start) * 1000, 1),
                        "spans": r.spans, "errors": r.errors, "root": root.name if root else "", "services": svcs,
                        "llm_calls": len(cost), "cost_usd": round(usd, 5)})
    return out


@app.get("/api/traces/{trace_id}")
async def trace_detail(trace_id: str, user: User = Depends(current_user)):
    with engine.begin() as c:
        rows = c.execute(select(spans_t).where(spans_t.c.trace_id == trace_id).order_by(spans_t.c.start)).all()
    return [dict(r._mapping) | {"attrs": json.loads(r.attrs or "{}")} for r in rows]


# ---- read-only data for dashboard pages (gateway identity, MCP read tools only) ------------------------
async def mcp_read(server: str, tool: str, args: dict | None = None):
    try:
        return await mcp_client.call_tool(server, tool, args or {}, count_step=False)
    except mcp_client.ToolError as e:
        raise HTTPException(502, str(e))


def masked_for(user: User, data):
    return data if user.role in ("admin", "manager", "staff") else mask(data)


@app.get("/api/orders")
async def orders(status: str | None = None, user: User = Depends(current_user)):
    return mask(await mcp_read("orders", "list_orders", {"status": status, "limit": 200} if status else {"limit": 200}))


@app.get("/api/orders/{order_id}")
async def order(order_id: str, user: User = Depends(current_user)):
    return masked_for(user, await mcp_read("orders", "get_order", {"order_id": order_id}))


@app.get("/api/tickets")
async def tickets(user: User = Depends(current_user)):
    return mask(await mcp_read("orders", "list_tickets"))


@app.get("/api/refunds")
async def refunds(user: User = Depends(current_user)):
    return await mcp_read("orders", "list_refunds")


@app.get("/api/inventory")
async def inventory(category: str | None = None, user: User = Depends(current_user)):
    return await mcp_read("inventory", "list_stock", {"category": category} if category else {})


@app.get("/api/purchase-orders")
async def purchase_orders(user: User = Depends(current_user)):
    return await mcp_read("inventory", "list_purchase_orders")


@app.get("/api/products")
async def products(category: str | None = None, user: User = Depends(current_user)):
    return await mcp_read("catalog", "list_products", {"category": category} if category else {})


@app.get("/api/reviews")
async def reviews(category: str | None = None, sku: str | None = None, days: int = 90, user: User = Depends(current_user)):
    args = {"days": days, "limit": 300, **({"category": category} if category else {}), **({"sku": sku} if sku else {})}
    return await mcp_read("reviews", "list_reviews", args)


@app.get("/api/analytics/compare")
async def analytics_compare(category: str | None = None, days: int = 14, user: User = Depends(current_user)):
    return await mcp_read("analytics", "compare_periods", {"days": days, **({"category": category} if category else {})})


@app.get("/api/analytics/trend")
async def analytics_trend(category: str | None = None, days: int = 60, user: User = Depends(current_user)):
    return await mcp_read("analytics", "daily_trend", {"days": days, **({"category": category} if category else {})})


@app.get("/api/outbox")
async def outbox(user: User = Depends(current_user)):
    return mask(await mcp_read("notify", "list_outbox", {"limit": 100}))


@app.get("/api/overview")
async def overview(user: User = Depends(current_user)):
    async def safe(coro, default):
        try:
            return await coro
        except Exception:
            return default

    tix, low, cmp, refs = await asyncio.gather(
        safe(mcp_read("orders", "list_tickets", {"status": "open"}), []),
        safe(mcp_read("inventory", "list_low_stock"), []),
        safe(mcp_read("analytics", "compare_periods", {"days": 14}), {"totals": {}}),
        safe(mcp_read("orders", "list_refunds"), []),
    )
    with engine.begin() as c:
        pending = c.execute(text("SELECT COUNT(*) FROM approvals WHERE status='pending'")).scalar()
        executed = c.execute(text("SELECT COUNT(*) FROM approvals WHERE status='executed'")).scalar()
    return {"open_tickets": len(tix), "low_stock": len(low), "stocked_out": sum(1 for r in low if r.get("stocked_out")),
            "pending_approvals": pending, "executed_approvals": executed, "sales": cmp.get("totals", {}),
            "refunds_total": round(sum(r["amount"] for r in refs), 2), "kill_switch": bool(setting("kill_switch", False))}


# ---- agents, MCP servers, permissions, audit ------------------------------------------------------------
AGENTS = list(config.AGENT_PORTS)


@app.get("/api/agents")
async def agents(user: User = Depends(current_user)):
    async def one(a):
        out = {"name": a, "url": config.agent_url(a)}
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                h = await c.get(f"{config.agent_url(a)}/health")
                out["status"] = "up" if h.status_code == 200 else "down"
                out["card"] = (await c.get(f"{config.agent_url(a)}/.well-known/agent-card.json")).json()
        except Exception:
            out["status"] = "unreachable"
        return out

    return await asyncio.gather(*(one(a) for a in AGENTS))


@app.get("/api/mcp")
async def mcp_servers(user: User = Depends(current_user)):
    async def one(s):
        base = config.mcp_url(s).rsplit("/mcp", 1)[0]
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                return {**(await c.get(f"{base}/health")).json(), "name": s, "status": "up"}
        except Exception:
            return {"name": s, "status": "unreachable", "tools": []}

    return await asyncio.gather(*(one(s) for s in config.MCP_PORTS))


@app.get("/api/permissions")
async def permissions(user: User = Depends(current_user)):
    from storeops.mcp_servers.permissions import A2A_CALLERS

    return {"mcp": as_table(), "a2a": {k: sorted(v) for k, v in A2A_CALLERS.items()}}


@app.get("/api/audit")
async def audit(user: User = Depends(current_user)):
    require(user.role in ("admin", "manager"), "audit log is restricted")
    tok = mint_service_token("gateway", 60)

    async def one(s):
        base = config.mcp_url(s).rsplit("/mcp", 1)[0]
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                rows = (await c.get(f"{base}/audit", headers={"Authorization": f"Bearer {tok}"})).json()
                return [r | {"server": s} for r in rows]
        except Exception:
            return []

    rows = [r for rs in await asyncio.gather(*(one(s) for s in config.MCP_PORTS)) for r in rs]
    rows.sort(key=lambda r: -r["ts"])
    return rows[:300]


@app.get("/api/agents/{agent}/tasks")
async def agent_tasks(agent: str, user: User = Depends(current_user)):
    require(agent in AGENTS, "unknown agent")
    async with httpx.AsyncClient(timeout=3) as c:
        r = await c.get(f"{config.agent_url(agent)}/admin/tasks", headers={"Authorization": f"Bearer {mint_service_token('gateway', 60)}"})
    return mask(r.json())


# ---- system controls ----------------------------------------------------------------------------------
@app.get("/api/system")
async def system(user: User = Depends(current_user)):
    from storeops.common.llm import provider

    return {"kill_switch": bool(setting("kill_switch", False)), "llm_provider": provider(), "llm_model": config.LLM_MODEL,
            "limits": {"timeout_s": config.REQUEST_TIMEOUT_S, "max_steps": config.MAX_STEPS, "max_cost_usd": config.MAX_COST_USD},
            "stock_check_interval_min": config.STOCK_CHECK_INTERVAL_MIN}


class Toggle(BaseModel):
    enabled: bool


@app.post("/api/system/kill-switch")
async def kill_switch(body: Toggle, user: User = Depends(current_user)):
    require(user.role == "admin", "only admins can use the kill switch")
    set_setting("kill_switch", body.enabled)
    local_event("system.kill_switch", enabled=body.enabled, by=user.username)
    return {"kill_switch": body.enabled}


class Chaos(BaseModel):
    agent: str
    down: bool


@app.post("/api/system/chaos")
async def chaos(body: Chaos, user: User = Depends(current_user)):
    """Simulate an agent outage (demo scenario E)."""
    require(user.role == "admin", "admin only")
    require(body.agent in AGENTS and body.agent != "command", "unknown agent")
    async with httpx.AsyncClient(timeout=3) as c:
        r = await c.post(f"{config.agent_url(body.agent)}/admin/chaos", json={"down": body.down},
                         headers={"Authorization": f"Bearer {mint_service_token('gateway', 60)}"})
    local_event("system.chaos", agent=body.agent, down=body.down)
    return r.json()


# ---- scheduled stock check (scenario C) ----------------------------------------------------------------
async def scheduler():
    interval = config.STOCK_CHECK_INTERVAL_MIN * 60
    while True:
        await asyncio.sleep(interval)
        trace_id_var.set(new_trace_id())
        budget_var.set(Budget())
        try:
            tok = mint_user_token(User("scheduler", "staff"))
            res = await ask_agent("inventory", "Run the scheduled stock check", {"skill": "stock_check"}, tok)
            local_event("scheduler.stock_check", state=res["state"], answer=res["answer"][:200])
        except Exception as e:
            local_event("scheduler.stock_check", state="error", error=str(e))


@app.on_event("startup")
async def _start():
    if config.STOCK_CHECK_INTERVAL_MIN > 0:
        asyncio.get_event_loop().create_task(scheduler())


def main():
    logging.basicConfig(level=logging.WARNING)
    uvicorn.run(app, host=config.HOST, port=config.GATEWAY_PORT, log_level="warning")


if __name__ == "__main__":
    main()
