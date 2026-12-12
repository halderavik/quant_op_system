import { describe, expect, it } from "vitest";
import { linkLooksRight, mediaReady, placeLabel } from "./MediaPanel";
import { embedUrl } from "./MediaShow";
import { mediaFor, type PreviewScreen } from "./surveyPreview";

describe("media panel", () => {
  it("needs a code only when the file sits beside an answer or column", () => {
    expect(mediaReady({ file: true, questionId: "Q1", place: "question", code: "" })).toBe(true);
    expect(mediaReady({ file: true, questionId: "Q1", place: "answer", code: "" })).toBe(false);
    expect(mediaReady({ file: true, questionId: "Q1", place: "column", code: "2" })).toBe(true);
    expect(mediaReady({ file: false, questionId: "Q1", place: "question", code: "" })).toBe(false);
  });

  it("says where a file shows", () => {
    expect(placeLabel({ place: "question", code: null, position: "after" })).toBe("After the question text");
    expect(placeLabel({ place: "answer", code: "3", position: "before" }, "Brand C")).toBe("Before answer 3 (Brand C)");
  });

  it("finds a screen's media by place and row", () => {
    const screen = {
      media: [
        { kind: "image", filename: "a.png", place: "title", label: null, alt: "" },
        { kind: "image", filename: "b.png", place: "row", label: "r1", alt: "" },
      ],
    } as unknown as PreviewScreen;
    expect(mediaFor(screen, "title").map((item) => item.filename)).toEqual(["a.png"]);
    expect(mediaFor(screen, "row", "r1").map((item) => item.filename)).toEqual(["b.png"]);
    expect(mediaFor(screen, "row", "r2")).toEqual([]);
  });

  it("takes https links only and turns video pages into players", () => {
    expect(linkLooksRight("https://youtu.be/aqz-KE-bpKQ")).toBe(true);
    expect(linkLooksRight("http://example.com/ad.mp4")).toBe(false);
    expect(linkLooksRight("https://example.com/a b.mp4")).toBe(false);
    expect(embedUrl("https://www.youtube.com/watch?v=aqz-KE-bpKQ")).toBe(
      "https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ",
    );
    expect(embedUrl("https://vimeo.com/76979871")).toBe("https://player.vimeo.com/video/76979871");
    expect(embedUrl("https://example.com/ad.mp4")).toBeNull();
  });
});

describe("loop item creatives", () => {
  it("needs the item and says where it shows", () => {
    expect(mediaReady({ file: true, questionId: "Q31", place: "loop_item", code: "" })).toBe(false);
    expect(mediaReady({ file: true, questionId: "Q31", place: "loop_item", code: "3" })).toBe(true);
    expect(placeLabel({ place: "loop_item", code: "3", position: "after" }, "Video")).toBe(
      "Loop item 3 (Video), on every question asked for it",
    );
  });
});
