import { describe, expect, it } from "vitest";
import { CURRENT_ALPHA, GHOST_ALPHA, liveToToolpathLayer, paintAlpha } from "./live";

describe("liveToToolpathLayer", () => {
  it("maps 1:1 when totals match", () => expect(liveToToolpathLayer(5, 362, 362)).toBe(5));
  it("scales when totals differ", () => expect(liveToToolpathLayer(181, 362, 724)).toBe(362));
  it("clamps 0 to 1", () => expect(liveToToolpathLayer(0, 362, 362)).toBe(1));
  it("clamps past the end", () => expect(liveToToolpathLayer(400, 362, 362)).toBe(362));
  it("null layer is null", () => expect(liveToToolpathLayer(null, 362, 362)).toBeNull());
  it("unknown total maps directly", () => expect(liveToToolpathLayer(7, null, 362)).toBe(7));
  it("empty toolpath is null", () => expect(liveToToolpathLayer(3, 10, 0)).toBeNull());
  it("zero total maps directly", () => expect(liveToToolpathLayer(4, 0, 10)).toBe(4));
});

describe("paintAlpha", () => {
  const type = [0, 1, 0, 1];
  const tool = [0, 0, 1, 1];
  const alphas = (c: Uint8Array) => [c[3], c[7], c[11], c[15]];

  it("everything solid when nothing is hidden or ghosted", () => {
    const c = new Uint8Array(16);
    paintAlpha(c, type, tool, new Set(), new Set(), null);
    expect(alphas(c)).toEqual([255, 255, 255, 255]);
  });
  it("segments from ghostFrom on are faint", () => {
    const c = new Uint8Array(16);
    paintAlpha(c, type, tool, new Set(), new Set(), 2);
    expect(alphas(c)).toEqual([255, 255, GHOST_ALPHA, GHOST_ALPHA]);
  });
  it("hiding a type or tool wins over ghosting", () => {
    const c = new Uint8Array(16);
    paintAlpha(c, type, tool, new Set([1]), new Set(), 2);
    expect(alphas(c)).toEqual([255, 0, GHOST_ALPHA, 0]);
    paintAlpha(c, type, tool, new Set(), new Set([1]), 1);
    expect(alphas(c)).toEqual([255, GHOST_ALPHA, 0, 0]);
  });
  it("segments of the layer printing now, from currentFrom up to ghostFrom, are marked", () => {
    const c = new Uint8Array(16);
    paintAlpha(c, type, tool, new Set(), new Set(), 3, 1);
    expect(alphas(c)).toEqual([255, CURRENT_ALPHA, CURRENT_ALPHA, GHOST_ALPHA]);
  });
  it("hiding wins over the printing-now mark", () => {
    const c = new Uint8Array(16);
    paintAlpha(c, type, tool, new Set([1]), new Set(), 3, 1);
    expect(alphas(c)).toEqual([255, 0, CURRENT_ALPHA, 0]);
  });
  it("the printing-now mark is distinct from solid, faint and hidden", () => {
    expect(new Set([0, GHOST_ALPHA, CURRENT_ALPHA, 255]).size).toBe(4);
    expect(CURRENT_ALPHA / 255).toBeGreaterThan(0.5);
  });
  it("ghost alpha is faint but not hidden", () => {
    expect(GHOST_ALPHA).toBe(40);
  });
});
