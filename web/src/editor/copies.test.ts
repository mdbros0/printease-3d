import { describe, expect, it } from "vitest";
import { addModelEntry, copyGroups, MAX_COPIES, removeModel, resetCopies, setCopyCount, withCopies } from "./copies";
import type { PartInfo, PartsFile } from "./parts";

const at = (x: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 50, 0, 1];
const mk = (id: string, name: string, x: number, offset = 0): PartInfo =>
  ({ id, object_id: id.split("#")[0], name, colours: [1], transform: at(x), bbox: [x, 50, 0, x + 20, 70, 10], tris: 12, offset, count: 12 });
const base: PartsFile = { origin: [0, 0], parts: [mk("1#0", "Ring", 10), mk("2#0", "Lid", 80, 12)], positions: new Float32Array(0), colours: new Uint8Array(0) };
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

describe("copies", () => {
  it("adds a part per saved copy id, sharing the base part's mesh", () => {
    const f = withCopies(base, [{ id: "1#0", include: true }, { id: "1#1", include: true, transform: at(40) }, { id: "9#1", include: true }]);
    expect(f.parts.map((p) => p.id)).toEqual(["1#0", "2#0", "1#1"]);
    expect(f.parts[2]).toMatchObject({ name: "Ring", offset: 0, count: 12, object_id: "1" });
    expect(withCopies(base, null)).toBe(base);   // no copies: the very same file, nothing changes
  });

  it("raises the count by stacking new copies on the part and lowering drops the last ones", () => {
    const edits = Object.fromEntries(base.parts.map((p) => [p.id, { include: true, transform: p.transform }]));
    const up = setCopyCount(base, base, edits, "1", 3);
    expect(up.map((p) => p.id)).toEqual(["1#0", "2#0", "1#1", "1#2"]);
    expect(up[2]).toEqual({ id: "1#1", include: true, transform: at(10) });
    const f = withCopies(base, up);
    const e2 = Object.fromEntries(up.map((p) => [p.id, { include: p.include, transform: p.transform ?? at(0) }]));
    expect(setCopyCount(f, base, e2, "1", 2).map((p) => p.id)).toEqual(["1#0", "2#0", "1#1"]);
    expect(setCopyCount(f, base, e2, "1", 1).map((p) => p.id)).toEqual(["1#0", "2#0"]);
    expect(setCopyCount(f, base, e2, "1", 0).map((p) => p.id)).toEqual(["1#0", "2#0"]);    // never below what the plate has
    expect(setCopyCount(base, base, edits, "1", 500).filter((p) => p.id.startsWith("1#"))).toHaveLength(MAX_COPIES);
  });

  it("brings copies that did not fit back when the count is changed again", () => {
    const f = withCopies(base, [{ id: "1#0", include: true }, { id: "1#1", include: false, transform: at(10) }]);
    const edits = { "1#0": { include: true, transform: at(10) }, "1#1": { include: false, transform: at(10) }, "2#0": { include: true, transform: at(80) } };
    const next = setCopyCount(f, base, edits, "1", 3);
    expect(next.filter((p) => p.id.startsWith("1#")).map((p) => p.include)).toEqual([true, true, true]);
  });

  it("groups parts by object and resets copies to the designer poses", () => {
    const f = withCopies(base, [{ id: "1#0", include: true }, { id: "1#1", include: true }]);
    expect(copyGroups(f).map((g) => [g.oid, g.parts.length])).toEqual([["1", 2], ["2", 1]]);
    const moved = { "1#0": { include: false, transform: at(99) }, "1#1": { include: true, transform: at(120) }, "2#0": { include: true, transform: at(77) } };
    const r = resetCopies(f, base, moved);
    expect(r.map((p) => p.id)).toEqual(["1#0", "2#0"]);
    expect(same(r[0], { id: "1#0", include: true, transform: at(10) })).toBe(true);   // the ring is back where the designer put it
    expect(r[1].transform).toEqual(at(77));                                           // the lid was not touched
  });
});

describe("added models", () => {
  const flat: PartsFile = { origin: [0, 0], parts: [{ ...mk("+", "Bar", 108), object_id: "+", offset: 0, count: 2 }], positions: new Float32Array(18).fill(1), colours: new Uint8Array(2) };
  const baseWith = { ...base, positions: new Float32Array(9 * 24), colours: new Uint8Array(24) };
  const M = "0123456789ab";

  it("appends the model's mesh after the plate's and points its parts there", () => {
    const f = withCopies(baseWith, [{ id: `+${M}#0`, include: true, transform: at(108) }, { id: `+${M}#1`, include: true }], { [M]: flat });
    expect(f.parts.map((p) => p.id)).toEqual(["1#0", "2#0", `+${M}#0`, `+${M}#1`]);
    expect(f.parts[2]).toMatchObject({ name: "Bar", offset: 24, count: 2, object_id: `+${M}` });
    expect(f.positions.length).toBe(9 * 26);
    expect(f.positions[9 * 24]).toBe(1);
    expect(withCopies(baseWith, [{ id: `+${M}#0`, include: true }], {}).parts).toHaveLength(2);   // not loaded yet: left out, not broken
  });

  it("copies of an added model, removing it, and reset keeps it at one instance", () => {
    const saved = [{ id: "1#0", include: true }, { id: `+${M}#0`, include: true, transform: at(108) }];
    const f = withCopies(baseWith, saved, { [M]: flat });
    const edits = Object.fromEntries(f.parts.map((p) => [p.id, { include: true, transform: p.transform }]));
    const three = setCopyCount(f, baseWith, edits, `+${M}`, 3);
    expect(three.map((p) => p.id)).toEqual(["1#0", "2#0", `+${M}#0`, `+${M}#1`, `+${M}#2`]);
    const f3 = withCopies(baseWith, three, { [M]: flat });
    const e3 = Object.fromEntries(f3.parts.map((p) => [p.id, { include: true, transform: p.transform }]));
    expect(setCopyCount(f3, baseWith, e3, `+${M}`, 0).map((p) => p.id)).toEqual(["1#0", "2#0", `+${M}#0`]);
    expect(resetCopies(f3, baseWith, e3).map((p) => p.id)).toEqual(["1#0", "2#0", `+${M}#0`]);
    expect(removeModel(f3, e3, `+${M}`).map((p) => p.id)).toEqual(["1#0", "2#0"]);
    expect(addModelEntry(M, flat)).toEqual({ id: `+${M}#0`, include: true, transform: at(108) });
  });
});
