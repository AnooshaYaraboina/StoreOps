"use client";
import { Suspense, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useSession } from "@/lib/session";
import { errText } from "@/lib/api";

const DEMO = [
  { u: "admin", p: "admin123", d: "everything incl. kill switch" },
  { u: "manager", p: "manager123", d: "can approve" },
  { u: "staff", p: "staff123", d: "runs agents, cannot approve" },
  { u: "viewer", p: "viewer123", d: "read-only" },
];

function LoginForm() {
  const { login } = useSession();
  const router = useRouter();
  const params = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e?: FormEvent, u = username, p = password) => {
    e?.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(u, p);
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("/login") ? next : "/");
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <div className="brand brand-lg">
          <span className="brand-mark">SO</span>
          <span>
            <strong>StoreOps</strong>
            <small>Command Center</small>
          </span>
        </div>
        <label className="field">
          <span className="field-label">Username</span>
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </label>
        <label className="field">
          <span className="field-label">Password</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <div className="alert alert-bad">{error}</div>}
        <button className="btn btn-primary btn-block" disabled={busy} type="submit">
          {busy ? "Signing in..." : "Sign in"}
        </button>
        <div className="demo-users">
          <div className="small muted">Demo accounts</div>
          {DEMO.map((d) => (
            <button
              type="button"
              key={d.u}
              className="demo-user"
              disabled={busy}
              onClick={() => {
                setUsername(d.u);
                setPassword(d.p);
                submit(undefined, d.u, d.p);
              }}
            >
              <strong>{d.u}</strong>
              <span className="muted small">{d.d}</span>
            </button>
          ))}
        </div>
      </form>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
