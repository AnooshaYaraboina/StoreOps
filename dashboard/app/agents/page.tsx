"use client";
import { useState } from "react";
import { post, errText } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useLiveEvents, useSession } from "@/lib/session";
import type { AgentInfo, McpServer, Permissions, SystemInfo } from "@/lib/types";
import { Card, ErrorBox, Loading, Notice, PageHeader, Pill, StatusPill } from "@/components/ui";

function PermCell({ v }: { v: string }) {
  if (!v || v === "-") return <span className="perm perm-none">-</span>;
  return <span className={`perm ${v.includes("W") ? "perm-w" : "perm-r"}`}>{v}</span>;
}

export default function AgentsPage() {
  const { user, refreshStatus } = useSession();
  const agents = useApi<AgentInfo[]>("/api/agents");
  const mcp = useApi<McpServer[]>("/api/mcp");
  const perms = useApi<Permissions>("/api/permissions");
  const sys = useApi<SystemInfo>("/api/system");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
  const isAdmin = user?.role === "admin";

  useLiveEvents(["system."], (ev) => {
    sys.reload();
    agents.reload();
  });

  const toggleKill = async () => {
    if (!sys.data) return;
    const enabled = !sys.data.kill_switch;
    if (enabled && !window.confirm("Turn the kill switch ON? All agent write actions and approvals will be frozen.")) return;
    setBusy("kill");
    setMsg(null);
    try {
      await post("/api/system/kill-switch", { enabled });
      setMsg({ tone: "good", text: `Kill switch ${enabled ? "ON" : "OFF"}` });
      sys.reload();
      refreshStatus();
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
    } finally {
      setBusy(null);
    }
  };

  // A simulated outage makes the agent's /health return 503, which the gateway reports as "down".
  const isDown = (a: string) => agents.data?.find((x) => x.name === a)?.status === "down";

  const toggleChaos = async (agent: string) => {
    const next = !isDown(agent);
    setBusy(agent);
    setMsg(null);
    try {
      await post("/api/system/chaos", { agent, down: next });
      setMsg({ tone: "good", text: `${agent}: outage ${next ? "simulated" : "cleared"}` });
      agents.reload();
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
    } finally {
      setBusy(null);
    }
  };

  const callers = perms.data?.mcp[0] ? Object.keys(perms.data.mcp[0]).filter((k) => k !== "server") : [];

  return (
    <>
      <PageHeader title="Agents & MCP" subtitle="Six A2A agents, six MCP tool servers, and the permission matrix that decides who may read or write what." actions={<button className="btn btn-sm" onClick={() => { agents.reload(); mcp.reload(); sys.reload(); }}>Refresh</button>} />
      {msg && <div className={`alert alert-${msg.tone}`}>{msg.text}</div>}

      <Card title="System">
        <ErrorBox error={sys.error} onRetry={sys.reload} />
        {sys.data ? (
          <div className="system">
            <div className="sys-grid">
              <div><div className="small muted">LLM provider</div><strong>{sys.data.llm_provider}</strong></div>
              <div><div className="small muted">Model</div><span className="mono">{sys.data.llm_model}</span></div>
              <div><div className="small muted">Request timeout</div>{sys.data.limits.timeout_s}s</div>
              <div><div className="small muted">Max steps</div>{sys.data.limits.max_steps}</div>
              <div><div className="small muted">Max cost / request</div>${sys.data.limits.max_cost_usd}</div>
              <div><div className="small muted">Scheduled stock check</div>{sys.data.stock_check_interval_min > 0 ? `every ${sys.data.stock_check_interval_min} min` : "disabled"}</div>
            </div>
            <div className={sys.data.kill_switch ? "kill kill-on" : "kill"}>
              <div>
                <strong>Kill switch</strong> <StatusPill status={sys.data.kill_switch ? "error" : "ok"} label={sys.data.kill_switch ? "ON" : "off"} />
                <div className="small muted">Freezes every agent write and every approval.</div>
              </div>
              <button className={sys.data.kill_switch ? "btn btn-good" : "btn btn-bad"} disabled={!isAdmin || busy === "kill"} onClick={toggleKill} title={isAdmin ? "" : "only admins can use the kill switch"}>
                {sys.data.kill_switch ? "Release kill switch" : "Engage kill switch"}
              </button>
            </div>
            {!isAdmin && <div className="small muted">Kill switch and outage simulation are admin-only.</div>}
          </div>
        ) : (
          !sys.error && <Loading />
        )}
      </Card>

      <h2 className="section-title">Agents (A2A)</h2>
      <ErrorBox error={agents.error} onRetry={agents.reload} />
      {agents.loading && !agents.data && <Loading />}
      <div className="cards">
        {(agents.data || []).map((a) => (
          <div key={a.name} className={`agent-card ${isDown(a.name) ? "agent-down" : ""}`}>
            <div className="agent-head">
              <div>
                <strong>{a.card?.name || a.name}</strong>
                <div className="mono small muted">{a.url}</div>
              </div>
              <StatusPill status={isDown(a.name) ? "down" : a.status} label={isDown(a.name) ? "outage (simulated)" : a.status} />
            </div>
            <div className="meta-row">
              {a.card?.metadata?.framework && <Pill tone="accent">{a.card.metadata.framework}</Pill>}
              {a.card?.version && <span className="small muted">v{a.card.version}</span>}
              {a.card?.protocolVersion && <span className="small muted">A2A {a.card.protocolVersion}</span>}
            </div>
            <p className="small">{a.card?.description}</p>
            <div className="skills">
              {(a.card?.skills || []).map((s) => (
                <span key={s.id} className="chip" title={s.description}>
                  {s.name}
                </span>
              ))}
            </div>
            {a.name !== "command" && (
              <label className={`toggle ${!isAdmin ? "disabled" : ""}`} title={isAdmin ? "Make this agent return errors to test retries / partial answers" : "admin only"}>
                <input type="checkbox" checked={isDown(a.name)} disabled={!isAdmin || busy === a.name} onChange={() => toggleChaos(a.name)} />
                Simulate outage
              </label>
            )}
          </div>
        ))}
      </div>

      <h2 className="section-title">MCP tool servers</h2>
      <ErrorBox error={mcp.error} onRetry={mcp.reload} />
      {mcp.loading && !mcp.data && <Loading />}
      <div className="cards">
        {(mcp.data || []).map((s) => {
          const reads = s.tools.filter((t) => t.access !== "write");
          const writes = s.tools.filter((t) => t.access === "write");
          return (
            <div key={s.name} className="agent-card">
              <div className="agent-head">
                <strong className="mono">{s.name}</strong>
                <StatusPill status={s.status} />
              </div>
              <div className="tools-group">
                <div className="small muted">READ ({reads.length})</div>
                {reads.map((t) => (
                  <div key={t.name} className="tool" title={t.description}>
                    <span className="perm perm-r">R</span> <span className="mono">{t.name}</span>
                  </div>
                ))}
              </div>
              <div className="tools-group">
                <div className="small muted">WRITE ({writes.length}) - approval token required</div>
                {writes.length === 0 && <div className="small muted">none</div>}
                {writes.map((t) => (
                  <div key={t.name} className="tool" title={t.description}>
                    <span className="perm perm-w">W</span> <span className="mono">{t.name}</span>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      <div className="grid-2-1">
        <Card title="MCP permission matrix (caller x server)" pad={false}>
          <ErrorBox error={perms.error} onRetry={perms.reload} />
          {perms.data && (
            <div className="scroll-x">
              <table className="table matrix">
                <thead>
                  <tr>
                    <th>Server</th>
                    {callers.map((c) => (
                      <th key={c} className="center">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {perms.data.mcp.map((row) => (
                    <tr key={row.server}>
                      <th className="mono">{row.server}</th>
                      {callers.map((c) => (
                        <td key={c} className="center">
                          <PermCell v={row[c]} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="small muted pad">R = read tools, W = write tools (each write also needs a human-approved token).</div>
        </Card>
        <Card title="A2A: who may call each agent" pad={false}>
          {perms.data && (
            <table className="table">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Allowed callers</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(perms.data.a2a).map(([agent, cs]) => (
                  <tr key={agent}>
                    <th className="mono">{agent}</th>
                    <td>
                      <div className="chips">
                        {cs.map((c) => (
                          <span key={c} className="chip">
                            {c}
                          </span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
      {!isAdmin && <Notice tone="info">Signed in as {user?.role}: controls are visible but disabled.</Notice>}
    </>
  );
}
