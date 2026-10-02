import { describe, expect, it } from "vitest";
import { submissionBlockers } from "./PromotionRequest";

describe("promotion request gating", () => {
  it("blocks a candidate below 90 forward days or 100 closed trades", () => {
    expect(submissionBlockers(45, 65)).toEqual(["Forward evidence is 45 of 90 days.", "65 of 100 closed forward trades."]);
  });

  it("reports missing evidence as UNAVAILABLE instead of passing it", () => {
    expect(submissionBlockers(null, null)).toHaveLength(2);
  });

  it("allows a candidate that meets both thresholds", () => {
    expect(submissionBlockers(90, 100)).toEqual([]);
  });
});
