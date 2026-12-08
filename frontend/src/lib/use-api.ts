"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

export interface Query<T> {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  refresh: () => void;
}

/** GET a path and keep the answer. Pass null to wait. `refresh` fetches again and keeps the old rows on screen meanwhile. */
export function useApi<T>(path: string | null): Query<T> {
  const [state, setState] = useState<{ data?: T; error?: ApiError; loading: boolean }>({ loading: path !== null });
  const [tick, setTick] = useState(0);
  const last = useRef<string | null>(null);

  useEffect(() => {
    if (path === null) {
      last.current = null;
      setState({ loading: false });
      return;
    }
    let live = true;
    const samePath = last.current === path;
    last.current = path;
    setState((s) => (samePath ? { ...s, loading: true } : { loading: true }));
    api<T>(path)
      .then((data) => live && setState({ data, loading: false }))
      .catch((e: unknown) => {
        if (!live) return;
        const error = e instanceof ApiError ? e : new ApiError(0, String(e));
        setState({ error, loading: false });
      });
    return () => {
      live = false;
    };
  }, [path, tick]);

  const refresh = useCallback(() => setTick((t) => t + 1), []);
  return { data: state.data, error: state.error, loading: state.loading, refresh };
}

/** Run a mutation with a busy flag. Errors are returned to the caller's handler, never thrown into React. */
export function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>, onError?: (e: ApiError) => void): Promise<T | undefined> => {
    setBusy(key);
    try {
      return await fn();
    } catch (e) {
      onError?.(e instanceof ApiError ? e : new ApiError(0, String(e)));
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, run };
}

/** While `working` is true, fetch again every few seconds: the row the worker is still on fills in by itself. */
export function useLiveWhile(q: { refresh: () => void }, working: boolean, everyMs = 3000) {
  const { refresh } = q;
  useEffect(() => {
    if (!working) return;
    const t = window.setInterval(refresh, everyMs);
    return () => window.clearInterval(t);
  }, [working, refresh, everyMs]);
}

/** The value of ?name= in the address when the page opened: how a notification points at one record. */
export function useLinked(name: string, then: (value: string) => void) {
  const done = useRef(false);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const value = new URLSearchParams(window.location.search).get(name);
    if (value) then(value);
  }, [name, then]);
}
