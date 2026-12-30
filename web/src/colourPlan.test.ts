import { fileTools, mergedBySlot } from "./colourPlan";
import type { ModelInfo } from "./library";

const INFO: ModelInfo = {
  kind: "bambu", app: "x", colours_known: true,
  filaments: [{ index: 1, colour: "#ffffff", type: "PLA" }, { index: 2, colour: null, type: "PETG" }],
  plates: [],
};
const plate = (colours: number[]) => ({ index: 1, name: "P", objects: [], colours, missing_colours: [], thumbnail: null });

describe("fileTools", () => {
  it("maps colour numbers to filament colour and type", () => {
    expect(fileTools(INFO, plate([1, 2]))).toEqual([
      { t: 1, color: "#ffffff", name: "PLA" }, { t: 2, color: "#808080", name: "PETG" }]);
  });
  it("uses grey PLA for a colour the file does not define", () => {
    expect(fileTools(INFO, plate([5]))).toEqual([{ t: 5, color: "#808080", name: "PLA" }]);
  });
  it("gives one colour when the plate lists none", () => {
    expect(fileTools(INFO, plate([]))).toEqual([{ t: 1, color: "#ffffff", name: "PLA" }]);
  });
});

describe("mergedBySlot", () => {
  it("lists only trays shared by several colours", () => {
    expect(mergedBySlot({ 1: 0, 2: 1, 3: 1, 5: 1 })).toEqual({ 1: [2, 3, 5] });
    expect(mergedBySlot({ 1: 0, 2: 1 })).toEqual({});
  });
});
