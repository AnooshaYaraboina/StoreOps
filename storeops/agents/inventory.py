"""Inventory agent - forecasts stock-outs and drafts purchase orders for approval."""
from __future__ import annotations

import math
import re

from storeops.common.a2a import Result

from .base import Agent, AgentContext, serve

CATEGORIES = ["headphones", "speakers", "chargers", "cables", "wearables", "peripherals"]

SYSTEM = """You are the Inventory agent of an electronics store. Given stock facts, write a short
(max 4 sentences) operational summary. Only use the numbers provided."""


def po_qty(r: dict) -> int:
    need = r["daily_velocity"] * (r["lead_time_days"] + 30) - r["on_hand"]
    return max(10, int(math.ceil(need / 10.0) * 10))


class InventoryAgent(Agent):
    name = "inventory"
    description = "Forecasts stock-outs, explains stock problems and drafts purchase orders (human approval required)."
    skills = [
        {"id": "stock_check", "name": "Scheduled stock check",
         "description": "Find SKUs at risk of stock-out and draft purchase orders for approval.",
         "tags": ["inventory", "reorder", "purchase-order"], "examples": ["Run the stock check", "What should we reorder?"]},
        {"id": "stock_status", "name": "Stock status for a category",
         "description": "Report stock-outs and days of cover for a category or SKU.",
         "tags": ["inventory", "stock"], "examples": ["Are headphones in stock?", "Stock status for chargers"]},
    ]

    async def run(self, ctx: AgentContext) -> Result:
        skill = ctx.data.get("skill") or ("stock_check" if re.search(r"reorder|stock check|purchase order|restock", ctx.text, re.I) else "stock_status")
        if skill == "stock_check":
            return await self.stock_check(ctx)
        return await self.stock_status(ctx)

    async def stock_status(self, ctx: AgentContext) -> Result:
        cat = ctx.data.get("category") or next((c for c in CATEGORIES if c.rstrip("s") in ctx.text.lower()), None)
        rows = await ctx.tool("inventory", "list_stock", {"category": cat} if cat else {})
        products = {p["sku"]: p["name"] for p in await ctx.tool("catalog", "list_products", {"category": cat} if cat else {})}
        out = [r for r in rows if r["stocked_out"]]
        low = [r for r in rows if r["below_reorder_point"] and not r["stocked_out"]]
        findings = [
            f"{r['sku']} ({products.get(r['sku'], r['sku'])}) is OUT OF STOCK" + (f" since {r['last_stockout']}" if r.get("last_stockout") else "")
            for r in out
        ] + [f"{r['sku']} ({products.get(r['sku'], r['sku'])}) is low: {r['on_hand']} units, {r['days_of_cover']} days of cover" for r in low]
        text = (f"Stock status{' for ' + cat if cat else ''}: " + ("; ".join(findings) if findings else "all SKUs healthy") + ".")
        return Result("completed", text, {
            "category": cat, "findings": findings,
            "stocked_out": [r["sku"] for r in out], "low_stock": [r["sku"] for r in low],
            "stock": [{k: r[k] for k in ("sku", "on_hand", "reorder_point", "days_of_cover", "daily_velocity")} for r in rows],
        })

    async def stock_check(self, ctx: AgentContext) -> Result:
        at_risk = await ctx.tool("inventory", "forecast_stockouts", {"horizon_days": 21})
        open_pos = {p["sku"] for p in await ctx.tool("inventory", "list_purchase_orders", {"status": "placed"})}
        products = {p["sku"]: p for p in await ctx.tool("catalog", "list_products", {})}
        candidates = [r for r in at_risk if r["sku"] not in open_pos]
        if not candidates:
            return Result("completed", "Stock check complete: nothing needs reordering.", {"purchase_orders": []})

        actions, lines, by_supplier = [], [], {}
        for r in candidates:
            qty = po_qty(r)
            cost = round(qty * r["unit_cost"], 2)
            name = products.get(r["sku"], {}).get("name", r["sku"])
            actions.append({"server": "inventory", "tool": "create_purchase_order",
                            "label": f"PO {qty} x {r['sku']} from {r['supplier']} (${cost:,.2f})",
                            "args": {"sku": r["sku"], "qty": qty, "supplier": r["supplier"]}})
            lines.append({"sku": r["sku"], "name": name, "qty": qty, "cost": cost, "on_hand": r["on_hand"],
                          "days_of_cover": r["days_of_cover"], "stockout_date": r.get("stockout_date"), "supplier": r["supplier"]})
            by_supplier.setdefault((r["supplier"], r["supplier_email"]), []).append(f"- {qty} x {r['sku']} {name}")
        for (sup, email), items in by_supplier.items():
            actions.append({"server": "notify", "tool": "send_email", "label": f"Email PO to {sup}",
                            "args": {"to": email, "subject": "Purchase order from StoreOps",
                                     "body": f"Hello {sup},\n\nPlease supply:\n" + "\n".join(items) + "\n\nThank you,\nStoreOps Purchasing",
                                     "kind": "supplier"}})
        total = round(sum(l["cost"] for l in lines), 2)
        facts = "\n".join(f"{l['sku']}: on hand {l['on_hand']}, {l['days_of_cover']} days cover, order {l['qty']} (${l['cost']})" for l in lines)
        summary = await ctx.llm.complete(
            system=SYSTEM, prompt=f"At-risk SKUs and proposed purchase orders:\n{facts}\nTotal ${total}",
            mock=lambda: f"{len(lines)} SKUs will stock out within their lead time. Proposed {len(lines)} purchase orders "
                         f"totalling ${total:,.2f}. Most urgent: {lines[0]['sku']} ({lines[0]['days_of_cover']} days of cover).",
            purpose="inventory.summary",
        )
        return await ctx.request_approval(
            title=f"{len(lines)} purchase orders (${total:,.2f})", summary=summary, actions=actions,
            risk="high" if total > 20000 else "medium", details={"purchase_orders": lines, "total_cost": total},
            reply_text=summary + " Waiting for approval.",
        )

    async def on_approved(self, ctx: AgentContext, results: list[dict]) -> Result:
        pos = [r for r in results if r["label"].startswith("PO")]
        return Result("completed", f"Placed {len(pos)} purchase orders and emailed suppliers.", {"results": results})


if __name__ == "__main__":
    serve(InventoryAgent())
