"""StoreOps native agent runtime used by the specialist agents.

An agent implements `run(ctx)` and optionally `on_approved(ctx, results)`. The runtime gives it:
* `ctx.tool(server, tool, args)`  - MCP read call as this agent's own identity
* `ctx.ask(agent, text, data)`    - A2A delegation to another agent
* `ctx.request_approval(...)`     - park the task as input-required until a human decides
Writes are only ever executed by the runtime after approval, with the approval token attached
by code - the LLM never sees or handles tokens.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx
import uvicorn

from storeops.common import a2a, config, mcp_client
from storeops.common.a2a import Incoming, Result
from storeops.common.auth import mint_service_token
from storeops.common.limits import current_budget
from storeops.common.llm import get_llm
from storeops.common.tracing import current_trace_id, emit_event, set_service, span
from storeops.mcp_servers.permissions import A2A_CALLERS

log = logging.getLogger("storeops.agent")


def make_card(name: str, description: str, skills: list[dict], framework: str = "storeops-native") -> dict:
    return {
        "protocolVersion": a2a.PROTOCOL_VERSION,
        "name": f"{name.capitalize()} Agent",
        "description": description,
        "url": config.agent_url(name),
        "version": "1.0.0",
        "preferredTransport": "JSONRPC",
        "capabilities": {"streaming": False, "pushNotifications": False, "stateTransitionHistory": True},
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "securitySchemes": {"serviceToken": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}},
        "security": [{"serviceToken": []}],
        "skills": skills,
        "metadata": {"framework": framework},
    }


class AgentContext:
    def __init__(self, agent: "Agent", inc: Incoming):
        self.agent = agent
        self.inc = inc
        self.task = inc.task
        self.text = inc.text
        self.data = inc.data
        self.llm = get_llm()
        self.notes: list[str] = []

    # ---- MCP ---------------------------------------------------------------------------
    async def tool(self, server: str, tool: str, args: dict | None = None) -> Any:
        emit_event("tool.call", agent=self.agent.name, server=server, tool=tool)
        return await mcp_client.call_tool(server, tool, args or {}, user_token=self.inc.user_token)

    # ---- A2A ---------------------------------------------------------------------------
    async def ask(self, agent: str, text: str | None = None, data: dict | None = None) -> dict:
        emit_event("a2a.delegate", source=self.agent.name, target=agent)
        task = await a2a.send_message(
            agent, text, data, user_token=self.inc.user_token, budget=current_budget(),
            context_id=self.task["contextId"],
        )
        t, d = a2a.task_result(task)
        return {"state": task["status"]["state"], "text": t, "data": d, "task_id": task["id"]}

    # ---- approvals ---------------------------------------------------------------------
    async def request_approval(
        self, *, title: str, summary: str, actions: list[dict], risk: str = "medium", details: dict | None = None,
        reply_text: str = "",
    ) -> Result:
        """actions: [{"server","tool","args","label"}]. Returns an input-required Result."""
        payload = {
            "agent": self.agent.name, "task_id": self.task["id"], "context_id": self.task["contextId"],
            "title": title, "summary": summary, "actions": actions, "risk": risk, "details": details or {},
            "trace_id": current_trace_id(), "requested_for": self.inc.user.username if self.inc.user else None,
        }
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(
                f"{config.GATEWAY_URL}/internal/approvals", json=payload,
                headers={"Authorization": f"Bearer {mint_service_token(self.agent.name, 60)}"},
            )
            r.raise_for_status()
            approval = r.json()
        self.task["metadata"]["pending_actions"] = actions
        self.task["metadata"]["approval_id"] = approval["id"]
        emit_event("approval.requested", agent=self.agent.name, approval_id=approval["id"], title=title)
        return Result(
            "input-required",
            reply_text or f"Waiting for human approval: {title}",
            {"approval_id": approval["id"], "approval_status": "pending", "proposed_actions": [a.get("label", a["tool"]) for a in actions], **(details or {})},
        )


class Agent:
    name = "agent"
    description = ""
    skills: list[dict] = []
    framework = "storeops-native"

    def card(self) -> dict:
        return make_card(self.name, self.description, self.skills, self.framework)

    async def run(self, ctx: AgentContext) -> Result:  # pragma: no cover - abstract
        raise NotImplementedError

    async def on_approved(self, ctx: AgentContext, results: list[dict]) -> Result:
        done = [r for r in results if r["ok"]]
        return Result("completed", f"Executed {len(done)}/{len(results)} approved action(s).", {"results": results})

    # ---- runtime -------------------------------------------------------------------------
    async def handle(self, inc: Incoming) -> Result:
        ctx = AgentContext(self, inc)
        if inc.resumed:
            return await self._resume(ctx)
        return await self.run(ctx)

    async def _resume(self, ctx: AgentContext) -> Result:
        if ctx.inc.caller != "gateway":  # only the Approvals center may resume a parked write
            return Result("input-required", "Only the Approvals center can resume this task.", {"error": "forbidden"})
        decision = ctx.data.get("approval") or {}
        pending = ctx.task["metadata"].get("pending_actions") or []
        if decision.get("id") != ctx.task["metadata"].get("approval_id"):
            return Result("input-required", "Approval does not match this task.", {"error": "approval_mismatch"})
        if decision.get("decision") != "approved":
            return Result("rejected", f"Rejected by {decision.get('approver')}: {decision.get('note') or 'no reason given'}", {"approval_id": decision.get("id")})
        tokens = decision.get("tokens") or []
        results = []
        for i, act in enumerate(pending):
            async with span(f"agent.{self.name}.execute", tool=act["tool"]):
                try:
                    out = await mcp_client.call_tool(
                        act["server"], act["tool"], act["args"], approval_token=tokens[i] if i < len(tokens) else None,
                        user_token=ctx.inc.user_token,
                    )
                    results.append({"label": act.get("label", act["tool"]), "ok": True, "result": out})
                    emit_event("action.executed", agent=self.name, tool=act["tool"], ok=True)
                except mcp_client.ToolError as e:
                    results.append({"label": act.get("label", act["tool"]), "ok": False, "error": str(e)})
                    emit_event("action.executed", agent=self.name, tool=act["tool"], ok=False, error=str(e))
                    break  # stop the chain - never e.g. email a refund confirmation if the refund failed
        if not all(r["ok"] for r in results):
            return Result("failed", "An approved action failed; remaining actions were not executed.", {"results": results})
        return await self.on_approved(ctx, results)


def serve(agent: Agent) -> None:
    set_service(agent.name)
    logging.basicConfig(level=logging.WARNING)
    app = a2a.build_a2a_app(agent.card(), agent.handle, A2A_CALLERS[agent.name])
    uvicorn.run(app, host=config.HOST, port=config.AGENT_PORTS[agent.name], log_level="warning")
