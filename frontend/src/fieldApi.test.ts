import { describe, expect, it } from "vitest";
import { parseCodes, scheduleLabel } from "./fieldApi";

describe("field monitor helpers", () => {
  it("names schedules", () => {
    expect(scheduleLabel(0)).toBe("Off");
    expect(scheduleLabel(30)).toBe("Every 30 minutes");
    expect(scheduleLabel(60)).toBe("Every hour");
    expect(scheduleLabel(240)).toBe("Every 4 hours");
    expect(scheduleLabel(1440)).toBe("Once a day");
  });

  it("reads codes typed with commas or spaces", () => {
    expect(parseCodes("1, 2 3;4")).toEqual(["1", "2", "3", "4"]);
    expect(parseCodes("  ")).toEqual([]);
  });
});
