import { describe, expect, it } from "vitest";
import type { ChoiceExercise } from "../api";
import { balanceLine, readSize } from "./ChoiceDesigns";

const base: ChoiceExercise = {
  question_id: "Q10",
  kind: "maxdiff",
  text: "Which matters most and least?",
  items: ["A", "B", "C", "D", "E", "F"],
  attributes: [],
  setup: { per_task: 3, tasks: 6, versions: 10, none_option: false },
  design: {
    source: "generated",
    filename: "",
    versions: 10,
    tasks: 6,
    per_task: 3,
    attributes: [],
    stats: { shown_min: 30, shown_max: 30, pairs_min: 10, pairs_max: 13, duplicate_concepts: 0, warnings: [] },
    file_id: "f1",
  },
};

describe("choice designs", () => {
  it("describes balance for MaxDiff and conjoint", () => {
    expect(balanceLine(base)).toBe("Each item shown 30 times; pairs shown together 10–13 times.");
    const conjoint: ChoiceExercise = {
      ...base,
      kind: "conjoint",
      design: { ...base.design!, stats: { ...base.design!.stats, shown_min: 95, shown_max: 105, pairs_min: null, pairs_max: null } },
    };
    expect(balanceLine(conjoint)).toBe(
      "Levels of the least even attribute shown 95–105 times; 0 tasks with identical concepts.",
    );
    expect(balanceLine({ ...base, design: null })).toBe("");
  });

  it("reads size boxes", () => {
    expect(readSize("", 1, 40)).toBeUndefined();
    expect(readSize("12", 1, 40)).toBe(12);
    expect(readSize("0", 1, 40)).toBeNull();
    expect(readSize("2.5", 1, 40)).toBeNull();
  });
});
