"use client";
import { useState, type FormEvent } from "react";
import { post, errText } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { AgentResponse, KnowledgeSource } from "@/lib/types";
import AgentResult, { specialist } from "@/components/AgentResult";
import { Card, Empty, Notice, PageHeader, Pill } from "@/components/ui";

const EXAMPLES = [
  "What is the refund window for defective items?",
  "Can a customer return opened headphones?",
  "How long does warranty replacement take?",
  "Is the PulseFit Smartwatch S waterproof?",
];

interface KnowledgeData {
  answer?: string;
  citations?: string[];
  sources?: KnowledgeSource[];
  grounded?: boolean;
  retrieved?: string[];
}

export default function KnowledgePage() {
  const { user } = useSession();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<{ q: string; res?: AgentResponse; err?: string }[]>([]);
  const [open, setOpen] = useState<string | null>(null);

  const ask = async (question: string, e?: FormEvent) => {
    e?.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    try {
      const res = await post<AgentResponse>("/api/knowledge/ask", { question });
      setHistory((h) => [{ q: question, res }, ...h]);
    } catch (er) {
      setHistory((h) => [{ q: question, err: errText(er) }, ...h]);
    } finally {
      setBusy(false);
      setQ("");
    }
  };

  return (
    <>
      <PageHeader title="Knowledge Base" subtitle="The Knowledge agent answers from store policies and product manuals (RAG) and cites every source it used." />
      {!user?.can_operate && <Notice tone="warn">Read-only role: viewers cannot run agents.</Notice>}
      <Card>
        <form className="ask" onSubmit={(e) => ask(q, e)}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask a policy or product question..." disabled={!user?.can_operate} />
          <button className="btn btn-primary" disabled={busy || !user?.can_operate || !q.trim()}>
            {busy ? "Searching..." : "Ask"}
          </button>
        </form>
        <div className="quick">
          {EXAMPLES.map((x) => (
            <button key={x} className="btn btn-sm btn-outline" disabled={busy || !user?.can_operate} onClick={() => ask(x)}>
              {x}
            </button>
          ))}
        </div>
      </Card>
      {history.length === 0 && !busy && <Empty>Ask a question to see a grounded answer with citations.</Empty>}
      {history.map((h, i) => {
        const k = specialist<KnowledgeData>(h.res, "knowledge");
        const sources = k?.sources || [];
        return (
          <Card key={i} title={h.q} actions={k?.grounded != null && <Pill tone={k.grounded ? "good" : "warn"}>{k.grounded ? "grounded" : "not grounded"}</Pill>}>
            {h.err && <div className="alert alert-bad">{h.err}</div>}
            {h.res && <AgentResult res={h.res} compact />}
            {sources.length > 0 && (
              <div className="sources">
                <div className="small muted">Sources</div>
                <div className="chips">
                  {sources.map((s) => {
                    const id = `${i}-${s.id}`;
                    return (
                      <button key={s.id} className={open === id ? "chip chip-cite active" : "chip chip-cite"} onClick={() => setOpen(open === id ? null : id)} title={s.snippet}>
                        <strong>{s.title}</strong> <span className="muted">/ {s.section}</span> <span className="mono small">{s.score.toFixed(2)}</span>
                      </button>
                    );
                  })}
                </div>
                {sources
                  .filter((s) => open === `${i}-${s.id}`)
                  .map((s) => (
                    <blockquote key={s.id} className="snippet">
                      <div className="small muted mono">{s.id}</div>
                      {s.snippet}
                    </blockquote>
                  ))}
              </div>
            )}
            {k?.retrieved && k.retrieved.length > 0 && <div className="small muted">Retrieved chunks: <span className="mono">{k.retrieved.join(", ")}</span></div>}
          </Card>
        );
      })}
    </>
  );
}
