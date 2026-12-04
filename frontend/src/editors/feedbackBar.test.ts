import { describe, expect, it } from "vitest";
import { reasonPrompt } from "./FeedbackBar";

describe("feedback bar", () => {
  it("asks why after either rating", () => {
    expect(reasonPrompt("up")).toBe("What worked well?");
    expect(reasonPrompt("down")).toBe("What should be different?");
  });
});
