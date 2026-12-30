import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { compareSlices, SliceCompare } from "./SliceCompare";
import type { SliceRow } from "../library";

const row = (id: string, settings: Record<string, unknown>, stats: Record<string, unknown>, created: string): SliceRow => ({
  id, model_id: "m", plate: 1, settings, status: "done", error: null, stats, tool_trays: null, layout_changed: false,
  printer_filename: null, created, finished: created,
});
const A = row("a", { process: "0.20 Balanced – PrintEase", filament: "PLA", overrides: { wall_loops: 2, sparse_infill_density: "15%" } },
  { estimated_time: "1h 10m", filament_g: 20.44, layers: 100, tool_changes: 0 }, "2026-12-12T10:00:00");
const B = row("b", { process: "0.20 Balanced – PrintEase", filament: "PLA", overrides: { wall_loops: 4, sparse_infill_density: "15%", brim_width: 5 } },
  { estimated_time: "1h 32m", filament_g: 26.1, layers: 100, tool_changes: 0 }, "2026-12-13T09:00:00");

describe("compareSlices", () => {
  it("lists only the settings that differ, older slice first", () => {
    const c = compareSlices(B, A);
    expect(c.first.id).toBe("a");
    expect(c.settings).toEqual([
      { key: "overrides.brim_width", label: "Brim width", a: "—", b: "5" },
      { key: "overrides.wall_loops", label: "Wall loops", a: "2", b: "4" },
    ]);
    expect(c.gramsDelta).toBeCloseTo(5.66);
  });
});

describe("SliceCompare", () => {
  it("shows time, filament with the difference, and changed settings", () => {
    render(<SliceCompare a={A} b={B} onClose={() => {}} />);
    expect(screen.getByRole("dialog", { name: "Compare slices" })).toBeTruthy();
    expect(screen.getByText("1h 10m")).toBeTruthy();
    expect(screen.getByText("1h 32m")).toBeTruthy();
    expect(screen.getByText("+5.7 g")).toBeTruthy();
    expect(screen.getByText("Wall loops")).toBeTruthy();
    expect(screen.queryByText("Sparse infill density")).toBeNull();
  });

  it("says so when the settings are the same", () => {
    render(<SliceCompare a={A} b={{ ...A, id: "c" }} onClose={() => {}} />);
    expect(screen.getByText("Same settings.")).toBeTruthy();
  });
});
