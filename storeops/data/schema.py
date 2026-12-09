"""Portable table definitions (SQLite locally, Postgres in Docker). One MetaData per owning service."""
from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text, UniqueConstraint


def common_tables(md: MetaData) -> None:
    Table(
        "audit_log", md,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("ts", Float), Column("caller", String(40)), Column("user_name", String(80)),
        Column("tool", String(80)), Column("access", String(8)), Column("args", Text),
        Column("ok", Integer), Column("error", Text), Column("approval_id", String(64)), Column("trace_id", String(64)),
    )
    Table(
        "used_approvals", md,
        Column("jti", String(64), primary_key=True), Column("approval_id", String(64)),
        Column("tool", String(80)), Column("ts", Float),
    )


def orders_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("customers", md, Column("id", String(16), primary_key=True), Column("name", String(80)),
          Column("email", String(120)), Column("phone", String(40)), Column("tier", String(16)))
    Table("orders", md, Column("id", String(16), primary_key=True), Column("customer_id", String(16)),
          Column("sku", String(16)), Column("qty", Integer), Column("amount", Float), Column("status", String(20)),
          Column("created_at", String(32)), Column("delivered_at", String(32)), Column("refunded_amount", Float, default=0))
    Table("refunds", md, Column("id", Integer, primary_key=True, autoincrement=True), Column("order_id", String(16)),
          Column("amount", Float), Column("reason", Text), Column("approval_id", String(64)),
          Column("created_at", String(32)), UniqueConstraint("order_id", name="one_refund_per_order"))
    Table("tickets", md, Column("id", String(16), primary_key=True), Column("customer_id", String(16)),
          Column("order_id", String(16)), Column("subject", String(200)), Column("body", Text),
          Column("status", String(20)), Column("created_at", String(32)), Column("resolution", Text))
    return md


def inventory_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("stock", md, Column("sku", String(16), primary_key=True), Column("category", String(32)), Column("on_hand", Integer),
          Column("reorder_point", Integer), Column("lead_time_days", Integer), Column("daily_velocity", Float),
          Column("supplier", String(80)), Column("supplier_email", String(120)), Column("unit_cost", Float),
          Column("last_stockout", String(32)))
    Table("purchase_orders", md, Column("id", Integer, primary_key=True, autoincrement=True), Column("sku", String(16)),
          Column("qty", Integer), Column("supplier", String(80)), Column("total_cost", Float), Column("status", String(20)),
          Column("approval_id", String(64)), Column("created_at", String(32)),
          UniqueConstraint("approval_id", "sku", name="one_po_per_approval_sku"))
    return md


def analytics_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("daily_sales", md, Column("day", String(10)), Column("sku", String(16)), Column("category", String(32)),
          Column("units", Integer), Column("revenue", Float), Column("sessions", Integer), Column("conversion", Float))
    Table("marketing_spend", md, Column("day", String(10)), Column("category", String(32)), Column("channel", String(32)),
          Column("spend", Float))
    return md


def reviews_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("reviews", md, Column("id", String(16), primary_key=True), Column("sku", String(16)), Column("category", String(32)),
          Column("rating", Integer), Column("title", String(200)), Column("body", Text), Column("created_at", String(32)))
    return md


def catalog_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("products", md, Column("sku", String(16), primary_key=True), Column("name", String(120)),
          Column("category", String(32)), Column("price", Float), Column("description", Text),
          Column("status", String(16)), Column("updated_at", String(32)), Column("approval_id", String(64)))
    return md


def notify_md() -> MetaData:
    md = MetaData()
    common_tables(md)
    Table("outbox", md, Column("id", Integer, primary_key=True, autoincrement=True), Column("to_addr", String(200)),
          Column("subject", String(200)), Column("body", Text), Column("kind", String(32)),
          Column("approval_id", String(64)), Column("sent_at", String(32)), Column("sent_by", String(40)))
    return md


SCHEMAS = {
    "orders": orders_md, "inventory": inventory_md, "analytics": analytics_md,
    "reviews": reviews_md, "catalog": catalog_md, "notify": notify_md,
}
