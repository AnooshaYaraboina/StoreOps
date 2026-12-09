import type { ReactNode } from "react";
import { pretty } from "@/lib/format";

export type Tone = "neutral" | "good" | "warn" | "serious" | "bad" | "info" | "accent";

const STATUS_TONE: Record<string, Tone> = {
  up: "good", ok: "good", completed: "good", executed: "good", resolved: "good", delivered: "good", published: "good",
  placed: "info", shipped: "info", working: "info", submitted: "info", executing: "info", open: "warn",
  pending: "warn", "input-required": "warn", "auth-required": "warn", draft: "warn", low: "good",
  medium: "warn", high: "bad", escalated: "serious", refunded: "serious", rejected: "neutral", canceled: "neutral",
  failed: "bad", error: "bad", down: "bad", unreachable: "bad", unavailable: "bad",
};

export function toneFor(status: string | null | undefined): Tone {
  return STATUS_TONE[(status || "").toLowerCase()] || "neutral";
}

export function Pill({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`pill pill-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function StatusPill({ status, label }: { status: string | null | undefined; label?: string }) {
  const tone = toneFor(status);
  const icon = tone === "good" ? "✓" : tone === "bad" ? "✕" : tone === "warn" || tone === "serious" ? "!" : "•";
  return (
    <Pill tone={tone}>
      <span aria-hidden className="pill-icon">{icon}</span>
      {label ?? status ?? "-"}
    </Pill>
  );
}

export function RiskBadge({ risk }: { risk: string | null | undefined }) {
  return <StatusPill status={risk} label={`${risk || "unknown"} risk`} />;
}

export function Card({ title, actions, children, className, pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`card ${className || ""}`}>
      {(title || actions) && (
        <header className="card-head">
          <h2>{title}</h2>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className={pad ? "card-body" : "card-body nopad"}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: string | null | undefined; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div className="alert alert-bad" role="alert">
      <span>{error}</span>
      {onRetry && (
        <button className="btn btn-sm" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return <div className={`alert alert-${tone}`}>{children}</div>;
}

export function Loading({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="loading">
      <span className="spinner" aria-hidden />
      {label}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} className={value === t.id ? "tab active" : "tab"} onClick={() => onChange(t.id)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Stars({ rating }: { rating: number }) {
  const r = Math.max(0, Math.min(5, Math.round(rating)));
  return (
    <span className="stars" aria-label={`${rating} out of 5 stars`} title={`${rating} / 5`}>
      <span className="stars-on">{"★".repeat(r)}</span>
      <span className="stars-off">{"★".repeat(5 - r)}</span>
    </span>
  );
}

export function Json({ value }: { value: unknown }) {
  return <pre className="json">{pretty(value)}</pre>;
}

export function Kpi({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone }) {
  return (
    <div className={`kpi ${tone ? `kpi-${tone}` : ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

export function Delta({ value, invert = false }: { value: number | null | undefined; invert?: boolean }) {
  if (value == null) return <span className="muted">-</span>;
  const good = invert ? value < 0 : value > 0;
  const cls = value === 0 ? "delta" : good ? "delta delta-up" : "delta delta-down";
  return (
    <span className={cls}>
      {value > 0 ? "▲" : value < 0 ? "▼" : ""} {value > 0 ? "+" : ""}
      {value.toFixed(1)}%
    </span>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
    </label>
  );
}
