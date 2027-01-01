import { describe, expect, it } from "vitest";
import { countOverrides, diffOverrides, effective, groupSummary, qualityOf, singleColourSlots, stepValue, type SettingSpec, hiddenSettings } from "./settings";

const spec = (o: Partial<SettingSpec>): SettingSpec => ({
  id: "x", group: "g", label: "X", kind: "stepper", unit: "", min: 0, max: 10, step: 1, choices: [], ...o,
});

describe("qualityOf", () => {
  it("maps the chip layer heights", () => {
    expect(qualityOf(0.28)).toBe("draft");
    expect(qualityOf(0.2)).toBe("standard");
    expect(qualityOf(0.12)).toBe("quality");
  });
  it("is null between chips", () => expect(qualityOf(0.24)).toBeNull());
});

describe("countOverrides / effective", () => {
  it("counts only keys that differ from the preset", () => {
    expect(countOverrides({ wall_loops: 2 }, { wall_loops: 2 })).toBe(0);
    expect(countOverrides({ wall_loops: 3, layer_height: 0.2 }, { wall_loops: 2, layer_height: 0.2 })).toBe(1);
    expect(countOverrides({ supports: true }, {})).toBe(1);
  });
  it("merges overrides over the preset", () => {
    expect(effective({ a: 2 }, { a: 1, b: 1 })).toEqual({ a: 2, b: 1 });
  });
});

describe("groupSummary", () => {
  it("summarises support", () => {
    expect(groupSummary("support", { supports: true, support_style: "trees", support_on_build_plate_only: true }))
      .toBe("On · Trees · plate only");
    expect(groupSummary("support", { supports: true, support_style: "grid", support_on_build_plate_only: false }))
      .toBe("On · Grid");
    expect(groupSummary("support", { supports: true, support_style: "trees", support_coverage: "painted" }))
      .toBe("On · Trees · only where painted");
    expect(groupSummary("support", { supports: false })).toBe("Off");
  });
  it("summarises strength", () => {
    expect(groupSummary("strength", { wall_loops: 2, sparse_infill_density: 15, sparse_infill_pattern: "grid" }))
      .toBe("2 walls · 15% infill · Grid");
    expect(groupSummary("strength", { wall_loops: 1, sparse_infill_density: 0, sparse_infill_pattern: "gyroid" }))
      .toBe("1 wall · 0% infill · Gyroid");
  });
  it("summarises surfaces", () => {
    expect(groupSummary("surfaces", { layer_height: 0.2, top_shell_layers: 5, bottom_shell_layers: 3 }))
      .toBe("0.20 mm · 5 top · 3 bottom");
  });
});

describe("stepValue", () => {
  it("clamps at the limits", () => {
    expect(stepValue(spec({ max: 10 }), 10, 1)).toBe(10);
    expect(stepValue(spec({ min: 1 }), 1, -1)).toBe(1);
  });
  it("rounds to the step without float noise", () => {
    expect(stepValue(spec({ min: 0.08, max: 0.32, step: 0.04 }), 0.2, 1)).toBe(0.24);
    expect(stepValue(spec({ min: 0.08, max: 0.32, step: 0.04 }), 0.2, -1)).toBe(0.16);
    expect(stepValue(spec({ min: 0, max: 100, step: 5 }), 15, 1)).toBe(20);
  });
});

describe("singleColourSlots", () => {
  it("puts every tool on one slot", () => {
    expect(singleColourSlots([1, 2, 3], 1)).toEqual({ 1: 1, 2: 1, 3: 1 });
  });
});

describe("diffOverrides", () => {
  it("keeps only keys that differ from the preset", () => {
    expect(diffOverrides({ wall_loops: 2, layer_height: 0.2 }, { wall_loops: 3, layer_height: 0.2 })).toEqual({ wall_loops: 2 });
  });
});

describe("hiddenSettings", () => {
  it("hides the prime tower for one filament, not when support uses a second slot", () => {
    expect(hiddenSettings({}, [1])).toContain("enable_prime_tower");
    expect(hiddenSettings({}, [0, 1])).not.toContain("enable_prime_tower");
    expect(hiddenSettings({ supports: true, support_material: "3" }, [1])).not.toContain("enable_prime_tower");
  });
  it("keeps the support style on screen when only critical areas are supported", () => {
    expect(hiddenSettings({ support_coverage: "critical" }, [0])).not.toContain("support_style");
  });
});
