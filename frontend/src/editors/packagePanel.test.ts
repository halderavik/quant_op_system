import { describe, expect, it } from "vitest";
import { clarificationOrder } from "./PackagePanel";
import { neverReached } from "./PlanTests";
import type { ClarificationItem } from "../studyApi";

function item(id: string, status: ClarificationItem["status"]): ClarificationItem {
  return { id, topic: "Q1", question_ids: ["Q1"], item: "", resolution: "", change: "", status, request_id: null, note: "" };
}

describe("clarificationOrder", () => {
  it("puts rows to decide first, then rows to build, then settled rows", () => {
    const ordered = clarificationOrder([
      item("C1", "applied"),
      item("C2", "rejected"),
      item("C3", "proposed"),
      item("C4", "accepted"),
      item("C5", "failed"),
    ]);
    expect(ordered.map((entry) => entry.id)).toEqual(["C3", "C4", "C5", "C1", "C2"]);
  });
});

describe("neverReached", () => {
  it("lists each variable with the values no respondent got", () => {
    expect(
      neverReached({ checks: [], reminder: "", summary: "", coverage: { respondents: 1, completed: 1, terminated: {}, assigned: {}, never: { hCAT: ["Juice", "Tea"] }, failures: [], unsimulated: [] } }),
    ).toEqual(["hCAT: Juice, Tea"]);
  });
});
