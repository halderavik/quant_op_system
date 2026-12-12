import { describe, expect, it } from "vitest";
import { lookupName, parseMapping } from "./ModulesPanel";

describe("lookupName", () => {
  it("makes a hidden variable name from the label", () => {
    expect(lookupName("Region")).toBe("hREGION");
    expect(lookupName(" US state / DMA ")).toBe("hUS_STATE_DMA");
    expect(lookupName("  ")).toBe("");
  });
});

describe("parseMapping", () => {
  it("reads name = question lines, with an optional row", () => {
    expect(parseMapping("TRIPS = Q8\nATT2 = Q5 : 2; junk\n = Q1")).toEqual({ TRIPS: "Q8", ATT2: "Q5:2" });
  });
});
