import { useCallback, useEffect, useState } from "react";
import { get } from "./api";
import { serverNow } from "./time";

type Loaded<T> = { path: string | null; data: T | null; error: unknown };

/** GET with loading, error and reload. The old data stays visible while the same path reloads. */
export function useGet<T>(path: string | null) {
  const [result, setResult] = useState<Loaded<T>>({ path: null, data: null, error: null });
  const [round, setRound] = useState(0);

  useEffect(() => {
    if (path === null) return;
    const abort = new AbortController();
    get<T>(path, abort.signal).then(
      (data) => setResult({ path, data, error: null }),
      (error: unknown) => {
        if (!abort.signal.aborted) {
          setResult((old) => ({ path, data: old.path === path ? old.data : null, error }));
        }
      },
    );
    return () => abort.abort();
  }, [path, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  const setData = useCallback((data: T) => setResult({ path, data, error: null }), [path]);
  const current = result.path === path;
  return {
    data: current ? result.data : null,
    previous: result.data,
    error: current ? result.error : null,
    loading: path !== null && !current,
    reload,
    setData,
  };
}

/** Server time that ticks, for countdowns and for holds that run out. */
export function useServerNow(every = 500): number {
  const [now, setNow] = useState(serverNow);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(serverNow()), every);
    return () => window.clearInterval(timer);
  }, [every]);
  return now;
}

export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} | Marigold Tickets`;
  }, [title]);
}
