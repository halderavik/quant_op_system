import { describe, expect, it } from "vitest";
import { datasetOptionLabel, type DatasetEntry } from "./api";

const entry = (overrides: Partial<DatasetEntry>): DatasetEntry => ({
  id: "d1",
  source: "synthetic",
  label: "Synthetic",
  filename: "synthetic-data.sav",
  rows: 500,
  variables: 60,
  version: 1,
  created_at: null,
  active: false,
  ...overrides,
});

describe("datasetOptionLabel", () => {
  it("names the source and the row count", () => {
    expect(datasetOptionLabel(entry({}))).toBe("Synthetic · 500 rows");
  });

  it("uses the singular for one row and adds the time it was made", () => {
    const label = datasetOptionLabel(
      entry({ label: "Decipher pull", rows: 1, created_at: "2026-11-24T17:02:05+00:00" }),
    );
    expect(label.startsWith("Decipher pull · 1 row · ")).toBe(true);
    expect(label.split(" · ")).toHaveLength(3);
  });
});
