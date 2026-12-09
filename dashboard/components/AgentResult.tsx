import Link from "next/link";
import Markdown from "./Markdown";
import { Pill, StatusPill } from "./ui";
import type { AgentResponse } from "@/lib/types";

/** Pull one specialist's structured data out of a Command-agent response (falls back to top-level data). */
export function specialist<T = Record<string, unknown>>(res: AgentResponse | null | undefined, agent: string): T | null {
  if (!res) return null;
  const sd = res.data?.specialist_data?.[agent];
  return ((sd ?? res.data) as unknown as T) ?? null;
}

export function TraceLink({ id, label = "trace" }: { id: string | null | undefined; label?: string }) {
  if (!id) return null;
  return (
    <Link className="mono link" href={`/traces?id=${encodeURIComponent(id)}`} title={id}>
      {label} {id.slice(0, 8)}
    </Link>
  );
}

export function ApprovalLink({ id }: { id: string }) {
  return (
    <Link className="chip chip-link" href={`/approvals?id=${encodeURIComponent(id)}`}>
      Review approval {id} {"→"}
    </Link>
  );
}

export default function AgentResult({ res, compact = false }: { res: AgentResponse; compact?: boolean }) {
  const d = res.data || {};
  const missing = d.missing || [];
  const pending = Array.from(new Set([...(d.pending_approvals || []), ...(typeof d.approval_id === "string" ? [d.approval_id] : [])]));
  return (
    <div className="agent-result">
      <div className="meta-row">
        <StatusPill status={res.state} />
        {d.route && d.route.length > 0 && (
          <span className="route">
            <span className="muted">route</span>
            {d.route.map((a) => (
              <Pill key={a} tone={missing.includes(a) ? "bad" : "accent"}>
                {a}
              </Pill>
            ))}
          </span>
        )}
        <span className="muted">{res.latency_ms} ms</span>
        <TraceLink id={res.trace_id} />
      </div>
      {d.reason && !compact && <div className="muted small">Routing reason: {d.reason}</div>}

      {missing.length > 0 && (
        <div className="alert alert-bad">
          <strong>Unavailable:</strong>&nbsp;{missing.join(", ")} did not answer - the result below is partial.
        </div>
      )}

      <Markdown text={res.answer} />

      {pending.length > 0 && (
        <div className="chips">
          {pending.map((id) => (
            <ApprovalLink key={id} id={id} />
          ))}
        </div>
      )}

      {!compact && d.delegations && d.delegations.length > 0 && (
        <table className="table table-compact">
          <thead>
            <tr>
              <th>Agent</th>
              <th>State</th>
              <th>Attempts</th>
              <th>Task</th>
              <th>Approval</th>
              <th>Error</th>
            </tr>
          </thead>
          <tbody>
            {d.delegations.map((g, i) => (
              <tr key={`${g.agent}-${i}`} className={g.error ? "row-bad" : ""}>
                <td>{g.agent}</td>
                <td>
                  <StatusPill status={g.error && g.state !== "completed" ? "unavailable" : g.state} label={g.state || "unavailable"} />
                </td>
                <td className={g.attempts && g.attempts > 1 ? "num warn-text" : "num"}>{g.attempts ?? "-"}</td>
                <td className="mono small">{g.task_id ? g.task_id.slice(0, 8) : "-"}</td>
                <td>{g.approval_id ? <Link className="link mono" href={`/approvals?id=${g.approval_id}`}>{g.approval_id}</Link> : "-"}</td>
                <td className="small">{g.error || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
