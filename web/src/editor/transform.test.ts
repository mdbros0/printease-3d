import { BED, compose, decompose, dropToBed, faceDown, fitScale, offBed, worldBounds, type Pose } from "./transform";

// 10 mm cube from (0,0,0) to (10,10,10) as 12 triangles
const cube = (s = 10, ox = 0, oy = 0, oz = 0) => {
  const v = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]].map(([x, y, z]) => [ox + x * s, oy + y * s, oz + z * s]);
  const f = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]];
  return new Float32Array(f.flatMap((t) => t.flatMap((i) => v[i])));
};
const IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
const det3 = (m: number[]) => m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8]);
const close = (a: number[], b: number[], eps = 1e-6) => { expect(a.length).toBe(b.length); a.forEach((v, i) => expect(Math.abs(v - b[i])).toBeLessThan(eps)); };

describe("compose / decompose", () => {
  it("identity pose gives the identity matrix with translation in the last row", () => {
    close(compose({ pos: [0, 0], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, false, false] }), IDENT);
    const m = compose({ pos: [12, 34], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, false, false] });
    expect([m[12], m[13], m[15]]).toEqual([12, 34, 1]);
  });

  it("round-trips poses, including rotation, scale and mirror", () => {
    const poses: Pose[] = [
      { pos: [10, 20], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, false, false] },
      { pos: [100, 50], rot: [15, -30, 75], scale: [1.5, 2, 0.5], mirror: [false, false, false] },
      { pos: [5, 5], rot: [90, 0, 45], scale: [1, 1, 1], mirror: [true, false, false] },
    ];
    for (const p of poses) {
      const m = compose(p);
      close(compose(decompose(m)), m);
    }
    const back = decompose(compose(poses[1]));
    close(back.rot, [15, -30, 75], 1e-4);
    close(back.scale, [1.5, 2, 0.5], 1e-6);
    expect(back.mirror).toEqual([false, false, false]);
  });

  it("round-trips a matrix with a Z rotation read from a file", () => {
    const a = (90 * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
    const m = [c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 40, 60, 0, 1];
    close(compose(decompose(m)), m);
    close(decompose(m).rot, [0, 0, 90], 1e-4);
  });

  it("a mirrored pose has a negative determinant and is detected back", () => {
    const m = compose({ pos: [0, 0], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, true, false] });
    expect(det3(m)).toBeLessThan(0);
    expect(decompose(m).mirror.some(Boolean)).toBe(true);
    expect(det3(compose({ pos: [0, 0], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, false, false] }))).toBeGreaterThan(0);
  });
});

describe("bounds and bed", () => {
  it("worldBounds applies the row-vector matrix", () => {
    const m = [...IDENT]; m[12] = 5; m[13] = 6; m[14] = 7;
    expect(worldBounds(cube(), m)).toEqual({ min: [5, 6, 7], max: [15, 16, 17] });
  });

  it("dropToBed puts the lowest point at z = 0 and keeps x/y", () => {
    const m = [...IDENT]; m[12] = 5; m[13] = 6; m[14] = 7;
    const d = dropToBed(cube(), m);
    expect(worldBounds(cube(), d).min[2]).toBeCloseTo(0);
    expect([d[12], d[13]]).toEqual([5, 6]);
    expect(m[14]).toBe(7); // input untouched
  });

  it("fitScale: a 100 mm cube fits (256 - 10) / 100 with the default margin", () => {
    const b = { min: [0, 0, 0] as [number, number, number], max: [100, 100, 100] as [number, number, number] };
    expect(fitScale(b)).toBeCloseTo(2.46);
  });
  it("fitScale is capped by the tallest side (height too)", () => {
    expect(fitScale({ min: [0, 0, 0], max: [100, 50, 200] })).toBeCloseTo(246 / 200);
    expect(fitScale({ min: [0, 0, 0], max: [10, 10, 10] }, 100, 0)).toBeCloseTo(10);
  });
  it("fitScale of an empty box is 1", () => { expect(fitScale({ min: [0, 0, 0], max: [0, 0, 0] })).toBe(1); });

  it("offBed: inside is null, outside is off, the corner is corner", () => {
    const box = (x0: number, y0: number, x1: number, y1: number) => ({ min: [x0, y0, 0] as [number, number, number], max: [x1, y1, 5] as [number, number, number] });
    expect(offBed(box(10, 30, 50, 80))).toBeNull();
    expect(offBed(box(-1, 30, 50, 80))).toBe("off");
    expect(offBed(box(10, 30, BED + 1, 80))).toBe("off");
    expect(offBed(box(10, -2, 50, 80))).toBe("off");
    expect(offBed(box(230, 5, 250, 15))).toBe("corner");
    expect(offBed(box(200, 5, 245, 15))).toBeNull(); // touches nothing in 246-256
    expect(offBed(box(230, 25, 255, 60))).toBeNull(); // above the corner (y > 20)
    expect(offBed({ min: [10, 10, 0], max: [20, 20, 300] })).toBe("off");
  });
});

describe("faceDown", () => {
  it("turns an upside-down pick (normal +Z) over and sits it on the bed", () => {
    const m = [...IDENT]; m[12] = 100; m[13] = 100; m[14] = 3;
    const r = faceDown([0, 0, 1], m, cube());
    const b = worldBounds(cube(), r);
    expect(b.min[2]).toBeCloseTo(0);
    expect(b.max[2]).toBeCloseTo(10);
    expect((b.min[0] + b.max[0]) / 2).toBeCloseTo(105); // stays where it was
    expect(det3(r)).toBeCloseTo(1);
  });
  it("already down (normal -Z) only drops", () => {
    const r = faceDown([0, 0, -1], IDENT, cube(10, 0, 0, 4));
    close(r.slice(0, 12), IDENT.slice(0, 12));
    expect(worldBounds(cube(10, 0, 0, 4), r).min[2]).toBeCloseTo(0);
  });
  it("a side face (normal +X) ends up on the bed", () => {
    // a 10 x 10 x 30 post lying... stand it on its +X face
    const post = new Float32Array(cube().map((v, i) => (i % 3 === 2 ? v * 3 : v)));
    const r = faceDown([1, 0, 0], IDENT, post);
    const b = worldBounds(post, r);
    expect(b.min[2]).toBeCloseTo(0);
    expect(b.max[2]).toBeCloseTo(10); // now 10 tall
    expect(det3(r)).toBeCloseTo(1);
  });
});
