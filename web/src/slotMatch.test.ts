import { preselect, rgbDistance } from "./slotMatch";
import { PRINTING } from "./fixtures";

const slots = PRINTING.canvas; // white, black, red, grey PLA

describe("preselect", () => {
  it("picks the loaded slot of the same material with the nearest colour", () => {
    const m = preselect([{ t: 0, color: "#808080", name: "PLA" }, { t: 1, color: "#101010", name: "PLA" }], slots);
    expect(m).toEqual({ 0: 3, 1: 1 });
  });

  it("ignores empty slots", () => {
    const s = slots.map((x) => (x.tray_id === 3 ? { ...x, status: 0 } : x));
    expect(preselect([{ t: 0, color: "#808080", name: "PLA" }], s)[0]).not.toBe(3);
  });

  it("falls back to nearest colour when no slot has the material", () => {
    expect(preselect([{ t: 0, color: "#EE1111", name: "PETG" }], slots)).toEqual({ 0: 2 });
  });

  it("measures colour distance", () => {
    expect(rgbDistance("#000000", "#000000")).toBe(0);
    expect(rgbDistance("#000000", "#FFFFFF")).toBeGreaterThan(rgbDistance("#000000", "#808080"));
    expect(rgbDistance("bad", "#000000")).toBe(Infinity);
  });
});
