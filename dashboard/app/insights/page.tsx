"use client";
import { useState, type FormEvent } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { CATEGORIES, money, num } from "@/lib/format";
import type { AgentResponse, Compare, TrendPoint } from "@/lib/types";
import AgentResult, { specialist } from "@/components/AgentResult";
import LineChart from "@/components/LineChart";
import { Card, Delta, Empty, ErrorBox, Kpi, Loading, Notice, PageHeader } from "@/components/ui";

const EXAMPLES = ["Top 5 SKUs by revenue in the last 14 days", "Daily units for headphones over the last week", "Which category had the most sessions last month?"];

function RowsTable({ rows }: { rows: Record<string, unknown>[] }) {
  if (!rows.length) return <Empty>Query returned no rows.</Empty>;
  const cols = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
  return (
    <div className="scroll-x">
      <table className="table table-compact">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} className={typeof rows[0][c] === "number" ? "num" : ""}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => (
                <td key={c} className={typeof r[c] === "number" ? "num" : ""}>
                  {typeof r[c] === "number" ? num(r[c] as number, Number.isInteger(r[c]) ? 0 : 2) : String(r[c] ?? "-")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const shortDay = (d: string) => {
  const dt = new Date(d + "T00:00:00");
  return Number.isNaN(dt.getTime()) ? d : dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};

export default function InsightsPage() {
  const { user } = useSession();
  const [category, setCategory] = useState("");
  const [days, setDays] = useState(14);
  const [metric, setMetric] = useState<"revenue" | "units" | "sessions">("revenue");
  const cq = `days=${days}${category ? `&category=${category}` : ""}`;
  const cmp = useApi<Compare>(`/api/analytics/compare?${cq}`);
  const trend = useApi<TrendPoint[]>(`/api/analytics/trend?days=${Math.max(days * 2, 28)}${category ? `&category=${category}` : ""}`);

  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<AgentResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const ask = async (q: string, e?: FormEvent) => {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      setRes(await post<AgentResponse>("/api/insights/ask", { question: q }));
    } catch (er) {
      setErr(errText(er));
    } finally {
      setBusy(false);
    }
  };

  const ins = specialist<{ sql?: string; rows?: Record<string, unknown>[]; error?: string }>(res, "insights");
  const t = cmp.data?.totals || {};
  const skus = [...(cmp.data?.by_sku || [])].sort((a, b) => (a.revenue_change_pct ?? 0) - (b.revenue_change_pct ?? 0));
  const pts = (trend.data || []).map((p) => ({ x: p.day, y: p[metric] }));
  const fmt = metric === "revenue" ? (v: number) => money(v) : (v: number) => num(v);

  return (
    <>
      <PageHeader
        title="Sales Insights"
        subtitle={`Last ${days} days vs the ${days} days before, from the analytics MCP server.`}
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
            <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Days">
              {[7, 14, 28, 30].map((d) => (
                <option key={d} value={d}>
                  {d} days
                </option>
              ))}
            </select>
          </>
        }
      />
      <ErrorBox error={cmp.error} onRetry={cmp.reload} />
      {cmp.data && (
        <div className="kpis">
          <Kpi label={`Revenue (${days}d)`} value={money(t.revenue_now)} sub={<><Delta value={t.revenue_change_pct} /> vs {money(t.revenue_before)}</>} />
          <Kpi label={`Units (${days}d)`} value={num(t.units_now)} sub={<><Delta value={t.units_change_pct} /> vs {num(t.units_before)}</>} />
          <Kpi label="SKUs declining" value={num(skus.filter((s) => (s.revenue_change_pct ?? 0) < 0).length)} sub={`of ${skus.length}`} />
        </div>
      )}
      <div className="grid-2-1">
        <Card title={`Period comparison by SKU${category ? ` - ${category}` : ""}`} pad={false}>
          {cmp.loading && !cmp.data ? (
            <Loading />
          ) : (
            <div className="scroll-x">
              <table className="table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Category</th>
                    <th className="num">Units now</th>
                    <th className="num">before</th>
                    <th className="num">Units %</th>
                    <th className="num">Revenue now</th>
                    <th className="num">before</th>
                    <th className="num">Revenue %</th>
                    <th className="num">Sessions %</th>
                    <th className="num">Conversion</th>
                  </tr>
                </thead>
                <tbody>
                  {skus.map((s) => (
                    <tr key={s.sku} className={(s.revenue_change_pct ?? 0) <= -20 ? "row-bad" : ""}>
                      <td className="mono">{s.sku}</td>
                      <td>{s.category}</td>
                      <td className="num">{num(s.units_now)}</td>
                      <td className="num muted">{num(s.units_before)}</td>
                      <td className="num"><Delta value={s.units_change_pct} /></td>
                      <td className="num">{money(s.revenue_now)}</td>
                      <td className="num muted">{money(s.revenue_before)}</td>
                      <td className="num"><Delta value={s.revenue_change_pct} /></td>
                      <td className="num"><Delta value={s.sessions_change_pct} /></td>
                      <td className="num small">
                        {s.conversion_before != null ? `${(s.conversion_before * 100).toFixed(1)}%` : "-"} {"→"} {s.conversion_now != null ? `${(s.conversion_now * 100).toFixed(1)}%` : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card
          title={`Daily ${metric}${category ? ` - ${category}` : ""}`}
          actions={
            <select value={metric} onChange={(e) => setMetric(e.target.value as typeof metric)} aria-label="Metric">
              <option value="revenue">Revenue</option>
              <option value="units">Units</option>
              <option value="sessions">Sessions</option>
            </select>
          }
        >
          <ErrorBox error={trend.error} onRetry={trend.reload} />
          {trend.loading && !trend.data ? <Loading /> : <LineChart points={pts} label={metric} format={fmt} formatX={shortDay} highlightFrom={pts.length - days} />}
          <div className="small muted">Shaded: current {days}-day window.</div>
        </Card>
      </div>
      <Card title="Ask an analytics question">
        {!user?.can_operate && <Notice tone="warn">Read-only role: viewers cannot run agents.</Notice>}
        <form className="ask" onSubmit={(e) => ask(question, e)}>
          <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. Top 5 SKUs by revenue in the last 14 days" disabled={!user?.can_operate} />
          <button className="btn btn-primary" disabled={busy || !user?.can_operate || !question.trim()}>
            {busy ? "Running..." : "Ask"}
          </button>
        </form>
        <div className="quick">
          {EXAMPLES.map((x) => (
            <button key={x} className="btn btn-sm btn-outline" disabled={busy || !user?.can_operate} onClick={() => { setQuestion(x); ask(x); }}>
              {x}
            </button>
          ))}
        </div>
        {err && <div className="alert alert-bad">{err}</div>}
        {res && (
          <div className="stack">
            <AgentResult res={res} compact />
            {ins?.sql && (
              <div>
                <div className="small muted">SQL executed (read-only, by the Insights agent)</div>
                <pre className="code">{ins.sql}</pre>
              </div>
            )}
            {Array.isArray(ins?.rows) && <RowsTable rows={ins!.rows!} />}
          </div>
        )}
      </Card>
    </>
  );
}
