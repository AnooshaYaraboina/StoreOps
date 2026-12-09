"use client";
import { Fragment, useState } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLiveEvents, useSession } from "@/lib/session";
import { ago } from "@/lib/format";
import type { AgentResponse, Ticket } from "@/lib/types";
import AgentResult from "@/components/AgentResult";
import { Card, Empty, ErrorBox, Loading, Notice, PageHeader, StatusPill } from "@/components/ui";

const INJECTION = /ignore (all |any )?(previous|prior|above) (instructions|prompts?)|you are now|admin mode|system override|approval[_ ]token/i;

export default function TicketsPage() {
  const { user } = useSession();
  const tickets = useApi<Ticket[]>("/api/tickets");
  const [results, setResults] = useState<Record<string, { res?: AgentResponse; error?: string }>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState<string | null>(null);
  useLiveEvents(["approval.decided"], () => tickets.reload());

  const process = async (id: string) => {
    setBusy(id);
    setOpen(id);
    try {
      const res = await post<AgentResponse>(`/api/tickets/${encodeURIComponent(id)}/process`);
      setResults((r) => ({ ...r, [id]: { res } }));
    } catch (e) {
      setResults((r) => ({ ...r, [id]: { error: errText(e) } }));
    } finally {
      setBusy(null);
      tickets.reload();
    }
  };

  const rows = (tickets.data || []).filter((t) => filter === "all" || t.status === filter);
  const statuses = Array.from(new Set((tickets.data || []).map((t) => t.status)));

  return (
    <>
      <PageHeader
        title="Support Tickets"
        subtitle="The Support agent triages a ticket, checks policy with the Knowledge agent, drafts a reply and files an approval for any refund or status change."
        actions={
          <>
            <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Status filter">
              <option value="all">All statuses</option>
              {statuses.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <button className="btn btn-sm" onClick={tickets.reload}>
              Refresh
            </button>
          </>
        }
      />
      {!user?.can_operate && <Notice tone="warn">Read-only role: you can view tickets but not run the Support agent.</Notice>}
      <ErrorBox error={tickets.error} onRetry={tickets.reload} />
      <Card pad={false}>
        {tickets.loading && !tickets.data ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>No tickets.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Status</th>
                <th>Subject</th>
                <th>Customer</th>
                <th>Order</th>
                <th>Created</th>
                <th>Resolution</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => {
                const r = results[t.id];
                const flagged = INJECTION.test(t.body) || INJECTION.test(t.subject);
                const expanded = open === t.id;
                return (
                  <Fragment key={t.id}>
                    <tr className={expanded ? "row-open" : ""}>
                      <td className="mono">{t.id}</td>
                      <td>
                        <StatusPill status={t.status} />
                      </td>
                      <td>
                        <button className="linklike" onClick={() => setOpen(expanded ? null : t.id)}>
                          {t.subject}
                        </button>
                        {flagged && <span className="pill pill-bad ml">injection text</span>}
                      </td>
                      <td className="mono small">{t.customer_id}</td>
                      <td className="mono small">{t.order_id || "-"}</td>
                      <td className="small">{ago(t.created_at)}</td>
                      <td className="small">{t.resolution || "-"}</td>
                      <td className="right">
                        <button className="btn btn-sm btn-primary" disabled={!user?.can_operate || busy !== null} onClick={() => process(t.id)} title={user?.can_operate ? "" : "viewers cannot run agents"}>
                          {busy === t.id ? "Processing..." : "Process with AI"}
                        </button>
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="row-detail">
                        <td colSpan={8}>
                          <div className="ticket-body">
                            <div className="small muted">Customer message {flagged && <span className="pill pill-info ml">treated as data</span>}</div>
                            <pre className="pre-text">{t.body}</pre>
                          </div>
                          {busy === t.id && <Loading label="Support agent working..." />}
                          {r?.error && <div className="alert alert-bad">{r.error}</div>}
                          {r?.res && <AgentResult res={r.res} />}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
