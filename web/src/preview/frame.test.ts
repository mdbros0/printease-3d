import { frame, BED } from "./scene";
import type { Toolpath } from "./toolpath";

const tp = (a: number[], b: number[]) => ({ segStart: new Float32Array(a), segEnd: new Float32Array(b) }) as unknown as Toolpath;

describe("frame", () => {
  it("keeps the bed view for a model that fits", () => {
    expect(frame(tp([100, 100, 0], [150, 150, 40]))).toEqual({ cx: BED / 2, cy: BED / 2, k: 1, r: expect.any(Number) });
  });
  it("backs off and re-centres for a model bigger than the bed", () => {
    const f = frame(tp([-100, -50, 0], [400, 450, 90]));
    expect(f.k).toBeGreaterThan(2);
    expect(f.cx).toBeCloseTo(150); expect(f.cy).toBeCloseTo(200);
  });
  it("copes with an empty toolpath", () => {
    expect(frame(tp([], [])).k).toBe(1);
  });
});
