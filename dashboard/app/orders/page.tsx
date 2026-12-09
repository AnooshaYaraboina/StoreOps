"use client";
import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/hooks";
import { useLiveEvents } from "@/lib/session";
import { dateTime, money, num } from "@/lib/format";
import type { Order, Refund } from "@/lib/types";
import { Card, Empty, ErrorBox, Loading, PageHeader, StatusPill } from "@/components/ui";

const STATUSES = ["", "shipped", "delivered", "refunded"];

export default function OrdersPage() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const orders = useApi<Order[]>(`/api/orders${status ? `?status=${status}` : ""}`);
  const refunds = useApi<Refund[]>("/api/refunds");
  useLiveEvents(["approval.decided"], () => {
    orders.reload();
    refunds.reload();
  });

  const needle = q.trim().toLowerCase();
  const rows = (orders.data || []).filter((o) => !needle || [o.id, o.sku, o.customer_id].some((v) => v.toLowerCase().includes(needle)));
  const total = rows.reduce((s, o) => s + o.amount, 0);
  const refundTotal = (refunds.data || []).reduce((s, r) => s + r.amount, 0);

  return (
    <>
      <PageHeader
        title="Orders & Refunds"
        subtitle="Recent orders from the orders MCP server (customer details masked). Refunds are only ever issued through an approved action."
        actions={
          <>
            <input className="input-sm" placeholder="Search order, SKU, customer" value={q} onChange={(e) => setQ(e.target.value)} />
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s || "All statuses"}
                </option>
              ))}
            </select>
          </>
        }
      />
      <div className="grid-2-1">
        <Card title={<>Orders <span className="muted small">{rows.length} shown - {money(total)}</span></>} pad={false}>
          <ErrorBox error={orders.error} onRetry={orders.reload} />
          {orders.loading && !orders.data ? (
            <Loading />
          ) : rows.length === 0 ? (
            <Empty>No orders match.</Empty>
          ) : (
            <div className="scroll-y">
              <table className="table">
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Status</th>
                    <th>SKU</th>
                    <th className="num">Qty</th>
                    <th className="num">Amount</th>
                    <th className="num">Refunded</th>
                    <th>Customer</th>
                    <th>Created</th>
                    <th>Delivered</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((o) => (
                    <tr key={o.id}>
                      <td className="mono">{o.id}</td>
                      <td>
                        <StatusPill status={o.status} />
                      </td>
                      <td className="mono">{o.sku}</td>
                      <td className="num">{num(o.qty)}</td>
                      <td className="num">{money(o.amount, 2)}</td>
                      <td className={`num ${o.refunded_amount > 0 ? "bad-text" : "muted"}`}>{o.refunded_amount > 0 ? money(o.refunded_amount, 2) : "-"}</td>
                      <td className="mono small">{o.customer_id}</td>
                      <td className="small">{dateTime(o.created_at)}</td>
                      <td className="small">{dateTime(o.delivered_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card title={<>Refunds <span className="muted small">{money(refundTotal, 2)} total</span></>} pad={false}>
          <ErrorBox error={refunds.error} onRetry={refunds.reload} />
          {refunds.loading && !refunds.data ? (
            <Loading />
          ) : (refunds.data || []).length === 0 ? (
            <Empty>No refunds issued.</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Order</th>
                  <th className="num">Amount</th>
                  <th>Reason</th>
                  <th>Approval</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {refunds.data!.map((r) => (
                  <tr key={r.id}>
                    <td className="mono">{r.order_id}</td>
                    <td className="num">{money(r.amount, 2)}</td>
                    <td>{r.reason}</td>
                    <td>{r.approval_id ? <Link className="link mono" href={`/approvals?id=${r.approval_id}`}>{r.approval_id}</Link> : "-"}</td>
                    <td className="small">{dateTime(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
