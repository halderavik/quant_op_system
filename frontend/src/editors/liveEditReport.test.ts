import { describe, expect, it } from "vitest";
import { canRepair, respondentLine } from "./LiveEditReport";

const change = (repair: string) => ({ level: "block", kind: "row_removed", label: "Q1.r2", message: "lost", repair });

describe("respondentLine", () => {
  it("lists the statuses that have respondents", () => {
    expect(respondentLine({ completed: 12, partial: 0, over_quota: 2 })).toBe("12 completed, 2 over quota");
    expect(respondentLine({})).toBe("no respondents yet");
  });
});

describe("canRepair", () => {
  it("is true only when every blocking change has a repair", () => {
    const check = (block: ReturnType<typeof change>[]) => ({
      live: true,
      state: "live",
      respondents: {},
      report: { block, warn: [], safe: [], change_log: "" },
    });
    expect(canRepair(check([change("keep it")]))).toBe(true);
    expect(canRepair(check([change("keep it"), change("")]))).toBe(false);
    expect(canRepair(check([]))).toBe(false);
  });
});
