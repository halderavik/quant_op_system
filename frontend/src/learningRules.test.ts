import { describe, expect, it } from "vitest";
import type { LearnedRule } from "./api";
import { attributionText, formatCost, ruleStages, visibleRules } from "./learningRules";

function rule(overrides: Partial<LearnedRule> = {}): LearnedRule {
  return {
    id: "r1",
    status: "active",
    stage: "report",
    rule: "Give the base size behind every headline.",
    applies_when: "report headlines",
    scope: "project",
    specific: false,
    support: 1,
    projects: 1,
    study_types: ["brand_health"],
    example: "Add n=",
    retired_reason: "",
    created_at: null,
    updated_at: null,
    attribution: null,
    ...overrides,
  };
}

const stats = (withN: number, withoutN: number, costWith: number, costWithout: number) => ({
  shown: withN,
  observed_with: withN,
  observed_without: withoutN,
  cost_with: costWith,
  cost_without: costWithout,
  delta: costWith - costWithout,
});

describe("attributionText", () => {
  it("waits for enough reviewed drafts before judging", () => {
    expect(attributionText(null)).toMatch(/Not measured yet/);
    expect(attributionText(stats(2, 9, 0, 0.5))).toBe("Used on 2 reviewed drafts so far; too few to judge.");
  });

  it("says whether a rule saves or costs corrections", () => {
    expect(attributionText(stats(6, 8, 0.05, 0.3))).toBe(
      "Saves corrections: 5% changed with it, 30% without (6 reviewed drafts).",
    );
    expect(attributionText(stats(6, 8, 0.4, 0.1))).toMatch(/^More corrections with it/);
    expect(attributionText(stats(6, 8, 0.1, 0.12))).toMatch(/^No clear effect yet/);
  });

  it("says how sure it is that a costly rule really hurts", () => {
    expect(attributionText({ ...stats(6, 8, 0.4, 0.1), prob_worse: 0.834 })).toBe(
      "More corrections with it: 40% changed, 10% without (6 reviewed drafts). 83% sure it really hurts.",
    );
  });
});

describe("visibleRules", () => {
  it("filters by status, kind of work, and search words", () => {
    const rules = [rule(), rule({ id: "r2", status: "retired", stage: "analysis", rule: "Use Shapley drivers" })];
    expect(visibleRules(rules, "active", "all", "").map((item) => item.id)).toEqual(["r1"]);
    expect(visibleRules(rules, "all", "analysis", "").map((item) => item.id)).toEqual(["r2"]);
    expect(visibleRules(rules, "all", "all", "deck base").map((item) => item.id)).toEqual(["r1"]);
    expect(ruleStages(rules)).toEqual([
      { value: "analysis", label: "Analysis" },
      { value: "report", label: "Report deck" },
    ]);
  });

  it("formats correction cost", () => {
    expect(formatCost(0.123)).toBe("12%");
    expect(formatCost(null)).toBe("–");
  });
});
