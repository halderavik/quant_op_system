import { describe, expect, it } from "vitest";
import { languageProgress } from "./LanguagesPanel";
import { languageSheetUrl } from "../studyApi";

describe("languageProgress", () => {
  it("says how much is translated and what is left", () => {
    expect(languageProgress({ translated: 3, missing: 2, outdated: 1, machine: 1, total: 6 })).toBe(
      "3 of 6 texts translated · 1 machine drafts to review · 1 outdated · 2 missing",
    );
    expect(languageProgress({ translated: 0, missing: 0, outdated: 0, machine: 0, total: 0 })).toBe(
      "Program the survey to see its text.",
    );
  });

  it("links the translator sheet", () => {
    expect(languageSheetUrl("p1", "spanish", true)).toBe(
      "/api/projects/p1/decipher/languages/spanish/sheet?only_needed=true",
    );
  });
});
