import type { ReactNode } from "react";
import type { CommandReceipt } from "../../api/types";

/** Starts a guarded command: the panel owns the reason, idempotency key and confirmation. */
export type RunCommand = (
  type: string,
  action: (requestId: string, reason: string) => Promise<CommandReceipt>,
  impact: ReactNode,
  options?: { confirmPhrase?: string },
) => void;

export type WorkflowControls = {
  run: RunCommand;
  reasonReady: boolean;
  busy: boolean;
};

export const QUOTE_CURRENCIES = new Set(["idr", "usd", "usdt"]);

const DECIMAL = /^\d+(?:\.\d+)?$/;
export const isPositiveDecimal = (value: string): boolean =>
  DECIMAL.test(value) && Number(value) > 0;
