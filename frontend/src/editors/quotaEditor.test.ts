import { describe, expect, it } from "vitest";
import type { QuotaView } from "../api";
import { limitsFromDraft, readLimit } from "./QuotaEditor";

const view: QuotaView = {
  total: 400,
  survey_path: null,
  in_decipher: false,
  xml_current: true,
  tables: [
    {
      id: "Gender",
      title: "Gender",
      percent: true,
      table_total: null,
      cells: [
        { groups: ["Male"], limit: null, percent: 50 },
        { groups: ["Female"], limit: null, percent: 50 },
      ],
    },
    {
      id: "Age",
      title: "Age",
      percent: false,
      table_total: null,
      cells: [
        { groups: ["18-34"], limit: 200, percent: null },
        { groups: ["35+"], limit: null, percent: null },
      ],
    },
  ],
};

describe("readLimit", () => {
  it("reads counts, blanks and percentages", () => {
    expect(readLimit("150", false)).toBe(150);
    expect(readLimit("", false)).toBeNull();
    expect(readLimit("1.5", false)).toBeUndefined();
    expect(readLimit("45%", true)).toBe(45);
    expect(readLimit("", true)).toBeUndefined();
    expect(readLimit("120", true)).toBeUndefined();
  });
});

describe("limitsFromDraft", () => {
  it("turns the typed limits into the save request", () => {
    expect(limitsFromDraft(view, "500", { Gender: ["45", "55"], Age: ["250", ""] })).toEqual({
      total: 500,
      tables: [
        { id: "Gender", cells: [{ limit: null, percent: 45 }, { limit: null, percent: 55 }] },
        { id: "Age", cells: [{ limit: 250, percent: null }, { limit: null, percent: null }] },
      ],
    });
  });

  it("names the first problem", () => {
    expect(limitsFromDraft(view, "500", { Gender: ["45", "50"], Age: ["250", ""] })).toBe(
      "Gender: the percentages add to 95%, not 100%.",
    );
    expect(limitsFromDraft(view, "500", { Gender: ["50", "50"], Age: ["2.5", ""] })).toBe(
      "Age, 18-34: enter a whole number, or leave it blank for no limit.",
    );
    expect(limitsFromDraft(view, "", { Gender: ["50", "50"], Age: ["", ""] })).toBe(
      "Percentage quotas need a total.",
    );
  });
});
