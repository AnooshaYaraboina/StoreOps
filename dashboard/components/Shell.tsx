"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { useSession } from "@/lib/session";

const NAV: { href: string; label: string; icon: string; group: string }[] = [
  { href: "/", label: "Overview", icon: "▦", group: "Operate" },
  { href: "/command", label: "Command Center", icon: "❯", group: "Operate" },
  { href: "/approvals", label: "Approvals", icon: "✓", group: "Operate" },
  { href: "/tickets", label: "Tickets", icon: "✉", group: "Store" },
  { href: "/orders", label: "Orders & Refunds", icon: "▤", group: "Store" },
  { href: "/inventory", label: "Inventory", icon: "▣", group: "Store" },
  { href: "/insights", label: "Insights", icon: "↗", group: "Store" },
  { href: "/reviews", label: "Reviews", icon: "★", group: "Store" },
  { href: "/marketing", label: "Marketing", icon: "✎", group: "Store" },
  { href: "/knowledge", label: "Knowledge", icon: "ℹ", group: "Store" },
  { href: "/agents", label: "Agents & MCP", icon: "⚙", group: "System" },
  { href: "/traces", label: "Traces & Audit", icon: "≡", group: "System" },
];

export default function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const { user, ready, logout, pendingCount, killSwitch, connected } = useSession();
  const isLogin = pathname.startsWith("/login");

  useEffect(() => {
    if (ready && !user && !isLogin) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [ready, user, isLogin, pathname, router]);

  if (isLogin) return <>{children}</>;
  if (!ready || !user)
    return (
      <div className="boot">
        <span className="spinner" aria-hidden /> Loading StoreOps...
      </div>
    );

  const groups = Array.from(new Set(NAV.map((n) => n.group)));
  return (
    <div className="shell">
      <aside className="sidebar">
        <Link href="/" className="brand">
          <span className="brand-mark">SO</span>
          <span>
            <strong>StoreOps</strong>
            <small>Command Center</small>
          </span>
        </Link>
        <nav>
          {groups.map((g) => (
            <div key={g} className="nav-group">
              <div className="nav-group-label">{g}</div>
              {NAV.filter((n) => n.group === g).map((n) => {
                const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
                return (
                  <Link key={n.href} href={n.href} className={active ? "nav-link active" : "nav-link"}>
                    <span className="nav-icon" aria-hidden>
                      {n.icon}
                    </span>
                    <span className="nav-label">{n.label}</span>
                    {n.href === "/approvals" && pendingCount != null && pendingCount > 0 && (
                      <span className="nav-badge" aria-label={`${pendingCount} pending approvals`}>
                        {pendingCount}
                      </span>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <span className={connected ? "live live-on" : "live"} title="Live event stream">
              {connected ? "Live feed" : "Feed offline"}
            </span>
          </div>
          <div className="topbar-user">
            <span className="user-name">{user.username}</span>
            <span className={`role role-${user.role}`}>{user.role}</span>
            {!user.can_operate && <span className="small muted">read-only</span>}
            <button className="btn btn-sm btn-ghost" onClick={logout}>
              Log out
            </button>
          </div>
        </header>
        {killSwitch && (
          <div className="killbar" role="alert">
            <strong>KILL SWITCH ON</strong> - all agent write actions and approvals are frozen.{" "}
            {user.role === "admin" ? <Link href="/agents">Manage in Agents &amp; MCP</Link> : "Contact an admin to release it."}
          </div>
        )}
        <main className="content">{children}</main>
      </div>
    </div>
  );
}
