"use client";
import * as React from "react";
import { api } from "./api";

/** Load data on mount with loading/error state and a reload() helper. */
export function useApi<T>(path: string | null) {
  const [data, setData] = React.useState<T | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [tick, setTick] = React.useState(0);
  // The request key that has finished; loading = the current key hasn't finished yet.
  const [doneKey, setDoneKey] = React.useState<string | null>(null);
  const key = path ? `${path}#${tick}` : null;

  React.useEffect(() => {
    if (!path || !key) return;
    let alive = true;
    // Cancel the old request when the key changes (typing in a search box, paging): the browser
    // drops it instead of downloading a list nobody will see.
    const ctrl = new AbortController();
    api<T>(path, { signal: ctrl.signal })
      .then((d) => {
        if (!alive) return;
        setData(d);
        setError(null);
      })
      .catch((e) => alive && setError(e?.detail ?? "error"))
      .finally(() => alive && setDoneKey(key));
    return () => {
      alive = false;
      ctrl.abort();
    };
  }, [path, key]);

  const reload = React.useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading: key !== null && doneKey !== key, reload, setData };
}
