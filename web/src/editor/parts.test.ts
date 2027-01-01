import { editedFootprints, footprints, marksOf, parseParts, type PartsFile } from "./parts";

function build(parts: object[], tris: number, extra: object = {}): ArrayBuffer {
  const head = new TextEncoder().encode(JSON.stringify({ version: 1, origin: [10, -20], parts, ...extra }));
  const pad = (-(4 + head.length)) & 3;
  const buf = new ArrayBuffer(4 + head.length + pad + tris * 37);
  new DataView(buf).setUint32(0, head.length, true);
  new Uint8Array(buf).set(head, 4);
  const base = 4 + head.length + pad;
  const f = new Float32Array(buf, base, tris * 9);
  for (let i = 0; i < f.length; i++) f[i] = i;
  new Uint8Array(buf, base + tris * 36, tris).set(Array.from({ length: tris }, (_, i) => i + 1));
  return buf;
}
const part = (id: string, offset: number, count: number, bbox: number[]) =>
  ({ id, object_id: "1", name: "a", colours: [1], transform: [], bbox, tris: count, offset, count });

describe("parseParts", () => {
  it("reads origin, parts, positions and colours", () => {
    const r = parseParts(build([part("1#0", 0, 2, [0, 0, 0, 1, 1, 1]), part("2#0", 2, 1, [5, 5, 0, 6, 7, 1])], 3));
    expect(r.origin).toEqual([10, -20]);
    expect(r.parts.map((p) => p.id)).toEqual(["1#0", "2#0"]);
    expect(r.positions).toHaveLength(27);
    expect(r.positions[26]).toBe(26);
    expect(Array.from(r.colours)).toEqual([1, 2, 3]);
  });
  it("says when the model has the designer's support marks", () => {
    const parts = [part("+", 0, 1, [0, 0, 0, 1, 1, 1])];
    expect(parseParts(build(parts, 1, { support_marks: true })).support_marks).toBe(true);
    expect(parseParts(build(parts, 1))).not.toHaveProperty("support_marks");
    const own = { part_settings: { values: { wall_loops: 4 }, areas: [] }, settings_lost: ["Brim"] };
    expect(parseParts(build(parts, 1, own))).toMatchObject(own);
    expect(parseParts(build(parts, 1))).not.toHaveProperty("settings_lost");
  });
  it("rejects a truncated file", () => {
    expect(() => parseParts(build([part("1#0", 0, 2, [0, 0, 0, 1, 1, 1])], 2).slice(0, 60))).toThrow(/truncated/);
  });
  it("footprints are the bbox rectangles", () => {
    expect(footprints([{ bbox: [1, 2, 0, 3, 5, 9] }])).toEqual([[[1, 2], [3, 2], [3, 5], [1, 5]]]);
  });
});

describe("editedFootprints", () => {
  const T = (x: number, y: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, 0, 1];
  const file = {
    origin: [0, 0],
    parts: [{ id: "a", bbox: [0, 0, 0, 10, 10, 5], offset: 0, count: 1, transform: T(0, 0) },
            { id: "b", bbox: [50, 50, 0, 60, 60, 5], offset: 0, count: 1, transform: T(50, 50) }],
    positions: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 5]),
    colours: new Uint8Array(1),
  } as unknown as PartsFile;

  it("without edits it is the file's footprints", () => {
    expect(editedFootprints(file, undefined)).toEqual(footprints(file.parts));
  });

  it("moved parts are drawn where they were moved, skipped parts are left out", () => {
    const out = editedFootprints(file, [
      { id: "a", include: true, transform: T(100, 20) },
      { id: "b", include: false, transform: T(50, 50) },
    ]);
    expect(out).toEqual([[[100, 20], [110, 20], [110, 30], [100, 30]]]);
  });
});

describe("marksOf", () => {
  const file = (...ids: string[]) => ({ origin: [0, 0], positions: new Float32Array(0), colours: new Uint8Array(0),
    parts: ids.map((id) => ({ id })) }) as unknown as PartsFile;
  const marks = { base: file("1#0", "2#0", "2#1"), added: { aaa: file("+") } };
  it("finds a part's marks, a copy's from its object and an added model's from that model", () => {
    expect(marksOf(marks, "2#1")).toEqual({ file: marks.base, part: { id: "2#1" } });
    expect(marksOf(marks, "1#5")?.part.id).toBe("1#0");
    expect(marksOf(marks, "+aaa#2")).toEqual({ file: marks.added.aaa, part: { id: "+" } });
    expect(marksOf(marks, "3#0")).toBeNull();
    expect(marksOf(marks, "+bbb#0")).toBeNull();
  });
});
