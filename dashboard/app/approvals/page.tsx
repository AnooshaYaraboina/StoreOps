"use client";
import { Suspense, useEffect, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { api, post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLiveEvents, useSession } from "@/lib/session";
import { dateTime, ago, money, num, pretty } from "@/lib/format";
import type { Approval, ApprovalDetails, DecideResponse } from "@/lib/types";
import { Card, Empty, ErrorBox, Json, Loading, Notice, PageHeader, Pill, RiskBadge, StatusPill, Tabs } from "@/components/ui";
import { TraceLink } from "@/components/AgentResult";
import Markdown from "@/components/Markdown";

type Tab = "pending" | "history";

const KNOWN_DETAIL_KEYS = new Set([
  "ticket_id", "order_id", "triage", "decision", "amount", "days_since_delivery", "draft_reply", "policy",
  "purchase_orders", "total_cost", "sku", "old", "new", "subject", "body", "injection_flags",
]);

function ArgsTable({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args || {});
  if (!entries.length) return <span className="muted small">no arguments</span>;
  return (
    <table className="kv">
      <tbody>
        {entries.map(([k, v]) => (
          <tr key={k}>
            <th className="mono">{k}</th>
            <td>{typeof v === "string" && v.includes("\n") ? <pre className="pre-text">{v}</pre> : <span className="mono">{typeof v === "string" ? v : pretty(v)}</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function DetailsView({ d }: { d: ApprovalDetails }) {
  const extra = Object.fromEntries(Object.entries(d).filter(([k]) => !KNOWN_DETAIL_KEYS.has(k)));
  return (
    <>
      {d.injection_flags && d.injection_flags.length > 0 && (
        <div className="alert alert-bad">
          <div>
            <strong>Prompt-injection detected.</strong> The customer text contained instructions aimed at the AI. They were treated as data, not commands. Matched patterns:
            <div className="chips">
              {d.injection_flags.map((f) => (
                <code key={f} className="chip chip-bad">
                  {f}
                </code>
              ))}
            </div>
          </div>
        </div>
      )}

      {(d.ticket_id || d.order_id || d.decision || d.amount != null || d.triage) && (
        <div className="detail-block">
          <h3>Case</h3>
          <table className="kv">
            <tbody>
              {d.ticket_id && (<tr><th>Ticket</th><td className="mono">{d.ticket_id}</td></tr>)}
              {d.order_id && (<tr><th>Order</th><td className="mono">{d.order_id}</td></tr>)}
              {d.decision && (<tr><th>Decision</th><td><Pill tone="accent">{d.decision}</Pill></td></tr>)}
              {d.amount != null && (<tr><th>Amount</th><td><strong>{money(d.amount, 2)}</strong></td></tr>)}
              {d.days_since_delivery != null && (<tr><th>Days since delivery</th><td>{d.days_since_delivery}</td></tr>)}
              {d.triage && (
                <tr>
                  <th>Triage</th>
                  <td>
                    <div className="chips">
                      {Object.entries(d.triage).map(([k, v]) => (
                        <span key={k} className="chip">
                          <span className="muted">{k}:</span> {String(v)}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {d.policy && (
        <div className="detail-block">
          <h3>Policy basis</h3>
          <Markdown text={d.policy.answer} />
          {d.policy.citations && d.policy.citations.length > 0 && (
            <div className="chips">
              {d.policy.citations.map((c) => (
                <span key={c} className="chip chip-cite">
                  {c}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {d.draft_reply && (
        <div className="detail-block">
          <h3>Draft reply to customer</h3>
          <pre className="pre-text letter">{d.draft_reply}</pre>
        </div>
      )}

      {d.purchase_orders && (
        <div className="detail-block">
          <h3>Purchase orders</h3>
          <table className="table table-compact">
            <thead>
              <tr>
                <th>SKU</th>
                <th>Product</th>
                <th>Supplier</th>
                <th className="num">On hand</th>
                <th className="num">Days cover</th>
                <th>Stock-out</th>
                <th className="num">Qty</th>
                <th className="num">Cost</th>
              </tr>
            </thead>
            <tbody>
              {d.purchase_orders.map((p) => (
                <tr key={p.sku}>
                  <td className="mono">{p.sku}</td>
                  <td>{p.name}</td>
                  <td>{p.supplier}</td>
                  <td className="num">{num(p.on_hand)}</td>
                  <td className={`num ${(p.days_of_cover ?? 99) < 3 ? "bad-text" : ""}`}>{num(p.days_of_cover, 1)}</td>
                  <td>{p.stockout_date || "-"}</td>
                  <td className="num">{num(p.qty)}</td>
                  <td className="num">{money(p.cost, 2)}</td>
                </tr>
              ))}
            </tbody>
            {d.total_cost != null && (
              <tfoot>
                <tr>
                  <th colSpan={7}>Total</th>
                  <th className="num">{money(d.total_cost, 2)}</th>
                </tr>
              </tfoot>
            )}
          </table>
        </div>
      )}

      {(d.old != null || d.new != null) && (
        <div className="detail-block">
          <h3>Product copy {d.sku && <span className="mono muted">{d.sku}</span>}</h3>
          <div className="diff">
            <div>
              <div className="diff-label">Current</div>
              <pre className="pre-text diff-old">{d.old || "(empty)"}</pre>
            </div>
            <div>
              <div className="diff-label">Proposed</div>
              <pre className="pre-text diff-new">{d.new || "(empty)"}</pre>
            </div>
          </div>
        </div>
      )}

      {(d.subject || d.body) && (
        <div className="detail-block">
          <h3>Campaign email</h3>
          <div className="letter-head">
            <span className="muted">Subject:</span> <strong>{d.subject}</strong>
          </div>
          <pre className="pre-text letter">{d.body}</pre>
        </div>
      )}

      {Object.keys(extra).length > 0 && (
        <details className="detail-block">
          <summary>Other details</summary>
          <Json value={extra} />
        </details>
      )}
    </>
  );
}

function ApprovalDetail({ id, onDecided }: { id: string; onDecided: () => void }) {
  const { user, killSwitch } = useSession();
  const { data: ap, error, loading, reload } = useApi<Approval>(`/api/approvals/${encodeURIComponent(id)}`);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [msg, setMsg] = useState<{ tone: "good" | "bad" | "warn"; text: string } | null>(null);

  useEffect(() => {
    setNote("");
    setMsg(null);
  }, [id]);

  useLiveEvents(["approval."], (ev) => {
    if (ev.data?.approval_id === id) reload();
  });

  if (loading && !ap) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!ap) return null;

  const canApprove = !!user?.can_approve;
  const ownRequest = ap.requested_for === user?.username && user?.role !== "admin";
  const isPending = ap.status === "pending";

  const decide = async (decision: "approve" | "reject") => {
    setBusy(decision);
    setMsg(null);
    try {
      const r = await post<DecideResponse>(`/api/approvals/${encodeURIComponent(ap.id)}/decide`, { decision, note: note || null });
      setMsg({ tone: r.status === "failed" ? "bad" : r.status === "pending" ? "warn" : "good", text: `${ap.id} -> ${r.status}. ${r.outcome?.text || ""}` });
      reload();
      onDecided();
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
      reload();
    } finally {
      setBusy(null);
    }
  };

  let disabledWhy: string | null = null;
  if (!canApprove) disabledWhy = `Your role (${user?.role}) cannot approve or reject - only managers and admins can.`;
  else if (!isPending) disabledWhy = `This approval is already ${ap.status}.`;
  else if (ownRequest) disabledWhy = "Four-eyes rule: you requested this action, so another manager must decide it.";

  return (
    <div className="approval-detail">
      <div className="ap-head">
        <div>
          <div className="mono muted small">{ap.id}</div>
          <h2>{ap.title}</h2>
          <div className="meta-row">
            <StatusPill status={ap.status} />
            <RiskBadge risk={ap.risk} />
            <Pill tone="accent">{ap.agent} agent</Pill>
            <span className="muted small">created {dateTime(ap.created_at)}</span>
            {ap.requested_for && <span className="muted small">requested by {ap.requested_for}</span>}
            <TraceLink id={ap.trace_id} />
          </div>
        </div>
      </div>
      <p className="ap-summary">{ap.summary}</p>

      {ap.details && <DetailsView d={ap.details} />}

      <div className="detail-block">
        <h3>Actions to execute ({ap.actions?.length || 0})</h3>
        <p className="small muted">Approving mints a single-use token for exactly these tool calls with exactly these arguments.</p>
        <ol className="actions">
          {(ap.actions || []).map((a, i) => (
            <li key={i} className="action">
              <div className="action-head">
                <span className="mono action-tool">
                  {a.server}.{a.tool}
                </span>
                <Pill tone="serious">WRITE</Pill>
                {a.label && <span>{a.label}</span>}
              </div>
              <ArgsTable args={a.args} />
            </li>
          ))}
        </ol>
      </div>

      {(ap.decided_by || ap.outcome) && (
        <div className="detail-block">
          <h3>Decision</h3>
          <table className="kv">
            <tbody>
              {ap.decided_by && (<tr><th>Decided by</th><td>{ap.decided_by} {ap.decided_at && <span className="muted small">({dateTime(ap.decided_at)})</span>}</td></tr>)}
              {ap.note && (<tr><th>Note</th><td>{ap.note}</td></tr>)}
              {ap.outcome?.state && (<tr><th>Outcome</th><td><StatusPill status={ap.outcome.state} /></td></tr>)}
              {ap.outcome?.text && (<tr><th>Agent reply</th><td><Markdown text={ap.outcome.text} /></td></tr>)}
            </tbody>
          </table>
          {ap.outcome?.results != null && (
            <details>
              <summary className="small">Tool results</summary>
              <Json value={ap.outcome.results} />
            </details>
          )}
        </div>
      )}

      {msg && <div className={`alert alert-${msg.tone}`}>{msg.text}</div>}

      {isPending && (
        <div className="decide">
          {killSwitch && <Notice tone="bad">Kill switch is ON - approving will be refused (423). Rejecting is still allowed.</Notice>}
          {disabledWhy && <Notice tone="warn">{disabledWhy}</Notice>}
          <textarea placeholder="Note for the audit trail (optional)" value={note} onChange={(e) => setNote(e.target.value)} disabled={!!disabledWhy || !!busy} rows={2} />
          <div className="decide-buttons">
            <button className="btn btn-good" disabled={!!disabledWhy || !!busy} onClick={() => decide("approve")} title={disabledWhy || "Approve and execute"}>
              {busy === "approve" ? "Executing..." : "Approve & execute"}
            </button>
            <button className="btn btn-bad" disabled={!!disabledWhy || !!busy} onClick={() => decide("reject")} title={disabledWhy || "Reject"}>
              {busy === "reject" ? "Rejecting..." : "Reject"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function ApprovalsInner() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const selected = params.get("id");
  const [tab, setTab] = useState<Tab>("pending");
  const [pending, setPending] = useState<Approval[] | null>(null);
  const [history, setHistory] = useState<Approval[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { refreshStatus } = useSession();

  const load = () => {
    api<Approval[]>("/api/approvals?status=pending")
      .then((r) => {
        setPending(r);
        setError(null);
      })
      .catch((e) => setError(errText(e)));
    api<Approval[]>("/api/approvals")
      .then((r) => setHistory(r.filter((a) => a.status !== "pending")))
      .catch((e) => setError(errText(e)));
  };

  useEffect(load, []);
  useLiveEvents(["approval."], load);

  // If the linked approval is not pending, show the history tab.
  useEffect(() => {
    if (selected && history?.some((a) => a.id === selected)) setTab("history");
  }, [selected, history]);

  const select = (id: string) => router.replace(`${pathname}?id=${encodeURIComponent(id)}`, { scroll: false });
  const list = tab === "pending" ? pending : history;

  return (
    <>
      <PageHeader title="Approvals Center" subtitle="Every agent write action waits here for a human. Approving mints single-use tokens bound to the exact tool and arguments." actions={<button className="btn btn-sm" onClick={load}>Refresh</button>} />
      <ErrorBox error={error} onRetry={load} />
      <div className="split">
        <Card pad={false} className="split-list">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "pending", label: <>Pending {pending && <span className="count">{pending.length}</span>}</> },
              { id: "history", label: <>History {history && <span className="count">{history.length}</span>}</> },
            ]}
          />
          {!list && <Loading />}
          {list && list.length === 0 && <Empty>{tab === "pending" ? "Nothing waiting for approval." : "No decided approvals yet."}</Empty>}
          <ul className="ap-list">
            {list?.map((a) => (
              <li key={a.id}>
                <button className={a.id === selected ? "ap-item active" : "ap-item"} onClick={() => select(a.id)}>
                  <div className="ap-item-top">
                    <span className="mono small muted">{a.id}</span>
                    <span className="small muted">{ago(a.created_at)}</span>
                  </div>
                  <div className="ap-item-title">{a.title}</div>
                  <div className="meta-row">
                    <StatusPill status={a.status} />
                    <RiskBadge risk={a.risk} />
                    <span className="small muted">{a.agent}</span>
                    {a.details?.injection_flags && a.details.injection_flags.length > 0 && <span className="pill pill-bad">injection</span>}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <Card className="split-detail">
          {selected ? (
            <ApprovalDetail
              id={selected}
              onDecided={() => {
                load();
                refreshStatus();
              }}
            />
          ) : (
            <Empty>Select an approval to review its actions and details.</Empty>
          )}
        </Card>
      </div>
    </>
  );
}

export default function ApprovalsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ApprovalsInner />
    </Suspense>
  );
}
