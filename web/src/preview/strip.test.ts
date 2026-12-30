import { describe, expect, it } from "vitest";
import { strip } from "./scene";

/** Every triangle must face the way its declared normal points, or the strip vanishes from that side. */
function facing(sides: boolean) {
  const g = strip(sides);
  const p = g.getAttribute("position"), n = g.getAttribute("normal"), idx = g.index!;
  const out: number[] = [];
  for (let t = 0; t < idx.count; t += 3) {
    const [a, b, c] = [idx.getX(t), idx.getX(t + 1), idx.getX(t + 2)];
    const u = [p.getX(b) - p.getX(a), p.getY(b) - p.getY(a), p.getZ(b) - p.getZ(a)];
    const v = [p.getX(c) - p.getX(a), p.getY(c) - p.getY(a), p.getZ(c) - p.getZ(a)];
    const cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    out.push(cross[0] * n.getX(a) + cross[1] * n.getY(a) + cross[2] * n.getZ(a));
  }
  return { tris: idx.count / 3, dots: out };
}

describe("strip", () => {
  it("has 6 triangles, all facing outward, with sides", () => {
    const { tris, dots } = facing(true);
    expect(tris).toBe(6);
    expect(dots.every((d) => d > 0)).toBe(true);
  });
  it("adds one two-sided wall (4 triangles) for big files", () => {
    expect(strip(false, true).index!.count / 3).toBe(4);
  });
  it("has just the top (2 triangles) for big files", () => {
    const { tris, dots } = facing(false);
    expect(tris).toBe(2);
    expect(dots.every((d) => d > 0)).toBe(true);
  });
});
