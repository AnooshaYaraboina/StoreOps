"use client";
import Link from "next/link";
import { Suspense, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { ago, dateTime, timeOnly } from "@/lib/format";
import type { AuditRow, Span, TraceSummary } from "@/lib/types";
import { Card, Empty, ErrorBox, Json, Loading, Notice, PageHeader, Pill, StatusPill, Tabs } from "@/components/ui";

type Tier = "gateway" | "agent" | "mcp" | "llm";
const TIER_LABEL: Record<Tier, string> = { gateway: "Gateway", agent: "Agent", mcp: "MCP server", llm: "LLM call" };

function tierOf(s: Span): Tier {
  if (s.kind === "llm") return "llm";
  if (s.service === "gateway") return "gateway";
  if (s.service.startsWith("mcp")) return "mcp";
  return "agent";
}

interface Row {
  span: Span;
  depth: number;
}

function flatten(spans: Span[]): Row[] {
  const ids = new Set(spans.map((s) => s.span_id));
  const kids = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of spans) {
    if (s.parent_id && ids.has(s.parent_id)) {
      const k = kids.get(s.parent_id) || [];
      k.push(s);
      kids.set(s.parent_id, k);
    } else roots.push(s);
  }
  const out: Row[] = [];
  const walk = (s: Span, depth: number) => {
    out.push({ span: s, depth });
    (kids.get(s.span_id) || []).sort((a, b) => a.start - b.start).forEach((c) => walk(c, depth + 1));
  };
  roots.sort((a, b) => a.start - b.start).forEach((r) => walk(r, 0));
  return out;
}

function Waterfall({ id }: { id: string }) {
  const { data, error, loading, reload } = useApi<Span[]>(`/api/traces/${encodeURIComponent(id)}`);
  const [sel, setSel] = useState<string | null>(null);
  const rows = useMemo(() => flatten(data || []), [data]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!rows.length) return <Empty>No spans recorded for this trace.</Empty>;

  const t0 = Math.min(...rows.map((r) => r.span.start));
  const t1 = Math.max(...rows.map((r) => r.span.end));
  const total = Math.max(t1 - t0, 1e-6);
  const services = Array.from(new Set(rows.map((r) => r.span.service)));
  const tiers = Array.from(new Set(rows.map((r) => tierOf(r.span))));
  const errors = rows.filter((r) => r.span.status === "error").length;
  const selected = rows.find((r) => r.span.span_id === sel)?.span;
  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="waterfall">
      <div className="meta-row">
        <span className="mono small">{id}</span>
        <span className="small">{rows.length} spans</span>
        <span className="small">{(total * 1000).toFixed(1)} ms</span>
        <span className="small">{services.length} services</span>
        {errors > 0 && <Pill tone="bad">{errors} errors</Pill>}
        <span className="small muted">started {dateTime(t0)}</span>
      </div>
      <div className="legend">
        {tiers.map((t) => (
          <span key={t} className="legend-item">
            <span className={`swatch tier-${t}`} /> {TIER_LABEL[t]}
          </span>
        ))}
        <span className="legend-item">
          <span className="swatch swatch-err" /> error
        </span>
      </div>
      <div className="wf">
        <div className="wf-row wf-axis">
          <div className="wf-label" />
          <div className="wf-track">
            {ticks.map((t) => (
              <span key={t} className="wf-tick" style={{ left: `${t * 100}%` }}>
                {(t * total * 1000).toFixed(0)}ms
              </span>
            ))}
          </div>
        </div>
        {rows.map(({ span: s, depth }) => {
          const left = ((s.start - t0) / total) * 100;
          const width = Math.max(((s.end - s.start) / total) * 100, 0.4);
          const tier = tierOf(s);
          return (
            <button key={s.span_id} className={`wf-row ${sel === s.span_id ? "active" : ""} ${s.status === "error" ? "wf-err" : ""}`} onClick={() => setSel(sel === s.span_id ? null : s.span_id)}>
              <div className="wf-label" style={{ paddingLeft: depth * 14 + 6 }} title={s.name}>
                <span className="wf-name">{s.name}</span>
                <span className="wf-svc">{s.service}</span>
              </div>
              <div className="wf-track">
                {ticks.slice(1, -1).map((t) => (
                  <span key={t} className="wf-grid" style={{ left: `${t * 100}%` }} />
                ))}
                <span className={`wf-bar tier-${tier} ${s.status === "error" ? "bar-err" : ""}`} style={{ left: `${left}%`, width: `${width}%` }} />
                <span className="wf-dur" style={{ left: `${Math.min(left + width, 88)}%` }}>
                  {(s.duration_ms ?? (s.end - s.start) * 1000).toFixed(1)}ms
                </span>
              </div>
            </button>
          );
        })}
      </div>
      {selected && (
        <div className="span-detail">
          <div className="meta-row">
            <strong>{selected.name}</strong>
            <StatusPill status={selected.status} />
            <Pill>{selected.kind || "span"}</Pill>
            <span className="small">{selected.service}</span>
            <span className="small muted">
              +{((selected.start - t0) * 1000).toFixed(1)}ms, {(selected.duration_ms ?? 0).toFixed(1)}ms
            </span>
            <span className="mono small muted">span {selected.span_id} parent {selected.parent_id || "-"}</span>
          </div>
          <Json value={selected.attrs} />
        </div>
      )}
    </div>
  );
}

function TraceList({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const [limit, setLimit] = useState(50);
  const [hideReads, setHideReads] = useState(true);
  const { data, error, loading, reload } = useApi<TraceSummary[]>(`/api/traces?limit=${limit}`);
  const rows = (data || []).filter((t) => !hideReads || t.spans > 2 || t.trace_id === selected);
  return (
    <Card
      pad={false}
      title="Recent traces"
      actions={
        <>
          <label className="small check">
            <input type="checkbox" checked={hideReads} onChange={(e) => setHideReads(e.target.checked)} /> hide simple page reads
          </label>
          <select value={limit} onChange={(e) => setLimit(Number(e.target.value))} aria-label="Limit">
            {[50, 100, 200].map((n) => (
              <option key={n} value={n}>
                last {n}
              </option>
            ))}
          </select>
          <button className="btn btn-sm" onClick={reload}>
            Refresh
          </button>
        </>
      }
    >
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>No traces.</Empty>
      ) : (
        <div className="scroll-y">
          <table className="table table-compact">
            <thead>
              <tr>
                <th>Root</th>
                <th>Services</th>
                <th className="num">Spans</th>
                <th className="num">Err</th>
                <th className="num">Duration</th>
                <th className="num">LLM</th>
                <th className="num">Cost</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.trace_id} className={`clickable ${t.trace_id === selected ? "row-sel" : ""} ${t.errors ? "row-bad" : ""}`} onClick={() => onSelect(t.trace_id)}>
                  <td>
                    <div className="mono small">{t.root}</div>
                    <div className="mono tiny muted">{t.trace_id.slice(0, 12)}</div>
                  </td>
                  <td className="small">{t.services.join(", ")}</td>
                  <td className="num">{t.spans}</td>
                  <td className={`num ${t.errors ? "bad-text" : "muted"}`}>{t.errors}</td>
                  <td className="num">{t.duration_ms.toFixed(0)}ms</td>
                  <td className="num">{t.llm_calls}</td>
                  <td className="num">${t.cost_usd.toFixed(4)}</td>
                  <td className="small" title={dateTime(t.start)}>{ago(t.start)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Audit() {
  const { user } = useSession();
  const allowed = user?.role === "admin" || user?.role === "manager";
  const { data, error, status, loading, reload } = useApi<AuditRow[]>(allowed ? "/api/audit" : null);
  const [server, setServer] = useState("");
  const [access, setAccess] = useState("");
  if (!allowed || status === 403)
    return <Notice tone="warn">The audit log is restricted to managers and admins. You are signed in as {user?.role}.</Notice>;
  const rows = (data || []).filter((r) => (!server || r.server === server) && (!access || r.access === access));
  const servers = Array.from(new Set((data || []).map((r) => r.server))).sort();
  return (
    <Card
      pad={false}
      title={<>MCP audit log <span className="small muted">every tool call, newest first</span></>}
      actions={
        <>
          <select value={server} onChange={(e) => setServer(e.target.value)} aria-label="Server">
            <option value="">All servers</option>
            {servers.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select value={access} onChange={(e) => setAccess(e.target.value)} aria-label="Access">
            <option value="">Read + write</option>
            <option value="read">Read</option>
            <option value="write">Write</option>
          </select>
          <button className="btn btn-sm" onClick={reload}>
            Refresh
          </button>
        </>
      }
    >
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>No audit rows.</Empty>
      ) : (
        <div className="scroll-y">
          <table className="table table-compact">
            <thead>
              <tr>
                <th>Time</th>
                <th>Server</th>
                <th>Tool</th>
                <th>Access</th>
                <th>Caller</th>
                <th>User</th>
                <th>OK</th>
                <th>Approval</th>
                <th>Args</th>
                <th>Trace</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.server}-${r.id}-${i}`} className={!r.ok ? "row-bad" : r.access === "write" ? "row-warn" : ""}>
                  <td className="small mono">{timeOnly(r.ts)}</td>
                  <td className="mono">{r.server}</td>
                  <td className="mono">{r.tool}</td>
                  <td>
                    <span className={`perm ${r.access === "write" ? "perm-w" : "perm-r"}`}>{r.access === "write" ? "W" : "R"}</span>
                  </td>
                  <td>{r.caller}</td>
                  <td>{r.user_name || "-"}</td>
                  <td>{r.ok ? <StatusPill status="ok" /> : <StatusPill status="error" label={r.error || "error"} />}</td>
                  <td className="mono small">{r.approval_id || "-"}</td>
                  <td className="mono tiny args" title={r.args}>
                    {r.args}
                  </td>
                  <td>{r.trace_id ? <Link className="link mono small" href={`/traces?id=${r.trace_id}`}>{r.trace_id.slice(0, 6)}</Link> : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function TracesInner() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const selected = params.get("id");
  const [tab, setTab] = useState<"traces" | "audit">(params.get("tab") === "audit" ? "audit" : "traces");
  useEffect(() => {
    if (selected) setTab("traces");
  }, [selected]);
  const select = (id: string) => router.replace(`${pathname}?id=${encodeURIComponent(id)}`, { scroll: false });
  return (
    <>
      <PageHeader title="Traces & Audit" subtitle="Distributed traces across gateway, agents, MCP servers and LLM calls, plus the MCP tool audit log." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "traces", label: "Traces" }, { id: "audit", label: "Audit log" }]} />
      {tab === "traces" ? (
        <div className="split split-wide">
          <TraceList selected={selected} onSelect={select} />
          <Card title="Waterfall">{selected ? <Waterfall id={selected} /> : <Empty>Select a trace to see its span timeline.</Empty>}</Card>
        </div>
      ) : (
        <Audit />
      )}
    </>
  );
}

export default function TracesPage() {
  return (
    <Suspense fallback={<Loading />}>
      <TracesInner />
    </Suspense>
  );
}
