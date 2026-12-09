// Thin fetch wrapper around the StoreOps gateway. Every call carries the bearer token;
// a 401 clears the session and sends the user to /login.
import type { User } from "./types";

export const GATEWAY_URL = (process.env.NEXT_PUBLIC_GATEWAY_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

const TOKEN_KEY = "storeops.token";
const USER_KEY = "storeops.user";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function getStoredUser(): User | null {
  try {
    const raw = window.localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

export function saveSession(token: string, user: User): void {
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
    window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  } catch {
    /* storage unavailable: session lasts for this page only */
  }
}

export function clearSession(): void {
  try {
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
  } catch {
    /* ignore */
  }
}

function redirectToLogin() {
  if (typeof window === "undefined") return;
  if (window.location.pathname.startsWith("/login")) return;
  const next = encodeURIComponent(window.location.pathname + window.location.search);
  window.location.href = `/login?next=${next}`;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail)) return body.detail.map((d: { msg?: string }) => d.msg).join("; ");
    return JSON.stringify(body);
  } catch {
    return res.statusText || `HTTP ${res.status}`;
  }
}

export async function api<T>(path: string, init: { method?: string; body?: unknown; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  const token = init.auth === false ? null : getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${GATEWAY_URL}${path}`, {
      method: init.method || (init.body !== undefined ? "POST" : "GET"),
      headers,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, `Cannot reach the gateway at ${GATEWAY_URL}`);
  }
  if (res.status === 401 && init.auth !== false) {
    clearSession();
    redirectToLogin();
    throw new ApiError(401, "Session expired - please sign in again");
  }
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return (await res.json()) as T;
}

export const post = <T>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });

export function errText(e: unknown): string {
  if (e instanceof ApiError) {
    const prefix: Record<number, string> = { 403: "Not allowed", 409: "Conflict", 423: "Locked", 503: "Unavailable", 502: "Upstream error" };
    return prefix[e.status] ? `${prefix[e.status]}: ${e.message}` : e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

export function eventsUrl(): string | null {
  const t = getToken();
  return t ? `${GATEWAY_URL}/api/events?token=${encodeURIComponent(t)}` : null;
}
