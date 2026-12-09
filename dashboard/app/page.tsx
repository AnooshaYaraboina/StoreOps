"use client";
import Link from "next/link";
import { useApi } from "@/lib/hooks";
import { useLiveEvents } from "@/lib/session";
import { money, num } from "@/lib/format";
import type { Overview, TrendPoint } from "@/lib/types";
import { Card, Delta, ErrorBox, Kpi, Loading, PageHeader, StatusPill } from "@/components/ui";
import LineChart from "@/components/LineChart";
import EventFeed from "@/components/EventFeed";

const shortDay = (d: string) => {
  const dt = new Date(d + "T00:00:00");
  return Number.isNaN(dt.getTime()) ? d : dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};

export default function OverviewPage() {
  const ov = useApi<Overview>("/api/overview");
  const trend = useApi<TrendPoint[]>("/api/analytics/trend?days=60");
  useLiveEvents(["approval.", "action.executed", "system.kill_switch"], () => ov.reload());

  const o = ov.data;
  const s = o?.sales || {};
  const points = (trend.data || []).map((p) => ({ x: p.day, y: p.revenue }));

  return (
    <>
      <PageHeader title="Overview" subtitle="Store health at a glance - 14-day sales compare against the prior 14 days." actions={<button className="btn btn-sm" onClick={() => { ov.reload(); trend.reload(); }}>Refresh</button>} />
      <ErrorBox error={ov.error} onRetry={ov.reload} />
      {!o && ov.loading && <Loading />}
      {o && (
        <div className="kpis">
          <Link href="/tickets" className="kpi-link">
            <Kpi label="Open tickets" value={num(o.open_tickets)} sub="awaiting support" tone={o.open_tickets > 0 ? "warn" : undefined} />
          </Link>
          <Link href="/approvals" className="kpi-link">
            <Kpi label="Pending approvals" value={num(o.pending_approvals)} sub={`${num(o.executed_approvals)} executed`} tone={o.pending_approvals > 0 ? "warn" : undefined} />
          </Link>
          <Link href="/inventory" className="kpi-link">
            <Kpi label="Low stock" value={num(o.low_stock)} sub={<span className={o.stocked_out ? "bad-text" : ""}>{num(o.stocked_out)} stocked out</span>} tone={o.stocked_out ? "bad" : o.low_stock ? "warn" : undefined} />
          </Link>
          <Link href="/insights" className="kpi-link">
            <Kpi label="Revenue (14d)" value={money(s.revenue_now)} sub={<><Delta value={s.revenue_change_pct} /> vs {money(s.revenue_before)}</>} />
          </Link>
          <Link href="/insights" className="kpi-link">
            <Kpi label="Units (14d)" value={num(s.units_now)} sub={<><Delta value={s.units_change_pct} /> vs {num(s.units_before)}</>} />
          </Link>
          <Link href="/orders" className="kpi-link">
            <Kpi label="Refunds issued" value={money(o.refunds_total, 2)} sub="all time" />
          </Link>
          <Link href="/agents" className="kpi-link">
            <Kpi label="Kill switch" value={<StatusPill status={o.kill_switch ? "error" : "ok"} label={o.kill_switch ? "ON" : "off"} />} sub={o.kill_switch ? "writes frozen" : "agents may act after approval"} tone={o.kill_switch ? "bad" : undefined} />
          </Link>
        </div>
      )}
      <div className="grid-2-1">
        <Card title="Daily revenue - last 60 days" actions={<span className="small muted">shaded: current 14-day window</span>}>
          <ErrorBox error={trend.error} onRetry={trend.reload} />
          {trend.loading && !trend.data ? <Loading /> : <LineChart points={points} label="Revenue" format={(v) => money(v)} formatX={shortDay} highlightFrom={Math.max(0, points.length - 14)} height={260} />}
        </Card>
        <Card title="Live activity" pad={false}>
          <EventFeed limit={40} />
        </Card>
      </div>
    </>
  );
}
