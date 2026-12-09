"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { post, errText } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { AgentResponse } from "@/lib/types";
import AgentResult from "@/components/AgentResult";
import { Card, Notice, PageHeader } from "@/components/ui";

const DEMO_PROMPTS = [
  "Why did headphone sales drop?",
  "Process ticket T-1001",
  "Run the stock check",
  "What are customers complaining about in headphone reviews?",
  "What is the refund window for defective items?",
];

type Turn = { id: number; role: "user"; text: string } | { id: number; role: "agent"; res: AgentResponse } | { id: number; role: "error"; text: string };

const SID_KEY = "storeops.chat.session";
const LOG_KEY = "storeops.chat.log";

function newSessionId() {
  return `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function CommandPage() {
  const { user } = useSession();
  const [sessionId, setSessionId] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const canOperate = !!user?.can_operate;

  useEffect(() => {
    let sid = "";
    try {
      sid = window.sessionStorage.getItem(SID_KEY) || "";
      const log = window.sessionStorage.getItem(LOG_KEY);
      if (log) setTurns(JSON.parse(log) as Turn[]);
    } catch {
      /* storage unavailable */
    }
    if (!sid) {
      sid = newSessionId();
      try {
        window.sessionStorage.setItem(SID_KEY, sid);
      } catch {
        /* ignore */
      }
    }
    setSessionId(sid);
  }, []);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(LOG_KEY, JSON.stringify(turns.slice(-40)));
    } catch {
      /* ignore */
    }
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  const send = async (text: string) => {
    const msg = text.trim();
    if (!msg || busy) return;
    setInput("");
    setBusy(true);
    setTurns((t) => [...t, { id: Date.now(), role: "user", text: msg }]);
    try {
      const res = await post<AgentResponse>("/api/chat", { message: msg, session_id: sessionId || undefined });
      setTurns((t) => [...t, { id: Date.now() + 1, role: "agent", res }]);
    } catch (e) {
      setTurns((t) => [...t, { id: Date.now() + 1, role: "error", text: errText(e) }]);
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(input);
  };

  const reset = () => {
    const sid = newSessionId();
    setSessionId(sid);
    setTurns([]);
    try {
      window.sessionStorage.setItem(SID_KEY, sid);
      window.sessionStorage.removeItem(LOG_KEY);
    } catch {
      /* ignore */
    }
  };

  return (
    <>
      <PageHeader
        title="Command Center"
        subtitle={<>Ask the Command agent anything - it plans, delegates to specialist agents over A2A and merges their answers. Session <span className="mono">{sessionId || "-"}</span> keeps follow-up memory.</>}
        actions={<button className="btn btn-sm" onClick={reset}>New conversation</button>}
      />
      {!canOperate && <Notice tone="warn">Your role ({user?.role}) is read-only: viewers cannot run agents.</Notice>}
      <div className="quick">
        {DEMO_PROMPTS.map((p) => (
          <button key={p} className="btn btn-sm btn-outline" disabled={busy || !canOperate} onClick={() => send(p)}>
            {p}
          </button>
        ))}
      </div>
      <Card className="chat-card" pad={false}>
        <div className="chat-log">
          {turns.length === 0 && <div className="empty">Pick a demo prompt above or type a question below.</div>}
          {turns.map((t) =>
            t.role === "user" ? (
              <div key={t.id} className="msg msg-user">
                <div className="msg-who">{user?.username}</div>
                <div className="msg-body">{t.text}</div>
              </div>
            ) : t.role === "agent" ? (
              <div key={t.id} className="msg msg-agent">
                <div className="msg-who">Command agent</div>
                <div className="msg-body">
                  <AgentResult res={t.res} />
                </div>
              </div>
            ) : (
              <div key={t.id} className="msg msg-agent">
                <div className="msg-who">Command agent</div>
                <div className="msg-body">
                  <div className="alert alert-bad">{t.text}</div>
                </div>
              </div>
            ),
          )}
          {busy && (
            <div className="msg msg-agent">
              <div className="msg-who">Command agent</div>
              <div className="msg-body loading">
                <span className="spinner" aria-hidden /> planning and delegating...
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>
        <form className="chat-input" onSubmit={onSubmit}>
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={canOperate ? "Ask the store..." : "Read-only role"} disabled={!canOperate} />
          <button className="btn btn-primary" disabled={busy || !canOperate || !input.trim()} type="submit">
            Send
          </button>
        </form>
      </Card>
    </>
  );
}
