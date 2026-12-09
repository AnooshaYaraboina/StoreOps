"use client";
// App-wide client state: the signed-in user, the SSE live feed, and the small status
// (pending approvals count, kill switch) the shell shows on every page.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, clearSession, eventsUrl, getStoredUser, getToken, saveSession } from "./api";
import type { LoginResponse, Overview, StoreEvent, User } from "./types";

type Listener = (ev: StoreEvent) => void;

interface SessionValue {
  user: User | null;
  ready: boolean;
  login: (username: string, password: string) => Promise<User>;
  logout: () => void;
  events: StoreEvent[];
  connected: boolean;
  subscribe: (fn: Listener) => () => void;
  pendingCount: number | null;
  killSwitch: boolean;
  refreshStatus: () => void;
}

const Ctx = createContext<SessionValue | null>(null);

const MAX_EVENTS = 200;

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [events, setEvents] = useState<StoreEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [pendingCount, setPendingCount] = useState<number | null>(null);
  const [killSwitch, setKillSwitch] = useState(false);
  const listeners = useRef(new Set<Listener>());

  useEffect(() => {
    if (getToken()) setUser(getStoredUser());
    setReady(true);
  }, []);

  const refreshStatus = useCallback(() => {
    if (!getToken()) return;
    api<Overview>("/api/overview")
      .then((o) => {
        setPendingCount(o.pending_approvals);
        setKillSwitch(o.kill_switch);
      })
      .catch(() => {});
  }, []);

  // Seed the feed, then open the SSE stream while signed in.
  useEffect(() => {
    if (!user) return;
    refreshStatus();
    api<StoreEvent[]>("/api/events/recent?limit=60")
      .then((rows) => setEvents((cur) => (cur.length ? cur : rows.slice(0, MAX_EVENTS))))
      .catch(() => {});
    const url = eventsUrl();
    if (!url || typeof EventSource === "undefined") return;
    const es = new EventSource(url);
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (m) => {
      let ev: StoreEvent;
      try {
        ev = JSON.parse(m.data) as StoreEvent;
      } catch {
        return;
      }
      setEvents((cur) => [ev, ...cur].slice(0, MAX_EVENTS));
      if (ev.kind.startsWith("approval.")) refreshStatus();
      if (ev.kind === "system.kill_switch") setKillSwitch(Boolean(ev.data?.enabled));
      listeners.current.forEach((fn) => {
        try {
          fn(ev);
        } catch {
          /* a listener bug must not kill the feed */
        }
      });
    };
    return () => {
      es.close();
      setConnected(false);
    };
  }, [user, refreshStatus]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await api<LoginResponse>("/api/auth/login", { method: "POST", body: { username, password }, auth: false });
    saveSession(res.token, res.user);
    setEvents([]);
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(() => {
    clearSession();
    setUser(null);
    setEvents([]);
    setPendingCount(null);
    window.location.href = "/login";
  }, []);

  const subscribe = useCallback((fn: Listener) => {
    listeners.current.add(fn);
    return () => {
      listeners.current.delete(fn);
    };
  }, []);

  return (
    <Ctx.Provider value={{ user, ready, login, logout, events, connected, subscribe, pendingCount, killSwitch, refreshStatus }}>
      {children}
    </Ctx.Provider>
  );
}

export function useSession(): SessionValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useSession outside SessionProvider");
  return v;
}

/** Call `fn` for every live event whose kind matches one of the given prefixes. */
export function useLiveEvents(prefixes: string[], fn: Listener) {
  const { subscribe } = useSession();
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const key = prefixes.join("|");
  useEffect(
    () =>
      subscribe((ev) => {
        if (key.split("|").some((p) => ev.kind.startsWith(p))) fnRef.current(ev);
      }),
    [subscribe, key],
  );
}
