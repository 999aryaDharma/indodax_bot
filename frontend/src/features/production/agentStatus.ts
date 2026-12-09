/**
 * Reads the agent status label the live trader writes (`runtimes/production/live.py: agents_view`):
 *   RUNNING | WARMING | FAULT:<error> | RUNNING:<skip reason> | RUNNING:ENTRIES_BLOCKED:<mode or reason>
 *   optionally followed by " | last skip <YYYY-MM-DD HH:MM> <reason>".
 * The registry fallback writes lifecycle words instead (ACTIVE, DRAINING, RETIRED).
 */
export type AgentState = "running" | "warming" | "fault" | "active" | "draining" | "retired" | "other";

export type ParsedAgentStatus = {
  state: AgentState;
  /** Why no agent may enter right now (the same for every agent), e.g. "SHADOW" or "ENTRIES_PAUSED". */
  blockedBy: string | null;
  /** This agent's own reason: a skip reason while running, the error text of a fault. */
  reason: string | null;
  lastSkip: { at: string; reason: string } | null;
  raw: string;
};

const STATES: Record<string, AgentState> = {
  RUNNING: "running", WARMING: "warming", FAULT: "fault",
  ACTIVE: "active", DRAINING: "draining", RETIRED: "retired",
};

export function parseAgentStatus(raw: string): ParsedAgentStatus {
  const [head, ...tail] = raw.split(" | ");
  const skip = /^last skip (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) (.+)$/.exec(tail.join(" | ").trim());
  const colon = head.indexOf(":");
  const word = colon < 0 ? head : head.slice(0, colon);
  const rest = colon < 0 ? null : head.slice(colon + 1);
  const blocked = rest?.startsWith("ENTRIES_BLOCKED:") ? rest.slice("ENTRIES_BLOCKED:".length) : null;
  return {
    state: STATES[word] ?? "other",
    blockedBy: blocked,
    reason: blocked === null ? rest : null,
    lastSkip: skip ? { at: skip[1], reason: skip[2] } : null,
    raw,
  };
}

const MODES: Record<string, string> = {
  SHADOW: "Production is in Shadow mode",
  READ_ONLY: "Production is in Read-only mode",
  RECOVERY: "Production is recovering after a restart",
  HALTED: "Production is halted",
  DISABLED: "Production trading is disabled",
  AUTONOMOUS_LIMITED: "Production is in Autonomous mode",
};

const REASONS: Record<string, string> = {
  ENTRIES_PAUSED: "Entries are paused by an operator",
  KILL_SWITCH_ACTIVE: "The kill switch is active",
  PAIR_OCCUPIED: "Pair already held or an order is open",
  RECONCILIATION_UNHEALTHY: "Reconciliation is not healthy",
  RECONCILIATION_STALE: "Reconciliation is out of date",
  EXIT_ATR_UNAVAILABLE: "Not enough bars to place a stop",
  STOP_LOSS_REQUIRED: "Signal carried no stop loss",
};

/** Plain words for a reason code; unknown codes stay readable instead of disappearing. */
export function plainReason(code: string): string {
  if (MODES[code]) return MODES[code];
  if (REASONS[code]) return REASONS[code];
  const [kind, detail] = [code.slice(0, code.indexOf(":")), code.slice(code.indexOf(":") + 1)];
  if (kind === "RISK") return `Risk check refused: ${humanize(detail)}`;
  if (kind === "MARK_UNAVAILABLE") return `No price to size the order (${detail})`;
  return humanize(code);
}

function humanize(code: string): string {
  const words = code.replaceAll("_", " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
