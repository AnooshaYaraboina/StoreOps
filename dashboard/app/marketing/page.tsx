"use client";
import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLiveEvents, useSession } from "@/lib/session";
import { CATEGORIES, dateTime, money } from "@/lib/format";
import type { AgentResponse, OutboxEmail, Product } from "@/lib/types";
import AgentResult, { specialist } from "@/components/AgentResult";
import { Card, Empty, ErrorBox, Field, Loading, Notice, PageHeader, Pill, StatusPill } from "@/components/ui";

function useRun() {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<AgentResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (body: Record<string, unknown>) => {
    setBusy(true);
    setErr(null);
    setRes(null);
    try {
      setRes(await post<AgentResponse>("/api/marketing/run", body));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return { busy, res, err, run };
}

export default function MarketingPage() {
  const { user } = useSession();
  const products = useApi<Product[]>("/api/products");
  const outbox = useApi<OutboxEmail[]>("/api/outbox");
  const [sku, setSku] = useState("");
  const [category, setCategory] = useState("chargers");
  const desc = useRun();
  const camp = useRun();
  const [openMail, setOpenMail] = useState<number | null>(null);
  useLiveEvents(["approval.decided"], () => {
    outbox.reload();
    products.reload();
  });

  useEffect(() => {
    if (!sku && products.data?.length) setSku(products.data.find((p) => p.sku.startsWith("HP-200"))?.sku || products.data[0].sku);
  }, [products.data, sku]);

  const product = products.data?.find((p) => p.sku === sku);
  const descData = specialist<{ old?: string; new?: string; description?: string }>(desc.res, "marketing");
  const campData = specialist<{ subject?: string; body?: string }>(camp.res, "marketing");
  const canRun = !!user?.can_operate;

  return (
    <>
      <PageHeader title="Marketing Studio" subtitle="The Marketing agent drafts product copy and campaign emails. Nothing is published or sent until a manager approves it." />
      {!canRun && <Notice tone="warn">Read-only role: viewers cannot run the Marketing agent.</Notice>}
      <div className="grid-2">
        <Card title="Product description">
          <ErrorBox error={products.error} onRetry={products.reload} />
          <div className="form-row">
            <Field label="Product">
              <select value={sku} onChange={(e) => setSku(e.target.value)}>
                {(products.data || []).map((p) => (
                  <option key={p.sku} value={p.sku}>
                    {p.sku} - {p.name}
                  </option>
                ))}
              </select>
            </Field>
            <button className="btn btn-primary" disabled={!canRun || desc.busy || !sku} onClick={() => desc.run({ skill: "draft_description", sku })}>
              {desc.busy ? "Drafting..." : "Draft new description"}
            </button>
          </div>
          {product && (
            <div className="product-meta">
              <div className="meta-row">
                <Pill>{product.category}</Pill>
                <span>{money(product.price, 2)}</span>
                <StatusPill status={product.status} />
                <span className="small muted">updated {dateTime(product.updated_at)}</span>
                {product.approval_id && <Link className="link mono small" href={`/approvals?id=${product.approval_id}`}>{product.approval_id}</Link>}
              </div>
              <div className="small muted">Current copy</div>
              <p className="pre-text">{product.description}</p>
            </div>
          )}
          {desc.err && <div className="alert alert-bad">{desc.err}</div>}
          {desc.res && (
            <div className="stack">
              <AgentResult res={desc.res} compact />
              {descData?.new && (
                <div className="diff">
                  <div>
                    <div className="diff-label">Current</div>
                    <pre className="pre-text diff-old">{descData.old}</pre>
                  </div>
                  <div>
                    <div className="diff-label">Proposed</div>
                    <pre className="pre-text diff-new">{descData.new}</pre>
                  </div>
                </div>
              )}
            </div>
          )}
        </Card>
        <Card title="Campaign email">
          <div className="form-row">
            <Field label="Category">
              <select value={category} onChange={(e) => setCategory(e.target.value)}>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </Field>
            <button className="btn btn-primary" disabled={!canRun || camp.busy} onClick={() => camp.run({ skill: "draft_campaign", category })}>
              {camp.busy ? "Drafting..." : "Draft campaign"}
            </button>
          </div>
          {camp.err && <div className="alert alert-bad">{camp.err}</div>}
          {camp.res && (
            <div className="stack">
              <AgentResult res={camp.res} compact />
              {campData?.subject && (
                <div>
                  <div className="letter-head">
                    <span className="muted">Subject:</span> <strong>{campData.subject}</strong>
                  </div>
                  <pre className="pre-text letter">{campData.body}</pre>
                </div>
              )}
            </div>
          )}
          {!camp.res && !camp.busy && <Empty>Pick a category and draft a campaign email; it will be queued for approval.</Empty>}
        </Card>
      </div>
      <Card title={<>Email outbox <span className="muted small">sent only after approval - addresses masked</span></>} pad={false} actions={<button className="btn btn-sm" onClick={outbox.reload}>Refresh</button>}>
        <ErrorBox error={outbox.error} onRetry={outbox.reload} />
        {outbox.loading && !outbox.data ? (
          <Loading />
        ) : (outbox.data || []).length === 0 ? (
          <Empty>No emails sent yet.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Sent</th>
                <th>Kind</th>
                <th>To</th>
                <th>Subject</th>
                <th>By agent</th>
                <th>Approval</th>
              </tr>
            </thead>
            <tbody>
              {outbox.data!.map((m) => (
                <Fragment key={m.id}>
                  <tr className="clickable" onClick={() => setOpenMail(openMail === m.id ? null : m.id)}>
                    <td className="small">{dateTime(m.sent_at)}</td>
                    <td>
                      <Pill tone={m.kind === "customer" ? "info" : m.kind === "supplier" ? "accent" : "neutral"}>{m.kind}</Pill>
                    </td>
                    <td className="mono small">{m.to_addr}</td>
                    <td>{m.subject}</td>
                    <td>{m.sent_by}</td>
                    <td>{m.approval_id ? <Link className="link mono" href={`/approvals?id=${m.approval_id}`} onClick={(e) => e.stopPropagation()}>{m.approval_id}</Link> : "-"}</td>
                  </tr>
                  {openMail === m.id && (
                    <tr className="row-detail">
                      <td colSpan={6}>
                        <pre className="pre-text letter">{m.body}</pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
