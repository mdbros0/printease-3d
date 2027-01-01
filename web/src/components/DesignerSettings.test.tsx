import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { SettingsSpec } from "../library";
import { baseValues, setupBody, type SetupValues } from "../screens/useSetup";
import { DesignerSettings } from "./DesignerSettings";

const spec: SettingsSpec = {
  groups: [["strength", "Strength"]],
  settings: [
    { id: "wall_loops", group: "strength", label: "Walls", kind: "stepper", unit: "", min: 1, max: 10, step: 1, choices: [] },
    { id: "supports", group: "strength", label: "Supports", kind: "toggle", unit: "", min: null, max: null, step: null, choices: [] },
  ],
};
const preset = { wall_loops: 2, supports: false };
const designer = { wall_loops: 3, supports: true };

describe("DesignerSettings", () => {
  it("lists what changes, marks the user's own value and can be switched off", () => {
    const toggle = vi.fn();
    render(<DesignerSettings spec={spec} preset={preset} designer={designer} mine={{ supports: false }} on onToggle={toggle} />);
    expect(screen.getByText("2 → 3")).toBeTruthy();
    expect(screen.getByText("Off (yours)")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Use designer's settings", { selector: "button, input" }));
    expect(toggle).toHaveBeenCalled();
  });

  it("is not shown when the file changes nothing", () => {
    const { container } = render(<DesignerSettings spec={spec} preset={preset} designer={{ wall_loops: 2 }} mine={{}} on onToggle={() => {}} />);
    expect(container.innerHTML).toBe("");
  });

  it("keeps a choice that turns a designer setting back to the preset's value", () => {
    const v = { process: "p", overrides: { supports: false }, slots: {}, colourMode: "multi", singleSlot: null, parts: null,
      bedLevel: true, plateType: "textured", orient: false, profiles: {}, keepMarks: true, useDesigner: true, usePartSettings: true, partSettings: {} } as SetupValues;
    expect(setupBody(v, baseValues(preset, designer, true)).overrides).toEqual({ supports: false });
  });
});
