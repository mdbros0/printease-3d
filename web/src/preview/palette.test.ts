import { colourFor, onDark, speedColour, speedRange, TYPE_COLOURS, makeContext } from "./palette";
import type { Toolpath } from "./toolpath";

const tp = {
  types: ["Outer wall", "Mystery"], layers: [], segStart: new Float32Array(6), segEnd: new Float32Array(6),
  travStart: new Float32Array(0), travEnd: new Float32Array(0), type: Uint8Array.from([0, 1]),
  tool: Uint8Array.from([0, 1]), speed: Uint16Array.from([10, 500]), width: Uint8Array.from([0, 0]),
} as Toolpath;

describe("palette", () => {
  it("speed gradient runs blue to red", () => {
    expect(speedColour(10, 10, 500)).toEqual([0, 0, 255]);
    expect(speedColour(500, 10, 500)).toEqual([255, 0, 0]);
    const mid = speedColour(255, 10, 500);
    expect(mid[1]).toBeGreaterThan(200); // greenish in the middle
    expect(speedColour(5, 10, 500)).toEqual([0, 0, 255]); // clamps
    expect(speedColour(7, 7, 7)).toEqual([0, 0, 255]); // flat range
  });
  it("has the spec type colours and a grey fallback", () => {
    expect(TYPE_COLOURS["Outer wall"]).toBe("#f97316");
    const ctx = makeContext(tp, ["#ff0000", "#00ff00"]);
    expect(colourFor("type", 0, tp, ctx)).toEqual([0xf9, 0x73, 0x16]);
    expect(colourFor("type", 1, tp, ctx)).toEqual([0x8a, 0x8a, 0x8a]);
  });
  it("colours by tool and speed", () => {
    const ctx = makeContext(tp, ["#ff0000", "#00ff00"]);
    expect(colourFor("filament", 1, tp, ctx)).toEqual([0, 255, 0]);
    expect(colourFor("speed", 0, tp, ctx)).toEqual([0, 0, 255]);
    expect(colourFor("speed", 1, tp, ctx)).toEqual([255, 0, 0]);
    expect(speedRange(tp)).toEqual([10, 500]);
  });
});

describe("onDark", () => {
  it("lifts black and near-black so a part shows against the dark plate", () => {
    expect(onDark("#000000")).toBe("#3a3a3a");
    expect(onDark("#101010")).toBe("#3a3a3a");
  });
  it("leaves ordinary colours alone", () => {
    expect(onDark("#00ff40")).toBe("#00ff40");
    expect(onDark("#ffffff")).toBe("#ffffff");
    expect(onDark("#3a3a3a")).toBe("#3a3a3a");
  });
});

describe("makeContext tool colours", () => {
  it("shows a black filament as dark grey so the toolpath is visible", () => {
    const ctx = makeContext(tp, ["#000000"]);
    expect(ctx.toolColours[0]).toEqual([0x3a, 0x3a, 0x3a]);
  });
});
