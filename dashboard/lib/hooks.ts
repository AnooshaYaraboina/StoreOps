"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, errText } from "./api";

export interface Loadable<T> {
  data: T | null;
  error: string | null;
  status: number | null;
  loading: boolean;
  reload: () => void;
}

/** GET a gateway path; re-fetches when `path` changes. Pass null to skip. */
export function useApi<T>(path: string | null): Loadable<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);

  useEffect(() => {
    if (!path) return;
    const my = ++seq.current;
    setLoading(true);
    api<T>(path)
      .then((d) => {
        if (my !== seq.current) return;
        setData(d);
        setError(null);
        setStatus(200);
      })
      .catch((e) => {
        if (my !== seq.current) return;
        setError(errText(e));
        setStatus(e instanceof ApiError ? e.status : null);
      })
      .finally(() => {
        if (my === seq.current) setLoading(false);
      });
  }, [path, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, status, loading, reload };
}

/** Run an action (usually a POST) with busy / error / result state. */
export function useAction<A extends unknown[], R>(fn: (...args: A) => Promise<R>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<R | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const run = useCallback(
    async (...args: A): Promise<R | null> => {
      setBusy(true);
      setError(null);
      try {
        const r = await fnRef.current(...args);
        setResult(r);
        return r;
      } catch (e) {
        setError(errText(e));
        return null;
      } finally {
        setBusy(false);
      }
    },
    [],
  );
  return { run, busy, error, result, setResult, setError };
}
