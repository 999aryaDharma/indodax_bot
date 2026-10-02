import { useCallback, useEffect, useRef, useState } from "react";
import { ControlPlaneError } from "./client";
import type { ApiEnvelope } from "./types";

export type ApiState<T> = {
  data: ApiEnvelope<T> | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
};

/**
 * Load one read model. The previous value stays visible while a reload runs (never a blank
 * screen), and a failure is reported as text, not thrown into the render.
 */
export function useApi<T>(
  fetcher: (signal: AbortSignal) => Promise<ApiEnvelope<T>>,
  deps: readonly unknown[],
): ApiState<T> {
  const [data, setData] = useState<ApiEnvelope<T> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetcherRef
      .current(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setData(result);
        setError(null);
      })
      .catch((failure: unknown) => {
        if (controller.signal.aborted) return;
        setError(
          failure instanceof ControlPlaneError
            ? `${failure.message} (${failure.code})`
            : "The source could not be read.",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data, error, loading, reload };
}
