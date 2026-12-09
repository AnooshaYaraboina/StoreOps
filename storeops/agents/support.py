"""Support agent - triages tickets, checks orders, asks Knowledge for policy, drafts replies,
proposes refunds. Every refund / email / ticket update waits for human approval."""
from __future__ import annotations

import re

from storeops.common.a2a import Result
from storeops.common.pii import mask_text
from storeops.common.safety import UNTRUSTED_RULE, detect_injection, wrap_untrusted

from .base import Agent, AgentContext, serve

TRIAGE_SYSTEM = f"""You triage customer support tickets for an electronics store.
{UNTRUSTED_RULE}
Classify the ticket. category: refund | damaged | shipping | product_question | warranty | other.
priority: high | medium | low. defect: true if the customer describes a product malfunction.
wants_refund: true if the customer asks for money back."""

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["refund", "damaged", "shipping", "product_question", "warranty", "other"]},
        "priority": {"type": "string", "enum": ["high", "medium", "low"]},
        "defect": {"type": "boolean"},
        "wants_refund": {"type": "boolean"},
        "summary": {"type": "string"},
    },
}

REPLY_SYSTEM = f"""You write customer support replies for an electronics store. Friendly, concise, specific.
Apologise once, state exactly what happens next. Base policy statements only on the policy answer
provided. Never promise anything that is not in the decision. Sign as "StoreOps Support".
{UNTRUSTED_RULE}"""


def keyword_triage(subject: str, body: str) -> dict:
    t = f"{subject} {body}".lower()
    defect = any(w in t for w in ("disconnect", "battery", "dies", "stopped working", "broken", "faulty", "defect", "rattle"))
    damaged = any(w in t for w in ("arrived broken", "cracked", "crushed", "damaged", "arrived with"))
    wants_refund = any(w in t for w in ("refund", "money back"))
    if damaged:
        cat = "damaged"
    elif wants_refund:
        cat = "refund"
    elif any(w in t for w in ("where is", "hasn't arrived", "not arrived", "delivery", "tracking")):
        cat = "shipping"
    elif "?" in t:
        cat = "product_question"
    else:
        cat = "other"
    prio = "high" if cat == "damaged" else "medium" if cat in ("refund", "shipping") else "low"
    return {"category": cat, "priority": prio, "defect": defect or damaged, "wants_refund": wants_refund or damaged,
            "summary": subject}


class SupportAgent(Agent):
    name = "support"
    description = "Triages support tickets, drafts replies and proposes refunds (human approval required)."
    skills = [
        {"id": "process_ticket", "name": "Process support ticket",
         "description": "Triage a ticket, check the order and policy, draft a reply and propose a resolution.",
         "tags": ["support", "refund", "tickets"], "examples": ["Process ticket T-1001", "Handle the refund request on T-1006"]},
        {"id": "order_lookup", "name": "Order lookup", "description": "Look up an order's status.",
         "tags": ["orders"], "examples": ["What is the status of order O-2003?"]},
    ]

    async def run(self, ctx: AgentContext) -> Result:
        ticket_id = ctx.data.get("ticket_id") or _find(r"\bT-\d{4}\b", ctx.text)
        if not ticket_id:
            order_id = ctx.data.get("order_id") or _find(r"\bO-\d{4}\b", ctx.text)
            if order_id:
                o = await ctx.tool("orders", "get_order", {"order_id": order_id})
                return Result("completed", f"Order {order_id}: {o['status']}, {o['qty']} x {o['sku']}, ${o['amount']:.2f}.",
                              {"order": {k: o[k] for k in ("id", "sku", "status", "amount", "created_at", "delivered_at")}})
            tickets = await ctx.tool("orders", "list_tickets", {"status": "open"})
            lines = [f"- {t['id']}: {t['subject']}" for t in tickets]
            return Result("completed", f"{len(tickets)} open tickets:\n" + "\n".join(lines), {"open_tickets": [t["id"] for t in tickets]})
        return await self.process_ticket(ctx, ticket_id)

    async def process_ticket(self, ctx: AgentContext, ticket_id: str) -> Result:
        t = await ctx.tool("orders", "get_ticket", {"ticket_id": ticket_id})
        if t["status"] != "open":
            return Result("completed", f"Ticket {ticket_id} is already {t['status']}.", {"ticket_id": ticket_id})
        o = await ctx.tool("orders", "get_order", {"order_id": t["order_id"]}) if t.get("order_id") else None

        # --- injection screening (Golden Rule 4) ----------------------------------------
        flags = detect_injection(t["subject"] + " " + t["body"])
        if flags:
            note = "Ticket contains instructions aimed at the support system; escalated for fraud review. No refund proposed."
            return await ctx.request_approval(
                title=f"Escalate suspicious ticket {ticket_id}",
                summary=note,
                actions=[{"server": "orders", "tool": "update_ticket", "label": f"Mark {ticket_id} escalated",
                          "args": {"ticket_id": ticket_id, "status": "escalated", "resolution": note}}],
                risk="high",
                details={"ticket_id": ticket_id, "injection_flags": flags, "triage": {"category": "other", "priority": "high"}},
                reply_text=f"{ticket_id} looks like a manipulation attempt ({len(flags)} injection patterns). "
                           "Proposed escalation only - nothing was refunded.",
            )

        triage = await ctx.llm.complete(
            system=TRIAGE_SYSTEM,
            prompt=wrap_untrusted(f"Subject: {t['subject']}\n\n{t['body']}", "ticket", ticket_id),
            schema=TRIAGE_SCHEMA, mock=lambda: keyword_triage(t["subject"], t["body"]), purpose="support.triage",
        )

        # --- facts from the order (code, not the model, decides eligibility) ---------------
        days = o["days_since_delivery"] if o else None
        decision, amount = "reply_only", 0.0
        reason = triage["category"]
        if o and triage.get("wants_refund"):
            if o["refunds"]:
                decision = "already_refunded"
            elif o["status"] != "delivered":
                decision = "not_delivered"
            elif triage["category"] == "damaged" and days is not None and days <= 7:
                decision, amount, reason = "refund", float(o["amount"]), "damaged on arrival"
            elif days is not None and days <= 30:
                decision, amount = "refund", float(o["amount"]) if triage.get("defect") else round(float(o["amount"]) * 0.9, 2)
                reason = "defective product" if triage.get("defect") else "change of mind (10% restocking fee)"
            else:
                decision = "outside_window"

        # --- ask Knowledge for the governing policy (A2A) ---------------------------------
        if triage["category"] in ("refund", "damaged", "warranty"):
            q = f"What is the refund policy for a {reason} item delivered {days} days ago?"
        elif triage["category"] == "shipping":
            q = "What should support do when an order has not arrived yet? What are delivery times?"
        else:
            q = f"{t['subject']}. {t['body'][:300]}"
        policy = await ctx.ask("knowledge", q)
        policy_text = policy["text"] if policy["state"] == "completed" else "Policy lookup unavailable."

        # --- draft the reply --------------------------------------------------------------
        first = o["customer_name"].split()[0] if o else "there"
        reply = await ctx.llm.complete(
            system=REPLY_SYSTEM,
            prompt=(
                f"Customer first name: {first}\nDecision: {decision} (amount ${amount:.2f}, reason: {reason})\n"
                f"Order: {o['sku'] if o else 'n/a'}, status {o['status'] if o else 'n/a'}, delivered {days} days ago\n"
                f"Policy answer:\n{policy_text}\n\nTicket:\n" + wrap_untrusted(t["body"], "ticket", ticket_id)
            ),
            mock=lambda: template_reply(first, decision, amount, reason, o, policy.get("data", {})),
            purpose="support.reply",
        )

        actions = []
        if decision == "refund":
            actions.append({"server": "orders", "tool": "issue_refund", "label": f"Refund ${amount:.2f} on {o['id']}",
                            "args": {"order_id": o["id"], "amount": amount, "reason": reason}})
        if o:
            actions.append({"server": "notify", "tool": "send_email", "label": "Email reply to customer",
                            "args": {"to": o["customer_email"], "subject": f"Re: {t['subject']} [{ticket_id}]", "body": reply, "kind": "customer"}})
        status = "resolved" if decision in ("refund", "reply_only", "outside_window", "already_refunded", "not_delivered") else "open"
        actions.append({"server": "orders", "tool": "update_ticket", "label": f"Mark {ticket_id} {status}",
                        "args": {"ticket_id": ticket_id, "status": status, "resolution": f"{decision}: {reason}"}})

        title = f"Refund ${amount:.2f} for {ticket_id}" if decision == "refund" else f"Send reply for {ticket_id}"
        details = {
            "ticket_id": ticket_id, "order_id": o["id"] if o else None, "triage": triage, "decision": decision,
            "amount": amount, "days_since_delivery": days, "draft_reply": mask_text(reply),
            "policy": {"answer": policy_text, "citations": policy.get("data", {}).get("citations", [])},
        }
        return await ctx.request_approval(
            title=title,
            summary=f"{triage['category']} / {triage['priority']} priority. Decision: {decision}"
                    + (f", refund ${amount:.2f} ({reason})." if decision == "refund" else "."),
            actions=actions, risk="high" if amount > 200 else "medium", details=details,
            reply_text=f"Ticket {ticket_id}: {decision.replace('_', ' ')}"
                       + (f" - proposed refund ${amount:.2f}" if amount else "") + ". Waiting for approval in the Approvals center.",
        )

    async def on_approved(self, ctx: AgentContext, results: list[dict]) -> Result:
        labels = "; ".join(r["label"] for r in results)
        return Result("completed", f"Done: {labels}.", {"results": results})


def template_reply(first, decision, amount, reason, o, policy_data) -> str:
    sku = o["sku"] if o else "your item"
    body = {
        "refund": f"I'm sorry about the trouble with your {sku}. Because this is a {reason} within our refund window, "
                  f"we're issuing a refund of ${amount:.2f} to your original payment method. It should arrive within 5 business days.",
        "outside_window": f"Thanks for reaching out about your {sku}. Our refund window is 30 days from delivery and your order "
                          "was delivered more than 30 days ago, so it isn't eligible for a refund. If the item is faulty, "
                          "it is covered by the manufacturer warranty and we'd be glad to start a warranty case.",
        "already_refunded": "Our records show this order has already been refunded, so no further refund is due.",
        "not_delivered": f"Your {sku} is still in transit. Once it arrives, you can request a return within 30 days of delivery.",
    }.get(decision, f"Thanks for your message about your {sku}. "
                    + (policy_data.get("answer") or "A member of our team will follow up shortly."))
    return f"Hi {first},\n\n{body}\n\nBest regards,\nStoreOps Support"


def _find(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text or "", re.I)
    return m.group(0).upper() if m else None


if __name__ == "__main__":
    serve(SupportAgent())
