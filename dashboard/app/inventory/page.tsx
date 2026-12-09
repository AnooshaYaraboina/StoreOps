"use client";
import Link from "next/link";
import { useState } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLiveEvents, useSession } from "@/lib/session";
import { CATEGORIES, dateTime, money, num } from "@/lib/format";
import type { AgentResponse, PurchaseOrder, StockRow } from "@/lib/types";
import AgentResult from "@/components/AgentResult";
import { Card, Empty, ErrorBox, Loading, Notice, PageHeader, Pill, StatusPill } from "@/components/ui";

function CoverBar({ days, lead }: { days: number | null; lead: number }) {
  const d = days ?? 0;
  const max = Math.max(lead * 4, 30);
  const w = Math.min(100, (d / max) * 100);
  const tone = d <= 0 ? "bad" : d < lead ? "bad" : d < lead * 2 ? "warn" : "good";
  return (
    <div className="cover" title={`${num(days, 1)} days of cover, lead time ${lead} days`}>
      <div className="cover-track">
        <div className={`cover-fill cover-${tone}`} style={{ width: `${w}%` }} />
        <div className="cover-lead" style={{ left: `${Math.min(100, (lead / max) * 100)}%` }} />
      </div>
      <span className={`num ${tone === "bad" ? "bad-text" : ""}`}>{num(days, 1)}</span>
    </div>
  );
}

export default function InventoryPage() {
  const { user } = useSession();
  const [category, setCategory] = useState("");
  const stock = useApi<StockRow[]>(`/api/inventory${category ? `?category=${category}` : ""}`);
  const pos = useApi<PurchaseOrder[]>("/api/purchase-orders");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<AgentResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useLiveEvents(["approval.decided"], () => {
    stock.reload();
    pos.reload();
  });

  const runCheck = async () => {
    setBusy(true);
    setErr(null);
    try {
      setRes(await post<AgentResponse>("/api/inventory/stock-check"));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const rows = [...(stock.data || [])].sort((a, b) => Number(b.stocked_out) - Number(a.stocked_out) || Number(b.below_reorder_point) - Number(a.below_reorder_point) || (a.days_of_cover ?? 0) - (b.days_of_cover ?? 0));
  const out = rows.filter((r) => r.stocked_out).length;
  const low = rows.filter((r) => r.below_reorder_point && !r.stocked_out).length;
  const poCols = Array.from(new Set((pos.data || []).flatMap((p) => Object.keys(p)))).filter((k) => !["approval_id"].includes(k));

  return (
    <>
      <PageHeader
        title="Inventory"
        subtitle={<>Stock levels with days of cover against supplier lead time. <Pill tone="bad">{out} stocked out</Pill> <Pill tone="warn">{low} below reorder point</Pill></>}
        actions={
          <>
            <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
              <option value="">All categories</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <button className="btn btn-primary btn-sm" disabled={busy || !user?.can_operate} onClick={runCheck} title={user?.can_operate ? "" : "viewers cannot run agents"}>
              {busy ? "Checking..." : "Run stock check"}
            </button>
          </>
        }
      />
      {!user?.can_operate && <Notice tone="warn">Read-only role: you cannot run the stock check.</Notice>}
      {err && <div className="alert alert-bad">{err}</div>}
      {busy && <Loading label="Inventory agent forecasting stock-outs..." />}
      {res && (
        <Card title="Stock check result">
          <AgentResult res={res} compact />
        </Card>
      )}
      <Card title="Stock" pad={false}>
        <ErrorBox error={stock.error} onRetry={stock.reload} />
        {stock.loading && !stock.data ? (
          <Loading />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>SKU</th>
                <th>Category</th>
                <th>State</th>
                <th className="num">On hand</th>
                <th className="num">Reorder pt</th>
                <th className="num">Velocity/day</th>
                <th>Days of cover (| = lead time)</th>
                <th className="num">Lead</th>
                <th>Supplier</th>
                <th className="num">Unit cost</th>
                <th>Last stock-out</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.sku} className={r.stocked_out ? "row-bad" : r.below_reorder_point ? "row-warn" : ""}>
                  <td className="mono">{r.sku}</td>
                  <td>{r.category}</td>
                  <td>{r.stocked_out ? <StatusPill status="error" label="stocked out" /> : r.below_reorder_point ? <StatusPill status="pending" label="below reorder" /> : <StatusPill status="ok" label="healthy" />}</td>
                  <td className="num">{num(r.on_hand)}</td>
                  <td className="num">{num(r.reorder_point)}</td>
                  <td className="num">{num(r.daily_velocity, 1)}</td>
                  <td>
                    <CoverBar days={r.days_of_cover} lead={r.lead_time_days} />
                  </td>
                  <td className="num">{r.lead_time_days}d</td>
                  <td>{r.supplier}</td>
                  <td className="num">{money(r.unit_cost, 2)}</td>
                  <td className="small">{r.last_stockout ? dateTime(r.last_stockout) : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Purchase orders" pad={false}>
        <ErrorBox error={pos.error} onRetry={pos.reload} />
        {pos.loading && !pos.data ? (
          <Loading />
        ) : (pos.data || []).length === 0 ? (
          <Empty>No purchase orders yet. Run the stock check and approve the proposal to place them.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                {poCols.map((c) => (
                  <th key={c}>{c.replace(/_/g, " ")}</th>
                ))}
                <th>Approval</th>
              </tr>
            </thead>
            <tbody>
              {pos.data!.map((p, i) => (
                <tr key={String(p.id ?? i)}>
                  {poCols.map((c) => {
                    const v = p[c];
                    if (c === "status") return <td key={c}><StatusPill status={String(v)} /></td>;
                    if (/cost|amount|total/.test(c) && typeof v === "number") return <td key={c} className="num">{money(v, 2)}</td>;
                    if (/_at$/.test(c)) return <td key={c} className="small">{dateTime(v as string)}</td>;
                    return <td key={c} className={typeof v === "number" ? "num" : ""}>{v == null ? "-" : String(v)}</td>;
                  })}
                  <td>{p.approval_id ? <Link className="link mono" href={`/approvals?id=${p.approval_id}`}>{p.approval_id}</Link> : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
