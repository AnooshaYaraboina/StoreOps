"use client";
import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/lib/session";
import { timeOnly } from "@/lib/format";
import type { StoreEvent } from "@/lib/types";
import type { Tone } from "./ui";

function kindTone(kind: string): Tone {
  if (kind.startsWith("approval.")) return "warn";
  if (kind === "action.executed") return "good";
  if (kind.startsWith("system.")) return "bad";
  if (kind === "a2a.retry") return "serious";
  if (kind.startsWith("a2a.")) return "accent";
  if (kind.startsWith("chat.") || kind === "command.plan") return "info";
  return "neutral";
}

function s(v: unknown): string {
  if (v == null) return "";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function describe(ev: StoreEvent): string {
  const d = ev.data || {};
  switch (ev.kind) {
    case "task.state":
      return `${s(d.agent)} task ${s(d.task_id).slice(0, 8)} -> ${s(d.state)}`;
    case "tool.call":
      return `${s(d.agent || "")} -> ${s(d.server)}.${s(d.tool)}${d.ok === false ? " FAILED" : ""}`;
    case "a2a.delegate":
      return `${s(d.source)} -> ${s(d.target || d.agent)}`;
    case "a2a.retry":
      return `retry ${s(d.agent)} attempt ${s(d.attempt)}: ${s(d.error)}`;
    case "approval.requested":
    case "approval.created":
      return `${s(d.approval_id)} ${s(d.title)}`;
    case "approval.decided":
      return `${s(d.approval_id)} ${s(d.decision)} by ${s(d.by)} -> ${s(d.status)}`;
    case "action.executed":
      return `${s(d.agent)} executed ${d.server ? s(d.server) + "." : ""}${s(d.tool)} ${d.ok === false ? "FAILED" : "ok"}`;
    case "command.plan":
      return `plan: ${s(d.route)}${d.reason ? ` - ${s(d.reason)}` : ""}`;
    case "chat.request":
      return `${s(d.user)}: ${s(d.message)}`;
    case "chat.response":
      return `route ${s(d.route)} in ${s(d.latency_ms)} ms`;
    case "system.kill_switch":
      return `kill switch ${d.enabled ? "ON" : "OFF"} by ${s(d.by)}`;
    case "system.chaos":
      return `${s(d.agent)} outage ${d.down ? "simulated" : "cleared"}`;
    default: {
      const txt = Object.entries(d)
        .slice(0, 4)
        .map(([k, v]) => `${k}=${s(v)}`)
        .join(" ");
      return txt.length > 160 ? txt.slice(0, 160) + "..." : txt;
    }
  }
}

export default function EventFeed({ limit = 40, filter }: { limit?: number; filter?: (ev: StoreEvent) => boolean }) {
  const { events, connected } = useSession();
  const [hideTools, setHideTools] = useState(false);
  const shown = events.filter((e) => (!filter || filter(e)) && (!hideTools || e.kind !== "tool.call")).slice(0, limit);
  return (
    <div className="feed">
      <div className="feed-bar">
        <span className={connected ? "live live-on" : "live"}>{connected ? "Live" : "Connecting..."}</span>
        <label className="small muted check">
          <input type="checkbox" checked={hideTools} onChange={(e) => setHideTools(e.target.checked)} /> hide tool calls
        </label>
      </div>
      {shown.length === 0 && <div className="empty">No activity yet.</div>}
      <ul className="feed-list">
        {shown.map((ev, i) => (
          <li key={ev.id || `${ev.ts}-${i}`} className="feed-item">
            <span className="feed-time mono">{timeOnly(ev.ts)}</span>
            <span className={`pill pill-${kindTone(ev.kind)} feed-kind`}>{ev.kind}</span>
            <span className="feed-svc">{ev.service}</span>
            <span className="feed-text">
              {describe(ev)}
              {(ev.kind === "approval.created" || ev.kind === "approval.requested") && typeof ev.data?.approval_id === "string" && (
                <>
                  {" "}
                  <Link className="link" href={`/approvals?id=${ev.data.approval_id}`}>
                    open
                  </Link>
                </>
              )}
            </span>
            {ev.trace_id && (
              <Link className="feed-trace mono link" href={`/traces?id=${ev.trace_id}`}>
                {ev.trace_id.slice(0, 6)}
              </Link>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
