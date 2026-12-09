import { describe, expect, it } from "vitest";
import { parseAgentStatus, plainReason } from "./agentStatus";

describe("agent status label", () => {
  it("separates the shared entry block from the agent's own last skip", () => {
    const s = parseAgentStatus("RUNNING:ENTRIES_BLOCKED:SHADOW | last skip 2026-12-09 08:00 PAIR_OCCUPIED");
    expect(s).toMatchObject({ state: "running", blockedBy: "SHADOW", reason: null, lastSkip: { at: "2026-12-09 08:00", reason: "PAIR_OCCUPIED" } });
  });

  it("keeps the whole error text of a fault, colons included", () => {
    expect(parseAgentStatus("FAULT:ValueError:bad [0, 1]")).toMatchObject({ state: "fault", reason: "ValueError:bad [0, 1]", blockedBy: null });
  });

  it("reads plain and lifecycle words, and does not lose an unknown one", () => {
    expect(parseAgentStatus("WARMING").state).toBe("warming");
    expect(parseAgentStatus("ACTIVE").state).toBe("active");
    expect(parseAgentStatus("RUNNING:RISK:MAX_EXPOSURE")).toMatchObject({ state: "running", reason: "RISK:MAX_EXPOSURE" });
    expect(parseAgentStatus("SOMETHING_NEW")).toMatchObject({ state: "other", raw: "SOMETHING_NEW" });
  });

  it("says reason codes in plain words", () => {
    expect(plainReason("SHADOW")).toBe("Production is in Shadow mode");
    expect(plainReason("PAIR_OCCUPIED")).toBe("Pair already held or an order is open");
    expect(plainReason("RISK:MAX_EXPOSURE")).toBe("Risk check refused: Max exposure");
    expect(plainReason("NEW_CODE")).toBe("New code");
  });
});
