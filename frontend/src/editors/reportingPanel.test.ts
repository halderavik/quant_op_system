import { describe, expect, it } from "vitest";
import { changedLabels } from "./ReportingPanel";

describe("changedLabels", () => {
  it("keeps only labels that differ from what is saved, trimmed", () => {
    expect(changedLabels({ S1: "Age", S2: "" }, { S1: "Age", S2: " Region ", S3: "" })).toEqual({ S2: "Region" });
  });
});
