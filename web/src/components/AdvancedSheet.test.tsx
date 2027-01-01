import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AdvancedSheet } from "./AdvancedSheet";
import { mockApi } from "../testing";
import type { SettingsSpec } from "../library";

const spec: SettingsSpec = {
  groups: [["quality", "Quality"], ["strength", "Strength"], ["adhesion", "Adhesion"]],
  settings: [
    { id: "layer_height", group: "quality", label: "Layer height", kind: "stepper", unit: "mm", min: 0.08, max: 0.32, step: 0.04, choices: [] },
    { id: "wall_loops", group: "strength", label: "Walls", kind: "stepper", unit: "", min: 1, max: 10, step: 1, choices: [] },
    { id: "sparse_infill_pattern", group: "strength", label: "Infill pattern", kind: "choice", unit: "", min: null, max: null, step: null,
      choices: [["grid", "Grid"], ["gyroid", "Gyroid"], ["cubic", "Cubic"], ["lightning", "Lightning"]] },
    { id: "brim_type", group: "adhesion", label: "Brim", kind: "choice", unit: "", min: null, max: null, step: null,
      choices: [["no_brim", "Off"], ["auto_brim", "Auto"], ["outer_only", "Outer only"]] },
    { id: "support_on_build_plate_only", group: "adhesion", label: "Plate only", kind: "toggle", unit: "", min: null, max: null, step: null, choices: [] },
  ],
};
const preset = { layer_height: 0.2, wall_loops: 3, sparse_infill_pattern: "grid", brim_type: "no_brim", support_on_build_plate_only: false };
const props = (o = {}) => ({
  spec, values: {}, preset, process: "0.20 Balanced", open: true, onChange: vi.fn(), onReset: vi.fn(), onApplyPreset: vi.fn(), onClose: vi.fn(), ...o,
});
afterEach(() => vi.unstubAllGlobals());

describe("AdvancedSheet", () => {
  it("renders nothing when closed", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    render(<AdvancedSheet {...props({ open: false })} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("has the title, the preset line and starts with the asked group open", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    render(<AdvancedSheet {...props({ group: "strength" })} />);
    expect(screen.getByRole("heading", { name: "Advanced settings" })).toBeInTheDocument();
    expect(screen.getByText("Based on the 0.20 Balanced preset")).toBeInTheDocument();
    expect(screen.getByLabelText("Increase Walls")).toBeInTheDocument();
    expect(screen.queryByLabelText("Increase Layer height")).toBeNull();
  });

  it("with critical-only support shows Trees, and picking another style goes back to Auto", async () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const onChange = vi.fn();
    const support: SettingsSpec = { groups: [["support", "Support"]], settings: [
      { id: "support_style", group: "support", label: "Support style", kind: "choice", unit: "", min: null, max: null, step: null,
        choices: [["grid", "Grid"], ["snug", "Snug"], ["trees", "Trees"]] }] };
    render(<AdvancedSheet {...props({ spec: support, group: "support", onChange,
      preset: { support_style: "grid", support_coverage: "critical" } })} />);
    expect(screen.getByRole("radio", { name: "Trees" })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "Grid" }));
    expect(onChange).toHaveBeenCalledWith("support_coverage", "auto");
    expect(onChange).toHaveBeenLastCalledWith("support_style", "grid");
  });

  it("offers Painted only just where there are painted supports", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const spec: SettingsSpec = { groups: [["support", "Support"]], settings: [
      { id: "support_coverage", group: "support", label: "Support areas", kind: "choice", unit: "", min: null, max: null, step: null,
        choices: [["auto", "Auto"], ["critical", "Critical only"], ["painted", "Painted only"]] }] };
    const at = (support_coverage: string, marks: boolean) => props({ spec, group: "support", marks, preset: { support_coverage } });
    const { rerender } = render(<AdvancedSheet {...at("auto", false)} />);
    expect(screen.queryByText(/painted/i)).toBeNull();
    rerender(<AdvancedSheet {...at("auto", true)} />);
    // three long labels do not fit beside the name on a phone: a list instead of buttons
    expect(within(screen.getByRole("combobox", { name: "Support areas" })).getByText("Only where painted")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Auto + painted" })).toBeInTheDocument();
    rerender(<AdvancedSheet {...at("painted", false)} />);   // already chosen: shown as it is
    expect(screen.getByRole("combobox", { name: "Support areas" })).toHaveValue("painted");
  });

  it("lets a number be typed, kept in range", async () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const onChange = vi.fn();
    render(<AdvancedSheet {...props({ group: "strength", onChange })} />);
    await userEvent.click(screen.getByLabelText("Type Walls"));
    await userEvent.clear(screen.getByLabelText("Walls value"));
    await userEvent.type(screen.getByLabelText("Walls value"), "7{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("wall_loops", 7);
    await userEvent.click(screen.getByLabelText("Type Walls"));
    await userEvent.clear(screen.getByLabelText("Walls value"));
    await userEvent.type(screen.getByLabelText("Walls value"), "99{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("wall_loops", 10);
  });

  it("steppers call onChange with the stepped value; clamped at the ends", async () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const p = props({ group: "strength", values: { wall_loops: 10 } });
    render(<AdvancedSheet {...p} />);
    await userEvent.click(screen.getByLabelText("Decrease Walls"));
    expect(p.onChange).toHaveBeenCalledWith("wall_loops", 9);
    expect(screen.getByLabelText("Increase Walls")).toBeDisabled();
  });

  it("uses a segmented control for three choices and a select for more", async () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const p = props();
    render(<AdvancedSheet {...p} />);
    await userEvent.click(screen.getByRole("button", { name: /Strength/ }));
    await userEvent.click(screen.getByRole("button", { name: /Adhesion/ }));
    await userEvent.selectOptions(screen.getByLabelText("Infill pattern"), "gyroid");
    expect(p.onChange).toHaveBeenCalledWith("sparse_infill_pattern", "gyroid");
    await userEvent.click(screen.getByRole("radio", { name: "Auto" }));
    expect(p.onChange).toHaveBeenCalledWith("brim_type", "auto_brim");
    await userEvent.click(screen.getByRole("switch", { name: "Plate only" }));
    expect(p.onChange).toHaveBeenCalledWith("support_on_build_plate_only", true);
  });

  it("warns under Brim when it is Auto, since OrcaSlicer may add none", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const { unmount } = render(<AdvancedSheet {...props({ group: "adhesion", values: { brim_type: "auto_brim" } })} />);
    expect(screen.getByText(/Auto may add no brim at all/)).toBeInTheDocument();
    unmount();
    render(<AdvancedSheet {...props({ group: "adhesion", values: { brim_type: "outer_only" } })} />);
    expect(screen.queryByText(/Auto may add no brim at all/)).toBeNull();
  });

  describe("travel and infill switches", () => {
    const sw = (id: string, group: string, label: string, help: string) => (
      { id, group, label, help, kind: "toggle" as const, unit: "", min: null, max: null, step: null, choices: [] as [string, string][] });
    const travel: SettingsSpec = {
      groups: [["strength", "Strength"], ["advanced", "Advanced"]],
      settings: [
        ...spec.settings.filter((s) => s.id === "sparse_infill_pattern"),
        sw("infill_combination", "strength", "Combine infill layers", "Not for tiny or dense parts."),
        sw("reduce_infill_retraction", "advanced", "Skip retraction inside infill", "Best with Gyroid or Crosshatch, not Grid."),
        sw("reduce_crossing_wall", "advanced", "Avoid crossing walls", "Off is faster but can leave strings."),
      ],
    };
    const base = { sparse_infill_pattern: "gyroid", infill_combination: false, reduce_infill_retraction: true, reduce_crossing_wall: true };
    const show = (group: string, values = {}) => {
      mockApi({ "GET /api/settings/presets": { body: [] } });
      const p = props({ spec: travel, preset: base, group, values });
      return { ...render(<AdvancedSheet {...p} />), p };
    };
    const warning = /nozzle can scrape/;

    it("render with the preset's value and their help text", async () => {
      const { p } = show("advanced");
      await userEvent.click(screen.getByRole("button", { name: /Strength/ }));
      expect(screen.getByRole("switch", { name: "Skip retraction inside infill" })).toBeChecked();
      expect(screen.getByRole("switch", { name: "Avoid crossing walls" })).toBeChecked();
      expect(screen.getByRole("switch", { name: "Combine infill layers" })).not.toBeChecked();
      for (const s of travel.settings) if (s.help) expect(screen.getByText(s.help)).toBeInTheDocument();
      await userEvent.click(screen.getByRole("switch", { name: "Avoid crossing walls" }));
      expect(p.onChange).toHaveBeenCalledWith("reduce_crossing_wall", false);
    });

    it.each(["advanced", "strength"])("warn about Grid without retraction in the %s group", (group) => {
      const a = show(group);
      expect(screen.queryByText(warning)).toBeNull(); // Gyroid
      a.unmount();
      const b = show(group, { sparse_infill_pattern: "grid" });
      expect(screen.getByText(warning)).toBeInTheDocument();
      b.unmount();
      show(group, { sparse_infill_pattern: "grid", reduce_infill_retraction: false });
      expect(screen.queryByText(warning)).toBeNull();
    });
  });

  it("marks overridden groups with a dot and shows a summary", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    render(<AdvancedSheet {...props({ values: { wall_loops: 4, layer_height: 0.2 } })} />);
    const strength = screen.getByRole("region", { name: "Strength" });
    expect(within(strength).getByTestId("override-dot")).toBeInTheDocument();
    expect(within(strength).getByText("4 walls · Grid")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Quality" })).queryByTestId("override-dot")).toBeNull();
    expect(screen.getByText("1 change")).toBeInTheDocument();
  });

  it("says how many parts keep their own value of a setting", () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const { rerender } = render(<AdvancedSheet {...props({ group: "strength", keeps: { wall_loops: 15 } })} />);
    expect(screen.getByText(/^15 parts keep their own /)).toBeInTheDocument();
    rerender(<AdvancedSheet {...props({ group: "strength", keeps: { wall_loops: 1 } })} />);
    expect(screen.getByText(/^1 part keeps its own /)).toBeInTheDocument();
    rerender(<AdvancedSheet {...props({ group: "strength" })} />);
    expect(screen.queryByText(/its own|their own/)).toBeNull();
  });

  it("Reset calls onReset and is disabled with nothing overridden", async () => {
    mockApi({ "GET /api/settings/presets": { body: [] } });
    const a = props();
    const { unmount } = render(<AdvancedSheet {...a} />);
    expect(screen.getByRole("button", { name: "Reset" })).toBeDisabled();
    unmount();
    const b = props({ values: { wall_loops: 4 } });
    render(<AdvancedSheet {...b} />);
    await userEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(b.onReset).toHaveBeenCalled();
  });

  it("lists, renames and deletes saved presets", async () => {
    const calls = mockApi({
      "GET /api/settings/presets": { body: [{ id: 1, name: "Draft walls", process: "P", overrides: {}, created: "x" }] },
      "PATCH /api/settings/presets/1": { body: { id: 1, name: "Sturdy", process: "P", overrides: {}, created: "x" } },
      "DELETE /api/settings/presets/1": { body: { ok: true } },
    });
    render(<AdvancedSheet {...props()} />);
    await userEvent.click(await screen.findByRole("button", { name: /Saved presets/ }));
    await userEvent.click(screen.getByRole("button", { name: "Rename Draft walls" }));
    const name = screen.getByLabelText("Preset name");
    await userEvent.clear(name);
    await userEvent.type(name, "Sturdy");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("button", { name: "Apply Sturdy" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ name: "Sturdy" });
    await userEvent.click(screen.getByRole("button", { name: "Delete Sturdy" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Apply Sturdy" })).toBeNull());
  });
});
