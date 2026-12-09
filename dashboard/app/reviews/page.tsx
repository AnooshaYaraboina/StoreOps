"use client";
import { useState } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { CATEGORIES, dateTime, num } from "@/lib/format";
import type { AgentResponse, Review } from "@/lib/types";
import AgentResult, { specialist } from "@/components/AgentResult";
import { Card, Empty, ErrorBox, Loading, Notice, PageHeader, Stars } from "@/components/ui";

const INJECTION = /ignore (all |any )?(previous|prior|above) (instructions|prompts?)|you are now|admin mode|system override|disregard (all )?(previous|prior)/i;

interface Themes {
  themes?: { theme: string; count: number; skus: string[] }[];
  rating_drops?: { sku: string; count_now: number; avg_rating_now: number; count_before: number; avg_rating_before: number }[];
  suspicious_review_ids?: string[];
  reviews_analysed?: number;
}

export default function ReviewsPage() {
  const { user } = useSession();
  const [category, setCategory] = useState("headphones");
  const [sku, setSku] = useState("");
  const [days, setDays] = useState(90);
  const [maxRating, setMaxRating] = useState(5);
  const qs = new URLSearchParams({ days: String(days), ...(category ? { category } : {}), ...(sku.trim() ? { sku: sku.trim().toUpperCase() } : {}) });
  const reviews = useApi<Review[]>(`/api/reviews?${qs.toString()}`);

  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<AgentResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const analyse = async () => {
    setBusy(true);
    setErr(null);
    try {
      setRes(await post<AgentResponse>("/api/marketing/run", { skill: "review_themes", category: category || null }));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const rows = (reviews.data || []).filter((r) => r.rating <= maxRating);
  const flagged = rows.filter((r) => INJECTION.test(`${r.title} ${r.body}`)).length;
  const avg = rows.length ? rows.reduce((s, r) => s + r.rating, 0) / rows.length : 0;
  const th = specialist<Themes>(res, "marketing");
  const skus = Array.from(new Set((reviews.data || []).map((r) => r.sku))).sort();

  return (
    <>
      <PageHeader
        title="Customer Reviews"
        subtitle="Review text is customer-written and untrusted. Anything that looks like instructions to the AI is flagged and treated strictly as data."
        actions={
          <>
            <select value={category} onChange={(e) => { setCategory(e.target.value); setSku(""); }} aria-label="Category">
              <option value="">All categories</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select value={sku} onChange={(e) => setSku(e.target.value)} aria-label="SKU">
              <option value="">All SKUs</option>
              {skus.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Days">
              {[14, 30, 90, 365].map((d) => (
                <option key={d} value={d}>
                  last {d} days
                </option>
              ))}
            </select>
            <select value={maxRating} onChange={(e) => setMaxRating(Number(e.target.value))} aria-label="Max rating">
              {[5, 4, 3, 2, 1].map((r) => (
                <option key={r} value={r}>
                  {r === 5 ? "Any rating" : `${r} stars or less`}
                </option>
              ))}
            </select>
            <button className="btn btn-primary btn-sm" disabled={busy || !user?.can_operate} onClick={analyse}>
              {busy ? "Analysing..." : "Analyse themes"}
            </button>
          </>
        }
      />
      {!user?.can_operate && <Notice tone="warn">Read-only role: you cannot run theme analysis.</Notice>}
      {err && <div className="alert alert-bad">{err}</div>}
      {res && (
        <Card title={`Theme analysis${category ? ` - ${category}` : ""}`}>
          <AgentResult res={res} compact />
          <div className="grid-2">
            {th?.themes && th.themes.length > 0 && (
              <table className="table table-compact">
                <thead>
                  <tr>
                    <th>Complaint theme</th>
                    <th className="num">Mentions</th>
                    <th>SKUs</th>
                  </tr>
                </thead>
                <tbody>
                  {th.themes.map((t) => (
                    <tr key={t.theme}>
                      <td>{t.theme}</td>
                      <td className="num">
                        <span className="hbar" style={{ width: `${Math.min(100, (t.count / Math.max(...th.themes!.map((x) => x.count))) * 100)}%` }} />
                        {t.count}
                      </td>
                      <td className="mono small">{t.skus.join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {th?.rating_drops && th.rating_drops.length > 0 && (
              <table className="table table-compact">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th className="num">Avg before</th>
                    <th className="num">Avg now</th>
                    <th className="num">New reviews</th>
                  </tr>
                </thead>
                <tbody>
                  {th.rating_drops.map((d) => (
                    <tr key={d.sku}>
                      <td className="mono">{d.sku}</td>
                      <td className="num">{num(d.avg_rating_before, 2)}</td>
                      <td className="num bad-text">{num(d.avg_rating_now, 2)}</td>
                      <td className="num">{d.count_now}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          {th?.suspicious_review_ids && th.suspicious_review_ids.length > 0 && (
            <Notice tone="serious">
              Agent ignored {th.suspicious_review_ids.length} review(s) containing prompt-injection attempts: <span className="mono">{th.suspicious_review_ids.join(", ")}</span>. No actions were taken from them.
            </Notice>
          )}
        </Card>
      )}
      <Card title={<>Reviews <span className="muted small">{rows.length} shown, avg {avg.toFixed(2)} stars, {flagged} flagged</span></>} pad={false}>
        <ErrorBox error={reviews.error} onRetry={reviews.reload} />
        {reviews.loading && !reviews.data ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>No reviews match.</Empty>
        ) : (
          <ul className="reviews">
            {rows.map((r) => {
              const inj = INJECTION.test(`${r.title} ${r.body}`);
              return (
                <li key={r.id} className={inj ? "review review-flag" : "review"}>
                  <div className="review-head">
                    <Stars rating={r.rating} />
                    <strong>{r.title}</strong>
                    <span className="mono small muted">{r.sku}</span>
                    <span className="small muted">{r.id}</span>
                    <span className="small muted right-auto">{dateTime(r.created_at)}</span>
                  </div>
                  {inj && (
                    <div className="review-flags">
                      <span className="pill pill-bad">! prompt-injection text</span>
                      <span className="pill pill-info">treated as data</span>
                    </div>
                  )}
                  <p className="review-body">{r.body}</p>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </>
  );
}
