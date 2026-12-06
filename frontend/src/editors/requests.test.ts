import { describe, expect, it } from "vitest";
import type { ProgrammingRequest } from "../api";
import { describeExpectation, requestStatus } from "./requests";

const base: ProgrammingRequest = {
  id: "R1",
  text: "Up to 3 brands at Q12",
  source: "panel",
  created_at: "",
  questions: ["Q12"],
  look: false,
  checks: [],
  style_checks: [],
  custom: [],
  status: "passed",
  results: [],
  live_results: [],
  needs: [],
  summary: "",
  review: false,
};

describe("requests", () => {
  it("names each state", () => {
    expect(requestStatus(base)).toEqual({ label: "Built and passed", tone: "success" });
    expect(requestStatus({ ...base, status: "failed" }).label).toBe("Not built");
    expect(requestStatus({ ...base, status: "needs_input" }).tone).toBe("warn");
    expect(requestStatus({ ...base, status: "check_live" }).label).toBe("Check on live survey");
  });

  it("describes expectations in plain words", () => {
    expect(describeExpectation({ kind: "error", question: "Q12", value: "up to 3", codes: [] })).toBe(
      "Q12 shows an error “up to 3”",
    );
    expect(describeExpectation({ kind: "order_together", question: "Q13", value: "", codes: ["1", "2"] })).toBe(
      "Q13 keeps 1, 2 together, in that order",
    );
  });
});
