import { fileColours, loadToolpath, parseToolpath, ToolpathHttpError } from "./toolpath";

/** Mirror of the backend writer (src/printhub/library/toolpath.py) for the Task 3 `test_layers_types_tools` G-code. */
export function buildBuffer(opts: { magic?: string; version?: number } = {}): ArrayBuffer {
  const types = ["Outer wall", "Sparse infill"];
  const enc = new TextEncoder();
  const head: number[] = [];
  const u16 = (v: number) => head.push(v & 255, v >> 8);
  const u32 = (v: number) => head.push(v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >>> 24) & 255);
  head.push(...enc.encode(opts.magic ?? "PHTP"));
  u16(opts.version ?? 1); u16(types.length);
  for (const t of types) { const b = enc.encode(t); head.push(b.length, ...b); }
  u32(2); u32(4); u32(1);
  while (head.length % 4) head.push(0);
  const segStart = [1, 1, 0.2, 10, 0, 0.2, 10, 10, 0.4, 0, 10, 0.4]; // illustrative values
  const segEnd = [10, 0, 0.2, 10, 10, 0.2, 0, 10, 0.4, 0, 0, 0.4];
  const travStart = [0, 0, 0.2];
  const travEnd = [1, 1, 0.2];
  const nseg = 4;
  const size = head.length + 2 * 16 + 4 * (segStart.length * 2 + 6) + nseg * (1 + 1 + 2 + 1);
  const buf = new ArrayBuffer(size);
  const dv = new DataView(buf);
  new Uint8Array(buf).set(head);
  let o = head.length;
  for (const [z, h, s, t] of [[0.2, 0.2, 0, 0], [0.4, 0.2, 2, 1]]) {
    dv.setFloat32(o, z, true); dv.setFloat32(o + 4, h, true); dv.setUint32(o + 8, s, true); dv.setUint32(o + 12, t, true); o += 16;
  }
  for (const arr of [segStart, segEnd, travStart, travEnd]) for (const v of arr) { dv.setFloat32(o, v, true); o += 4; }
  for (const v of [0, 0, 1, 1]) dv.setUint8(o++, v); // type
  for (const v of [0, 0, 1, 1]) dv.setUint8(o++, v); // tool
  for (const v of [100, 100, 150, 150]) { dv.setUint16(o, v, true); o += 2; } // speed (may be unaligned)
  for (const v of [45, 45, 0, 0]) dv.setUint8(o++, v); // width
  return buf;
}

describe("parseToolpath", () => {
  it("reads layers, types, tools and arrays", () => {
    const tp = parseToolpath(buildBuffer());
    expect(tp.types).toEqual(["Outer wall", "Sparse infill"]);
    expect(tp.layers).toHaveLength(2);
    expect(tp.layers[1]).toEqual({ z: expect.closeTo(0.4, 5), height: expect.closeTo(0.2, 5), firstSeg: 2, firstTravel: 1 });
    expect(tp.segStart).toHaveLength(12);
    expect(Array.from(tp.segEnd.slice(3, 6))).toEqual([10, 10, expect.closeTo(0.2, 5)]);
    expect(tp.travStart).toHaveLength(3);
    expect(tp.travEnd).toHaveLength(3);
    expect(Array.from(tp.type)).toEqual([0, 0, 1, 1]);
    expect(Array.from(tp.tool)).toEqual([0, 0, 1, 1]);
    expect(Array.from(tp.speed)).toEqual([100, 100, 150, 150]);
    expect(Array.from(tp.width)).toEqual([45, 45, 0, 0]);
  });

  it("throws on bad magic or version", () => {
    expect(() => parseToolpath(buildBuffer({ magic: "NOPE" }))).toThrow(/toolpath/i);
    expect(() => parseToolpath(buildBuffer({ version: 2 }))).toThrow(/version/i);
  });
});

describe("fileColours", () => {
  it("reads the server's per-tool colours, empty for unknown", () => {
    expect(fileColours("#000000;#FFFFFF;")).toEqual(["#000000", "#FFFFFF", ""]);
    expect(fileColours(null)).toEqual([]);
    expect(fileColours("")).toEqual([]);
  });
});

describe("loadToolpath", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("throws a ToolpathHttpError with the server's detail", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "The layer view needs the file; it can be read when the printer isn't printing" }), { status: 409 })));
    const err = await loadToolpath("/api/files/a.gcode/toolpath").catch((e) => e);
    expect(err).toBeInstanceOf(ToolpathHttpError);
    expect(err.status).toBe(409);
    expect(err.detail).toBe("The layer view needs the file; it can be read when the printer isn't printing");
  });
  it("has no detail when the body is not JSON", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("oops", { status: 500 })));
    const err = await loadToolpath("/x").catch((e) => e);
    expect(err).toBeInstanceOf(ToolpathHttpError);
    expect(err.status).toBe(500);
    expect(err.detail).toBeNull();
  });
});
