import { applyLook, changePart, copyPart, differences, editsFor, ownValue, partValues, lookOf, printedLines, resetParts, shared } from "./partSettings";
import type { SettingsSpec } from "./library";

const spec = { groups: [], settings: [
  { id: "layer_height", group: "quality", label: "Layer height", kind: "stepper", unit: "mm", min: 0.08, max: 0.32, step: 0.04, choices: [] },
  { id: "wall_loops", group: "strength", label: "Walls", kind: "stepper", unit: "", min: 1, max: 10, step: 1, choices: [] },
  { id: "supports", group: "support", label: "Supports", kind: "toggle", unit: "", min: null, max: null, step: null, choices: [] },
  { id: "brim_type", group: "adhesion", label: "Brim", kind: "choice", unit: "", min: null, max: null, step: null, choices: [["no_brim", "Off"], ["outer_only", "Outer only"]] },
] } as SettingsSpec;
const plate = { layer_height: 0.2, wall_loops: 2, supports: true, brim_type: "no_brim" };
const own = { "1": { values: { wall_loops: 4, supports: false }, areas: [{ name: "Rib", kind: "modifier" as const, values: { wall_loops: 8 } }, { name: "Skin", kind: "mesh" as const, values: { wall_loops: 6 } }] } };

describe("settings of single parts", () => {
  it("the user's edit goes before the designer's value, and null means same as the plate", () => {
    expect(partValues(own["1"], undefined)).toEqual({ wall_loops: 4, supports: false });
    expect(partValues(own["1"], { wall_loops: 5, layer_height: 0.12 })).toEqual({ wall_loops: 5, supports: false, layer_height: 0.12 });
    expect(partValues(own["1"], { wall_loops: null })).toEqual({ supports: false });
  });

  it("lists only what differs from the plate, in plain words", () => {
    expect(differences(spec, plate, { wall_loops: 4, layer_height: 0.2, brim_type: "outer_only" })).toEqual(["Walls 4", "Brim Outer only"]);
    expect(differences(spec, plate, { supports: false })).toEqual(["Supports Off"]);
  });

  it("says a layer height in short", () => {
    expect(differences(spec, plate, { layer_height: 0.12 })).toEqual(["Layer 0.12 mm"]);
  });

  it("supports of single parts stay off while the plate's are off", () => {
    expect(differences(spec, { ...plate, supports: false }, { supports: true, wall_loops: 4 })).toEqual(["Walls 4"]);
  });

  it("changes several parts at once; the designer's own value needs no edit", () => {
    const own = { "1": { values: { wall_loops: 4 }, areas: [] } };
    let e = changePart({}, own, ["1", "2"], "wall_loops", 4);
    expect(e).toEqual({ "2": { wall_loops: 4 } });
    e = changePart(e, own, ["1", "2"], "wall_loops", null);
    expect(e).toEqual({ "1": { wall_loops: null } });   // part 2 has nothing to take away
  });

  it("an area made of its own mesh also counts as something to take away", () => {
    const only = { "3": { values: {}, areas: [{ name: "Skin", kind: "mesh" as const, values: { wall_loops: 6 } }] } };
    expect(changePart({}, only, ["3"], "wall_loops", null)).toEqual({ "3": { wall_loops: null } });
  });

  it("reset goes back to the designer's", () => {
    expect(resetParts({ "1": { wall_loops: null }, "2": { wall_loops: 4 } }, ["1"])).toEqual({ "2": { wall_loops: 4 } });
  });

  it("a value shared by the picked parts, or mixed", () => {
    expect(shared([{ wall_loops: 4 }, { wall_loops: 4 }], "wall_loops")).toEqual({ value: 4, mixed: false });
    expect(shared([{ wall_loops: 4 }, {}], "wall_loops")).toEqual({ value: undefined, mixed: true });
    expect(shared([{}, {}], "wall_loops")).toEqual({ value: undefined, mixed: false });
  });

  it("sends only the parts that are on the plate", () => {
    expect(editsFor({ "1": { wall_loops: 4 }, "+aaaaaaaaaaaa": { wall_loops: 3 }, "9": { wall_loops: 1 } }, ["1", "2"])).toEqual({ "1": { wall_loops: 4 } });
  });

  it("knows whose value it is", () => {
    expect(ownValue(own["1"], undefined, "wall_loops")).toBe("designer");
    expect(ownValue(own["1"], { wall_loops: 5 }, "wall_loops")).toBe("yours");
    expect(ownValue(own["1"], { wall_loops: null }, "wall_loops")).toBe("plate");
    expect(ownValue(undefined, undefined, "wall_loops")).toBe("plate");
  });

  it("a quick choice sets walls, infill and layer height together, and is recognised again", () => {
    const e = applyLook({ "1": { brim_type: "outer_only" } }, {}, ["1", "2"], "fast");
    expect(e["1"]).toEqual({ brim_type: "outer_only", wall_loops: 2, sparse_infill_density: 10, layer_height: 0.28 });
    expect(e["2"]).toEqual({ wall_loops: 2, sparse_infill_density: 10, layer_height: 0.28 });
    expect(lookOf([e["1"], e["2"]])).toBe("fast");
    const strong = applyLook(e, {}, ["1"], "strong");
    expect(strong["1"]).not.toHaveProperty("layer_height");   // strong keeps the plate's layer height
    expect(lookOf([strong["1"], strong["2"]])).toBeNull();
  });

  it("copies everything one part prints with to others, also what it leaves to the plate", () => {
    const own = { "1": { values: { wall_loops: 4 }, areas: [] }, "2": { values: { layer_height: 0.12 }, areas: [] } };
    const e = copyPart({ "1": { brim_type: "outer_only" }, "3": { sparse_infill_density: 40 } }, own, "1", ["2", "3"]);
    expect(e["1"]).toEqual({ brim_type: "outer_only" });
    expect(partValues(own["2"], e["2"])).toEqual({ wall_loops: 4, brim_type: "outer_only" });
    expect(partValues(undefined, e["3"])).toEqual({ wall_loops: 4, brim_type: "outer_only" });
  });

  it("the parts of a finished slice in plain words", () => {
    expect(printedLines(spec, [{ name: "Lid.stl_2", values: { wall_loops: 4, layer_height: 0.12 }, areas: [{ name: "Rib", values: { wall_loops: 8 } }] }]))
      .toEqual([{ name: "Lid 2", text: ["Layer 0.12 mm", "Walls 4", "Rib: Walls 8"] }]);
    expect(printedLines(spec, undefined)).toEqual([]);
  });
});
