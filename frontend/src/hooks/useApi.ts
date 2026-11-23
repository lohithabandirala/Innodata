import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/services/api";

export function useApi<T = any>(path: string | null, deps: unknown[] = [], pollMs?: number, pollWhile?: (d: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const timer = useRef<number | undefined>();

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api.get<T>(path);
      setData(d);
      setError(null);
      if (pollMs && (!pollWhile || pollWhile(d))) {
        timer.current = window.setTimeout(load, pollMs);
      }
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, pollMs, ...deps]);

  useEffect(() => {
    setLoading(!!path);
    load();
    return () => window.clearTimeout(timer.current);
  }, [load]);

  return { data, error, loading, reload: load, setData };
}
