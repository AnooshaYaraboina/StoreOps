"""Command agent - the orchestrator, built with LangGraph (a different framework from the specialists).

Graph:  plan  ->  delegate (parallel A2A, retry once)  ->  merge  ->  END
It discovers specialists from their A2A Agent Cards, plans, delegates, merges. It does no
business work itself and has no MCP access.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TypedDict

import uvicorn
from langgraph.graph import END, START, StateGraph
from sqlalchemy import create_engine, text

from storeops.common import a2a, config
from storeops.common.a2a import Incoming, Result
from storeops.common.limits import current_budget
from storeops.common.llm import get_llm
from storeops.common.tracing import emit_event, set_service, span
from storeops.mcp_servers.permissions import A2A_CALLERS

from .base import make_card

log = logging.getLogger("storeops.command")

SPECIALISTS = ["knowledge", "support", "inventory", "insights", "marketing"]
CATEGORIES = ["headphones", "speakers", "chargers", "cables", "wearables", "peripherals"]
LABEL = {"insights": "Sales analytics", "inventory": "Stock", "marketing": "Customer reviews", "support": "Support",
         "knowledge": "Policy"}


class State(TypedDict, total=False):
    query: str
    data: dict
    history: list[dict]
    user_token: str | None
    context_id: str
    plan: list[dict]
    reason: str
    results: list[dict]
    answer: str


# ----------------------------------------------------------------------------------------------
# routing
# ----------------------------------------------------------------------------------------------
def keyword_route(q: str, data: dict) -> tuple[list[dict], str]:
    """Deterministic router used offline and as a fallback when the LLM's plan is invalid."""
    t = q.lower()
    cat = next((c for c in CATEGORIES if c.rstrip("s") in t), None)
    hint = data.get("skill")
    hint_map = {"process_ticket": "support", "stock_check": "inventory", "stock_status": "inventory",
                "review_themes": "marketing", "draft_description": "marketing", "draft_campaign": "marketing",
                "explain_sales_change": "insights", "run_analytics": "insights", "answer_policy_question": "knowledge"}
    if hint in hint_map:
        return [{"agent": hint_map[hint], "text": q, "data": data}], f"explicit skill {hint}"
    asks_cause = re.search(r"\b(why|explain|what caused|reason|root cause)\b", t)
    change = re.search(r"\b(drop|declin|fell|fall|down|decreas|dip|slump|change|spike|surge|jump|increase)", t)
    if (asks_cause and change) or re.search(r"\b(drop|decline|dip|slump)\b.*\b(sales|revenue)", t):
        d = {"category": cat} if cat else {}
        return [
            {"agent": "insights", "text": q, "data": {"skill": "explain_sales_change", **d}},
            {"agent": "inventory", "text": q, "data": {"skill": "stock_status", **d}},
            {"agent": "marketing", "text": q, "data": {"skill": "review_themes", **d}},
        ], "sales-change investigation needs analytics, stock and review signals"
    if re.search(r"\bT-\d{4}\b", q, re.I) or re.search(r"\bticket", t):
        return [{"agent": "support", "text": q, "data": data}], "support ticket"
    if re.search(r"\bpolic|warranty|who (must|can|should) approve|how long|window|can i\b|do you\b|does the\b|is it\b|manual|return|shipping cost|deliver.*take|swim|waterproof|compatib|brand voice|privacy", t) \
       and not re.search(r"\bO-\d{4}\b", q):
        return [{"agent": "knowledge", "text": q, "data": {}}], "policy / product knowledge"
    if re.search(r"review|complain|sentiment|product description|campaign|newsletter|promo|marketing|copy for", t) \
       and not re.search(r"\bO-\d{4}\b", q):
        return [{"agent": "marketing", "text": q, "data": data}], "marketing / reviews"
    if re.search(r"\bO-\d{4}\b", q) or re.search(r"\brefund|order status|where is my order|open tickets", t):
        return [{"agent": "support", "text": q, "data": data}], "order / refund handling"
    if re.search(r"reorder|stock check|purchase order|restock|replenish", t):
        return [{"agent": "inventory", "text": q, "data": {"skill": "stock_check"}}], "replenishment"
    if re.search(r"\bstock|inventory|out of stock|days of cover|on hand", t):
        return [{"agent": "inventory", "text": q, "data": {"skill": "stock_status", **({"category": cat} if cat else {})}}], "stock status"
    if re.search(r"review|complain|sentiment|description|campaign|newsletter|promo|marketing|copy", t):
        return [{"agent": "marketing", "text": q, "data": data}], "marketing / reviews"
    if re.search(r"sales|revenue|units|top \d|analytics|conversion|traffic|trend|best.?sell|kpi", t):
        return [{"agent": "insights", "text": q, "data": data}], "analytics"
    return [{"agent": "knowledge", "text": q, "data": {}}], "default: knowledge base"


ROUTER_SYSTEM = """You are the Command agent (orchestrator) for an online electronics store.
Pick which specialist agent(s) should handle the request, using their Agent Cards below. Use several
agents in parallel only when the question genuinely needs several perspectives (e.g. explaining a
sales change needs insights + inventory + marketing). Never do the work yourself.
For each chosen agent give a short instruction. Valid skills per agent are listed in its card."""

ROUTER_SCHEMA = {
    "type": "object",
    "properties": {
        "route": {"type": "array", "items": {"type": "object", "properties": {
            "agent": {"type": "string", "enum": SPECIALISTS}, "instruction": {"type": "string"},
            "skill": {"type": "string"}, "category": {"type": "string"}}}},
        "reason": {"type": "string"},
    },
}

MERGE_SYSTEM = """You are the Command agent. Merge the specialists' findings into one answer for a store
manager: a 1-2 sentence headline answer, then the key drivers as bullets with numbers, then
recommended next steps. Use only the findings provided. If a specialist was unavailable, say so
plainly (e.g. "stock data unavailable")."""


class CommandAgent:
    name = "command"
    framework = "langgraph"

    def __init__(self):
        self.llm = get_llm()
        self.cards: dict[str, dict] = {}
        self.mem = create_engine(config.database_url("agent_command"))
        with self.mem.begin() as c:
            c.execute(text("CREATE TABLE IF NOT EXISTS memory (context_id VARCHAR(64), role VARCHAR(16), body TEXT, ts FLOAT)"))
        g = StateGraph(State)
        g.add_node("plan", self.plan)
        g.add_node("delegate", self.delegate)
        g.add_node("merge", self.merge)
        g.add_edge(START, "plan")
        g.add_edge("plan", "delegate")
        g.add_edge("delegate", "merge")
        g.add_edge("merge", END)
        self.graph = g.compile()

    def card(self) -> dict:
        return make_card(
            "command",
            "Orchestrator: plans, delegates to specialist agents over A2A, merges their answers. Does no business work itself.",
            [{"id": "orchestrate", "name": "Ask the store", "description": "Any store-operations question or task.",
              "tags": ["orchestration", "routing"], "examples": ["Why did headphone sales drop?", "Process ticket T-1001"]}],
            framework=self.framework,
        )

    # ---- memory (Command's own DB) -----------------------------------------------------------
    def remember(self, context_id: str, role: str, body: str) -> None:
        with self.mem.begin() as c:
            c.execute(text("INSERT INTO memory VALUES (:c,:r,:b,:t)"), {"c": context_id, "r": role, "b": body[:4000], "t": time.time()})

    def recall(self, context_id: str, n: int = 6) -> list[dict]:
        with self.mem.begin() as c:
            rows = c.execute(text("SELECT role, body FROM memory WHERE context_id=:c ORDER BY ts DESC LIMIT :n"), {"c": context_id, "n": n}).all()
        return [{"role": r[0], "text": r[1]} for r in reversed(rows)]

    async def discover(self) -> None:
        for a in SPECIALISTS:
            if a not in self.cards:
                try:
                    self.cards[a] = await a2a.get_card(a)
                except Exception:
                    pass

    # ---- graph nodes ----------------------------------------------------------------------------
    async def plan(self, s: State) -> State:
        async with span("command.plan"):
            q = s["query"]
            routing_q = q
            if s.get("history") and len(q.split()) < 8 and re.search(r"\b(it|that|those|them|this|same)\b", q.lower()):
                last_user = next((h["text"] for h in reversed(s["history"]) if h["role"] == "user"), "")
                routing_q = f"{last_user} {q}"  # resolve follow-ups using conversation memory
            fallback, why = keyword_route(routing_q, s.get("data") or {})
            if (s.get("data") or {}).get("skill") or self.llm.provider == "mock":
                return {"plan": fallback, "reason": why}
            await self.discover()
            cards = "\n".join(
                f"- {a}: {c['description']} Skills: " + "; ".join(f"{k['id']} ({k['description']})" for k in c.get("skills", []))
                for a, c in self.cards.items()
            )
            hist = "\n".join(f"{h['role']}: {h['text'][:300]}" for h in s.get("history") or [])
            try:
                out = await self.llm.complete(system=ROUTER_SYSTEM, prompt=f"Agent cards:\n{cards}\n\nConversation so far:\n{hist}\n\nRequest: {q}",
                                              schema=ROUTER_SCHEMA, purpose="command.route")
                plan = []
                for r in out.get("route", [])[:4]:
                    if r["agent"] in SPECIALISTS:
                        d = {k: r[k] for k in ("skill", "category") if r.get(k)}
                        plan.append({"agent": r["agent"], "text": q if len(out["route"]) > 1 else (r.get("instruction") or q) + f"\n\nOriginal request: {q}", "data": d})
                if plan:
                    return {"plan": plan, "reason": out.get("reason", "")}
            except Exception as e:
                log.warning("LLM routing failed, using keyword router: %s", e)
            return {"plan": fallback, "reason": why + " (fallback)"}

    async def delegate(self, s: State) -> State:
        budget = current_budget()
        emit_event("command.plan", route=[p["agent"] for p in s["plan"]], reason=s.get("reason"))

        async def one(step: dict) -> dict:
            last_err = ""
            for attempt in range(2):  # retry once, then degrade gracefully (scenario E)
                try:
                    task = await a2a.send_message(step["agent"], step["text"], step.get("data") or {}, user_token=s.get("user_token"),
                                                  context_id=s.get("context_id"), budget=budget)
                    t, d = a2a.task_result(task)
                    return {"agent": step["agent"], "ok": task["status"]["state"] not in ("failed",), "state": task["status"]["state"],
                            "text": t, "data": d, "task_id": task["id"], "attempts": attempt + 1}
                except (a2a.AgentUnavailable, a2a.RpcError) as e:
                    last_err = str(e)
                    emit_event("a2a.retry", agent=step["agent"], attempt=attempt + 1, error=last_err)
                    if attempt == 0:
                        await asyncio.sleep(0.3)
            return {"agent": step["agent"], "ok": False, "state": "unavailable", "text": "", "data": {}, "error": last_err, "attempts": 2}

        async with span("command.delegate", agents=",".join(p["agent"] for p in s["plan"])):
            results = await asyncio.gather(*(one(p) for p in s["plan"]))
        return {"results": list(results)}

    async def merge(self, s: State) -> State:
        res = s["results"]
        missing = [r["agent"] for r in res if not r["ok"]]
        if len(res) == 1 and res[0]["ok"]:
            return {"answer": res[0]["text"]}
        if len(res) == 1:
            return {"answer": f"{LABEL[res[0]['agent']]} data unavailable: the {res[0]['agent']} agent did not respond. Please try again shortly."}
        findings = "\n\n".join(
            f"## {LABEL[r['agent']]} ({r['agent']} agent)\n" + (r["text"] if r["ok"] else "UNAVAILABLE") for r in res
        )
        async with span("command.merge", missing=",".join(missing)):
            answer = await self.llm.complete(
                system=MERGE_SYSTEM, prompt=f"Question: {s['query']}\n\nFindings:\n{findings}",
                mock=lambda: mock_merge(s["query"], res), purpose="command.merge",
            )
        for m in missing:
            note = f"{LABEL[m].lower()} data unavailable"
            if note not in answer.lower():
                answer += f"\n\nNote: {note} ({m} agent did not respond after a retry)."
        return {"answer": answer}

    # ---- A2A entry point ---------------------------------------------------------------------------
    async def handle(self, inc: Incoming) -> Result:
        ctx_id = inc.task["contextId"]
        history = self.recall(ctx_id)
        self.remember(ctx_id, "user", inc.text)
        final = await self.graph.ainvoke({
            "query": inc.text, "data": inc.data, "history": history, "user_token": inc.user_token, "context_id": ctx_id,
        })
        self.remember(ctx_id, "assistant", final["answer"])
        delegations = [{k: r.get(k) for k in ("agent", "state", "task_id", "attempts", "error")} | {"approval_id": r["data"].get("approval_id")} for r in final["results"]]
        pending = [d["approval_id"] for d in delegations if d.get("approval_id")]
        return Result("completed", final["answer"], {
            "route": [p["agent"] for p in final["plan"]], "reason": final.get("reason"), "delegations": delegations,
            "pending_approvals": pending, "missing": [r["agent"] for r in final["results"] if not r["ok"]],
            "specialist_data": {r["agent"]: r["data"] for r in final["results"]},
        })


def mock_merge(query: str, res: list[dict]) -> str:
    ok = [r for r in res if r["ok"]]
    drivers = []
    for r in ok:
        f = r["data"].get("findings") or [r["text"]]
        drivers += [f"- **{LABEL[r['agent']]}:** {x}" for x in f[:3]]
    head = "Here is what the specialist agents found"
    if re.search(r"\bwhy\b", query.lower()):
        causes = []
        d = {r["agent"]: r["data"] for r in ok}
        if d.get("inventory", {}).get("stocked_out"):
            causes.append(f"a stock-out of {', '.join(d['inventory']['stocked_out'])}")
        if d.get("marketing", {}).get("rating_drops") or d.get("marketing", {}).get("themes"):
            causes.append("a wave of negative reviews")
        if any("spend" in x for x in d.get("insights", {}).get("findings", [])):
            causes.append("lower paid marketing spend")
        if causes:
            head = "The drop has several causes: " + ", ".join(causes[:-1]) + (" and " if len(causes) > 1 else "") + causes[-1]
    steps = []
    if any(r["agent"] == "inventory" and r["data"].get("stocked_out") for r in ok):
        steps.append("- Run the stock check and approve a purchase order for the out-of-stock SKUs.")
    if any(r["agent"] == "marketing" and r["data"].get("themes") for r in ok):
        steps.append("- Ask support to point affected customers to the firmware fix; pause promotion of the affected SKU.")
    if any(r["agent"] == "insights" for r in ok):
        steps.append("- Review the paid social budget cut for this category.")
    out = head + ".\n\n**Key drivers**\n" + "\n".join(drivers)
    if steps:
        out += "\n\n**Next steps**\n" + "\n".join(steps)
    return out


def main() -> None:
    set_service("command")
    logging.basicConfig(level=logging.WARNING)
    agent = CommandAgent()
    app = a2a.build_a2a_app(agent.card(), agent.handle, A2A_CALLERS["command"])
    uvicorn.run(app, host=config.HOST, port=config.AGENT_PORTS["command"], log_level="warning")


if __name__ == "__main__":
    main()
