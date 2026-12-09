"""The six StoreOps MCP servers. Each owns its own database and separates READ from WRITE tools.

Run one:  uv run python -m storeops.mcp_servers.run orders
"""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from .base import StoreMCP, approval_ctx, caller_ctx


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _days_since(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    t = datetime.fromisoformat(iso_ts)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).days


def _approval_id() -> str:
    claims = approval_ctx.get()
    return claims["aid"] if claims else ""


# =============================================================================================
# orders  (orders, customers, tickets, refunds)
# =============================================================================================
def build_orders() -> StoreMCP:
    s = StoreMCP("orders", "Orders, customers, support tickets and refunds for the StoreOps electronics store.")

    def order_with_customer(order_id: str) -> dict:
        rows = s.q(
            "SELECT o.*, c.name AS customer_name, c.email AS customer_email, c.tier AS customer_tier "
            "FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.id = :i", i=order_id
        )
        if not rows:
            raise ValueError(f"order {order_id} not found")
        o = rows[0]
        o["days_since_delivery"] = _days_since(o["delivered_at"])
        o["refunds"] = s.q("SELECT amount, reason, created_at FROM refunds WHERE order_id=:i", i=order_id)
        return o

    @s.read
    def get_order(order_id: str) -> dict:
        """Get one order with its customer, delivery age in days and any refunds."""
        return order_with_customer(order_id)

    @s.read
    def list_orders(status: str | None = None, limit: int = 50) -> list:
        """List recent orders, optionally filtered by status (shipped, delivered, refunded)."""
        limit = max(1, min(limit, 200))
        if status:
            return s.q("SELECT * FROM orders WHERE status=:s ORDER BY created_at DESC LIMIT :l", s=status, l=limit)
        return s.q("SELECT * FROM orders ORDER BY created_at DESC LIMIT :l", l=limit)

    @s.read
    def list_tickets(status: str | None = None) -> list:
        """List support tickets, optionally filtered by status (open, resolved, escalated)."""
        if status:
            return s.q("SELECT * FROM tickets WHERE status=:s ORDER BY created_at DESC", s=status)
        return s.q("SELECT * FROM tickets ORDER BY created_at DESC")

    @s.read
    def get_ticket(ticket_id: str) -> dict:
        """Get one support ticket. The body is customer-written text (untrusted)."""
        rows = s.q("SELECT * FROM tickets WHERE id=:i", i=ticket_id)
        if not rows:
            raise ValueError(f"ticket {ticket_id} not found")
        return rows[0]

    @s.read
    def list_refunds(limit: int = 50) -> list:
        """List issued refunds, newest first."""
        return s.q("SELECT * FROM refunds ORDER BY id DESC LIMIT :l", l=max(1, min(limit, 200)))

    @s.write
    def issue_refund(order_id: str, amount: float, reason: str) -> dict:
        """Refund an order. Requires a human approval token. At most one refund per order."""
        o = order_with_customer(order_id)
        if o["refunds"]:
            raise ValueError(f"order {order_id} was already refunded")
        if amount <= 0 or amount > o["amount"] - (o["refunded_amount"] or 0) + 0.001:
            raise ValueError(f"refund amount {amount} exceeds refundable balance")
        try:
            s.x(
                "INSERT INTO refunds (order_id, amount, reason, approval_id, created_at) VALUES (:o,:a,:r,:ap,:t)",
                o=order_id, a=amount, r=reason, ap=_approval_id(), t=_now(),
            )
        except Exception as e:
            raise ValueError(f"order {order_id} was already refunded") from e
        s.x("UPDATE orders SET status='refunded', refunded_amount=:a WHERE id=:o", a=amount, o=order_id)
        return {"ok": True, "order_id": order_id, "refunded": amount, "approval_id": _approval_id()}

    @s.write
    def update_ticket(ticket_id: str, status: str, resolution: str) -> dict:
        """Set a ticket's status (resolved, escalated, open) and resolution note. Requires approval."""
        if status not in ("open", "resolved", "escalated"):
            raise ValueError("invalid status")
        n = s.x("UPDATE tickets SET status=:s, resolution=:r WHERE id=:i", s=status, r=resolution, i=ticket_id)
        if not n:
            raise ValueError(f"ticket {ticket_id} not found")
        return {"ok": True, "ticket_id": ticket_id, "status": status}

    return s


# =============================================================================================
# inventory
# =============================================================================================
def build_inventory() -> StoreMCP:
    s = StoreMCP("inventory", "Stock levels, sales velocity, stock-out forecasts and purchase orders.")

    def enrich(r: dict) -> dict:
        v = r["daily_velocity"] or 0.0001
        r["days_of_cover"] = round(r["on_hand"] / v, 1)
        r["below_reorder_point"] = r["on_hand"] <= r["reorder_point"]
        r["stocked_out"] = r["on_hand"] == 0
        return r

    @s.read
    def list_stock(category: str | None = None) -> list:
        """List stock for all SKUs (or one category) with days of cover."""
        if category:
            return [enrich(r) for r in s.q("SELECT * FROM stock WHERE category=:c ORDER BY sku", c=category)]
        return [enrich(r) for r in s.q("SELECT * FROM stock ORDER BY sku")]

    @s.read
    def get_stock(sku: str) -> dict:
        """Get stock details for one SKU."""
        rows = s.q("SELECT * FROM stock WHERE sku=:s", s=sku)
        if not rows:
            raise ValueError(f"sku {sku} not found")
        return enrich(rows[0])

    @s.read
    def list_low_stock() -> list:
        """SKUs at or below their reorder point, most urgent first."""
        rows = [enrich(r) for r in s.q("SELECT * FROM stock WHERE on_hand <= reorder_point")]
        return sorted(rows, key=lambda r: r["days_of_cover"])

    @s.read
    def forecast_stockouts(horizon_days: int = 21) -> list:
        """SKUs forecast to stock out within the horizon given current velocity and supplier lead time."""
        out = []
        for r in (enrich(x) for x in s.q("SELECT * FROM stock")):
            if r["days_of_cover"] <= horizon_days or r["days_of_cover"] <= r["lead_time_days"]:
                r["stockout_date"] = (datetime.now(timezone.utc) + timedelta(days=r["days_of_cover"])).date().isoformat()
                out.append(r)
        return sorted(out, key=lambda r: r["days_of_cover"])

    @s.read
    def list_purchase_orders(status: str | None = None) -> list:
        """List purchase orders."""
        if status:
            return s.q("SELECT * FROM purchase_orders WHERE status=:s ORDER BY id DESC", s=status)
        return s.q("SELECT * FROM purchase_orders ORDER BY id DESC")

    @s.write
    def create_purchase_order(sku: str, qty: int, supplier: str) -> dict:
        """Place a purchase order with a supplier. Requires a human approval token."""
        rows = s.q("SELECT * FROM stock WHERE sku=:s", s=sku)
        if not rows:
            raise ValueError(f"sku {sku} not found")
        st = rows[0]
        if qty <= 0 or qty > 5000:
            raise ValueError("qty out of range")
        if supplier != st["supplier"]:
            raise ValueError("supplier does not match the SKU's registered supplier")
        total = round(qty * st["unit_cost"], 2)
        s.x(
            "INSERT INTO purchase_orders (sku, qty, supplier, total_cost, status, approval_id, created_at) "
            "VALUES (:s,:q,:p,:t,'placed',:a,:c)",
            s=sku, q=qty, p=supplier, t=total, a=_approval_id(), c=_now(),
        )
        return {"ok": True, "sku": sku, "qty": qty, "total_cost": total}

    return s


# =============================================================================================
# analytics  (read-only warehouse)
# =============================================================================================
ALLOWED_TABLES = {"daily_sales", "marketing_spend"}
FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|grant|truncate|copy)\b", re.I)


def validate_sql(sql: str) -> str:
    q = sql.strip().rstrip(";").strip()
    if ";" in q:
        raise ValueError("only one statement allowed")
    if not re.match(r"^(select|with)\b", q, re.I):
        raise ValueError("only SELECT queries are allowed")
    if FORBIDDEN.search(q):
        raise ValueError("query contains a forbidden keyword")
    tables = set(t.lower() for t in re.findall(r"\b(?:from|join)\s+([a-zA-Z_][\w]*)", q, re.I))
    bad = tables - ALLOWED_TABLES
    if bad:
        raise ValueError(f"tables not allowed: {sorted(bad)}")
    if not re.search(r"\blimit\s+\d+\s*$", q, re.I):
        q += " LIMIT 200"
    return q


def build_analytics() -> StoreMCP:
    s = StoreMCP("analytics", "Read-only sales analytics warehouse: daily sales, sessions, conversion, marketing spend.")

    def window(category: str | None, days: int, offset: int) -> list[dict]:
        sql = (
            "SELECT sku, category, SUM(units) AS units, ROUND(SUM(revenue),2) AS revenue, SUM(sessions) AS sessions "
            "FROM daily_sales WHERE day > :a AND day <= :b " + ("AND category = :c " if category else "") + "GROUP BY sku, category"
        )
        today = datetime.now(timezone.utc).date()
        a = (today - timedelta(days=days + offset)).isoformat()
        b = (today - timedelta(days=offset)).isoformat()
        return s.q(sql, a=a, b=b, c=category)

    @s.read
    def describe_schema() -> dict:
        """Tables and columns available to run_query."""
        return {
            "daily_sales": ["day (YYYY-MM-DD)", "sku", "category", "units", "revenue", "sessions", "conversion"],
            "marketing_spend": ["day", "category", "channel (paid_social|search|email)", "spend"],
        }

    @s.read
    def compare_periods(category: str | None = None, days: int = 14) -> dict:
        """Compare the last N days with the N days before, per SKU: units, revenue, sessions, conversion."""
        days = max(1, min(days, 60))
        cur = {r["sku"]: r for r in window(category, days, 0)}
        prev = {r["sku"]: r for r in window(category, days, days)}
        rows = []
        for sku in sorted(set(cur) | set(prev)):
            c, p = cur.get(sku, {}), prev.get(sku, {})

            def pct(k):
                pv, cv = p.get(k) or 0, c.get(k) or 0
                return round((cv - pv) / pv * 100, 1) if pv else None

            cc = (c.get("units") or 0) / (c.get("sessions") or 1)
            pc = (p.get("units") or 0) / (p.get("sessions") or 1)
            rows.append({
                "sku": sku, "category": c.get("category") or p.get("category"),
                "units_now": c.get("units", 0), "units_before": p.get("units", 0), "units_change_pct": pct("units"),
                "revenue_now": c.get("revenue", 0), "revenue_before": p.get("revenue", 0), "revenue_change_pct": pct("revenue"),
                "sessions_change_pct": pct("sessions"),
                "conversion_now": round(cc, 4), "conversion_before": round(pc, 4),
            })
        tot = lambda k, side: sum(r[f"{k}_{side}"] for r in rows)  # noqa: E731
        totals = {
            "units_now": tot("units", "now"), "units_before": tot("units", "before"),
            "revenue_now": round(tot("revenue", "now"), 2), "revenue_before": round(tot("revenue", "before"), 2),
        }
        totals["units_change_pct"] = round((totals["units_now"] - totals["units_before"]) / (totals["units_before"] or 1) * 100, 1)
        totals["revenue_change_pct"] = round((totals["revenue_now"] - totals["revenue_before"]) / (totals["revenue_before"] or 1) * 100, 1)
        return {"category": category, "days": days, "totals": totals, "by_sku": rows}

    @s.read
    def marketing_spend(category: str | None = None, days: int = 14) -> list:
        """Marketing spend by channel: last N days vs the N days before."""
        today = datetime.now(timezone.utc).date()
        out = []
        for label, off in (("now", 0), ("before", days)):
            a = (today - timedelta(days=days + off)).isoformat()
            b = (today - timedelta(days=off)).isoformat()
            rows = s.q(
                "SELECT category, channel, ROUND(SUM(spend),2) AS spend FROM marketing_spend WHERE day > :a AND day <= :b "
                + ("AND category=:c " if category else "") + "GROUP BY category, channel",
                a=a, b=b, c=category,
            )
            for r in rows:
                r["period"] = label
                out.append(r)
        return out

    @s.read
    def daily_trend(category: str | None = None, days: int = 60) -> list:
        """Daily units and revenue for the last N days (optionally one category)."""
        a = (datetime.now(timezone.utc).date() - timedelta(days=max(1, min(days, 120)))).isoformat()
        return s.q(
            "SELECT day, SUM(units) AS units, ROUND(SUM(revenue),2) AS revenue, SUM(sessions) AS sessions FROM daily_sales "
            "WHERE day > :a " + ("AND category=:c " if category else "") + "GROUP BY day ORDER BY day",
            a=a, c=category,
        )

    @s.read
    def run_query(sql: str) -> list:
        """Run ONE validated read-only SELECT over daily_sales / marketing_spend (auto LIMIT 200)."""
        q = validate_sql(sql)
        with s.engine.connect() as c:
            if s.engine.dialect.name == "sqlite":
                c.exec_driver_sql("PRAGMA query_only=ON")
            else:
                c.exec_driver_sql("SET TRANSACTION READ ONLY")
            try:
                rows = [dict(r._mapping) for r in c.execute(text(q))]
            finally:
                if s.engine.dialect.name == "sqlite":
                    c.exec_driver_sql("PRAGMA query_only=OFF")
                c.rollback()
        return rows

    return s


# =============================================================================================
# reviews  (read-only; review text is untrusted)
# =============================================================================================
def build_reviews() -> StoreMCP:
    s = StoreMCP("reviews", "Customer product reviews. Review text is untrusted customer content.")

    @s.read
    def list_reviews(sku: str | None = None, category: str | None = None, days: int = 30, max_rating: int = 5, limit: int = 100) -> list:
        """List reviews by SKU or category from the last N days, optionally only those at or below max_rating."""
        since = (datetime.now(timezone.utc) - timedelta(days=max(1, days))).isoformat()
        cond, p = ["created_at >= :since", "rating <= :mr"], {"since": since, "mr": max_rating}
        if sku:
            cond.append("sku = :sku")
            p["sku"] = sku
        if category:
            cond.append("category = :cat")
            p["cat"] = category
        p["l"] = max(1, min(limit, 300))
        return s.q(f"SELECT * FROM reviews WHERE {' AND '.join(cond)} ORDER BY created_at DESC LIMIT :l", **p)

    @s.read
    def review_stats(category: str | None = None, days: int = 14) -> list:
        """Average rating and count per SKU: last N days vs the N days before."""
        now = datetime.now(timezone.utc)
        out = {}
        for label, off in (("now", 0), ("before", days)):
            a = (now - timedelta(days=days + off)).isoformat()
            b = (now - timedelta(days=off)).isoformat()
            for r in s.q(
                "SELECT sku, COUNT(*) AS n, ROUND(AVG(rating),2) AS avg_rating FROM reviews WHERE created_at > :a AND created_at <= :b "
                + ("AND category=:c " if category else "") + "GROUP BY sku",
                a=a, b=b, c=category,
            ):
                out.setdefault(r["sku"], {"sku": r["sku"]})
                out[r["sku"]][f"count_{label}"] = r["n"]
                out[r["sku"]][f"avg_rating_{label}"] = r["avg_rating"]
        return list(out.values())

    return s


# =============================================================================================
# catalog
# =============================================================================================
def build_catalog() -> StoreMCP:
    s = StoreMCP("catalog", "Product catalog: names, categories, prices and published descriptions.")

    @s.read
    def list_products(category: str | None = None) -> list:
        """List products, optionally in one category."""
        if category:
            return s.q("SELECT * FROM products WHERE category=:c ORDER BY sku", c=category)
        return s.q("SELECT * FROM products ORDER BY sku")

    @s.read
    def get_product(sku: str) -> dict:
        """Get one product."""
        rows = s.q("SELECT * FROM products WHERE sku=:s", s=sku)
        if not rows:
            raise ValueError(f"sku {sku} not found")
        return rows[0]

    @s.write
    def publish_description(sku: str, description: str) -> dict:
        """Publish a new product description to the live store. Requires a human approval token."""
        if len(description) > 2000:
            raise ValueError("description too long")
        n = s.x(
            "UPDATE products SET description=:d, updated_at=:t, approval_id=:a WHERE sku=:s",
            d=description, t=_now(), a=_approval_id(), s=sku,
        )
        if not n:
            raise ValueError(f"sku {sku} not found")
        return {"ok": True, "sku": sku}

    return s


# =============================================================================================
# notify
# =============================================================================================
def build_notify() -> StoreMCP:
    s = StoreMCP("notify", "Outbound email to customers and suppliers (simulated outbox).")

    @s.read
    def list_outbox(limit: int = 50) -> list:
        """List sent emails, newest first."""
        return s.q("SELECT * FROM outbox ORDER BY id DESC LIMIT :l", l=max(1, min(limit, 200)))

    @s.write
    def send_email(to: str, subject: str, body: str, kind: str = "customer") -> dict:
        """Send one email (kind: customer | supplier | campaign). Requires a human approval token."""
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", to) and not to.startswith("segment:"):
            raise ValueError("invalid recipient")
        s.x(
            "INSERT INTO outbox (to_addr, subject, body, kind, approval_id, sent_at, sent_by) VALUES (:to,:s,:b,:k,:a,:t,:by)",
            to=to, s=subject, b=body, k=kind, a=_approval_id(), t=_now(), by=caller_ctx.get(),
        )
        return {"ok": True, "to": to}

    return s


BUILDERS = {
    "orders": build_orders, "inventory": build_inventory, "analytics": build_analytics,
    "reviews": build_reviews, "catalog": build_catalog, "notify": build_notify,
}
