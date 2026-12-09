"""Insights agent - safe read-only analytics and anomaly explanations."""
from __future__ import annotations

import re

from storeops.common.a2a import Result
from storeops.common.mcp_client import ToolError

from .base import Agent, AgentContext, serve

CATEGORIES = ["headphones", "speakers", "chargers", "cables", "wearables", "peripherals"]

SQL_SYSTEM = """You write ONE SQLite SELECT query to answer an analytics question.
Tables: daily_sales(day TEXT 'YYYY-MM-DD', sku, category, units, revenue, sessions, conversion),
marketing_spend(day, category, channel, spend). Use date('now', '-N day') for date filters.
Return JSON {"sql": "..."} only. Never modify data."""

EXPLAIN_SYSTEM = """You are the Insights analyst. Explain the sales change using ONLY the metrics given.
Name the biggest drivers with numbers. Max 5 sentences. Do not speculate about stock or reviews -
other agents cover those."""


class InsightsAgent(Agent):
    name = "insights"
    description = "Runs safe read-only analytics queries and explains sales anomalies."
    skills = [
        {"id": "explain_sales_change", "name": "Explain a sales change",
         "description": "Compare periods by SKU, traffic, conversion and marketing spend to explain a change.",
         "tags": ["analytics", "anomaly", "sales"], "examples": ["Why did headphone sales drop?", "How are chargers trending?"]},
        {"id": "run_analytics", "name": "Ad-hoc analytics",
         "description": "Answer an analytics question with a validated read-only SQL query.",
         "tags": ["analytics", "sql"], "examples": ["Top 5 SKUs by revenue last 30 days"]},
    ]

    async def run(self, ctx: AgentContext) -> Result:
        skill = ctx.data.get("skill") or ("explain_sales_change" if re.search(r"why|drop|declin|fell|change|trend|spike|down|up\b", ctx.text, re.I) else "run_analytics")
        if skill == "run_analytics":
            return await self.adhoc(ctx)
        return await self.explain(ctx)

    async def explain(self, ctx: AgentContext) -> Result:
        cat = ctx.data.get("category") or next((c for c in CATEGORIES if c.rstrip("s") in ctx.text.lower()), None)
        days = int(ctx.data.get("days", 14))
        cmp = await ctx.tool("analytics", "compare_periods", {"category": cat, "days": days} if cat else {"days": days})
        spend = await ctx.tool("analytics", "marketing_spend", {"category": cat, "days": days} if cat else {"days": days})
        tot = cmp["totals"]
        movers = sorted(cmp["by_sku"], key=lambda r: (r["units_now"] - r["units_before"]))[:3]
        chan = {}
        for r in spend:
            chan.setdefault(r["channel"], {})[r["period"]] = r["spend"]
        spend_changes = {
            ch: round((v.get("now", 0) - v.get("before", 0)) / (v.get("before") or 1) * 100, 1) for ch, v in chan.items()
        }
        findings = [f"{cat or 'Total'} units {tot['units_change_pct']:+.1f}% and revenue {tot['revenue_change_pct']:+.1f}% "
                    f"(last {days} days vs prior {days})"]
        for m in movers:
            if m["units_change_pct"] is not None and m["units_change_pct"] < -5:
                findings.append(
                    f"{m['sku']}: units {m['units_before']}->{m['units_now']} ({m['units_change_pct']:+.1f}%), "
                    f"sessions {m['sessions_change_pct']:+.1f}%, conversion {m['conversion_before']:.1%}->{m['conversion_now']:.1%}"
                )
        for ch, pct in spend_changes.items():
            if abs(pct) >= 20:
                findings.append(f"{ch} spend {pct:+.1f}%")
        text = await ctx.llm.complete(
            system=EXPLAIN_SYSTEM, prompt="Metrics:\n" + "\n".join(findings),
            mock=lambda: " ".join(f + "." for f in findings), purpose="insights.explain",
        )
        return Result("completed", text, {"category": cat, "findings": findings, "totals": tot,
                                          "top_decliners": movers, "spend_change_pct": spend_changes})

    async def adhoc(self, ctx: AgentContext) -> Result:
        q = ctx.data.get("question") or ctx.text
        out = await ctx.llm.complete(
            system=SQL_SYSTEM, prompt=q, schema={"type": "object", "properties": {"sql": {"type": "string"}}},
            mock=lambda: {"sql": mock_sql(q)}, purpose="insights.sql",
        )
        try:
            rows = await ctx.tool("analytics", "run_query", {"sql": out["sql"]})
        except ToolError as e:
            return Result("completed", f"That query was rejected by the analytics guard: {e}", {"sql": out["sql"], "rejected": True})
        preview = "\n".join(str(r) for r in rows[:10])
        return Result("completed", f"Query returned {len(rows)} rows.\n{preview}", {"sql": out["sql"], "rows": rows[:50]})


def mock_sql(q: str) -> str:
    n = int((re.search(r"(\d+)\s*day", q) or [None, 30])[1])
    top = int((re.search(r"top\s*(\d+)", q, re.I) or [None, 5])[1])
    metric = "units" if "unit" in q.lower() else "revenue"
    return (f"SELECT sku, category, SUM({metric}) AS total_{metric} FROM daily_sales WHERE day > date('now','-{n} day') "
            f"GROUP BY sku, category ORDER BY total_{metric} DESC LIMIT {top}")


if __name__ == "__main__":
    serve(InsightsAgent())
