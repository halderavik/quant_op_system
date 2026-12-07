import { describe, expect, it } from "vitest";
import { lookupName } from "./ModulesPanel";

describe("lookupName", () => {
  it("makes a hidden variable name from the label", () => {
    expect(lookupName("Region")).toBe("hREGION");
    expect(lookupName(" US state / DMA ")).toBe("hUS_STATE_DMA");
    expect(lookupName("  ")).toBe("");
  });
});
