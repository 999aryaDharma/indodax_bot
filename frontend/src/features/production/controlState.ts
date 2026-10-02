import { useCallback, useEffect, useRef, useState } from "react";
import {
  ControlPlaneError,
  getProductionAdoption,
  getProductionCommandState,
  getProductionPortfolio,
} from "../../api/client";
import type { AdoptionView, BalanceView, CommandStateView } from "../../api/types";

export type ControlState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      commandState: CommandStateView;
      /** Undefined when the adoption read failed; the page says so instead of guessing. */
      adoption?: AdoptionView;
      adoptionError?: string;
      balances: BalanceView[];
    };

const describe = (error: unknown, fallback: string) =>
  error instanceof ControlPlaneError
    ? `${error.message} Request ${error.requestId ?? "unknown"}.`
    : fallback;

/** Reads the fences, adoption review and account holdings the guarded commands depend on. */
export function useControlState(enabled: boolean): { state: ControlState; reload: () => void } {
  const [state, setState] = useState<ControlState>({ status: "loading" });
  const generation = useRef(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    setState({ status: "loading" });
    const [command, adoption, portfolio] = await Promise.allSettled([
      getProductionCommandState(signal),
      getProductionAdoption(signal),
      getProductionPortfolio(signal),
    ]);
    if (signal?.aborted || current !== generation.current) return;
    if (command.status === "rejected") {
      setState({
        status: "error",
        message: describe(command.reason, "Unexpected API error."),
      });
      return;
    }
    const portfolioView =
      portfolio.status === "fulfilled" && portfolio.value.data.evidence.status === "AVAILABLE"
        ? portfolio.value.data
        : undefined;
    setState({
      status: "ready",
      commandState: command.value.data,
      adoption: adoption.status === "fulfilled" ? adoption.value.data : undefined,
      adoptionError:
        adoption.status === "rejected"
          ? describe(adoption.reason, "Unexpected API error.")
          : undefined,
      balances: portfolioView?.balances ?? [],
    });
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [enabled, load]);

  return { state, reload: () => void load() };
}
