import { useEffect, useState } from "react";
export function useLoad<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: unknown[],
) {
  const [state, set] = useState<{
    data?: T;
    error?: unknown;
    loading: boolean;
  }>({ loading: true });
  const [revision, bump] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    set({ loading: true });
    loader(c.signal)
      .then((data) => {
        if (!c.signal.aborted) set({ data, loading: false });
      })
      .catch((error) => {
        if (!c.signal.aborted) set({ error, loading: false });
      });
    return () => c.abort();
  }, [...deps, revision]);
  return { ...state, reload: () => bump((v) => v + 1) };
}
