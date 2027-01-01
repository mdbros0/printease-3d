import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "../testing";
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

const SPEC = { groups: [], settings: [{ id: "wall_loops", group: "s", label: "Walls", kind: "stepper", unit: "", min: 1, max: 9, step: 1, choices: [] }] };
afterEach(() => vi.unstubAllGlobals());

describe("SliceCompare", () => {
  it("tells apart two slices that differ only in the settings of a part, by its name", async () => {
    mockApi({ "GET /api/settings/spec": { body: SPEC } });
    const with4 = { ...A, stats: { ...A.stats, parts: [{ name: "Lid", values: { wall_loops: 4 }, areas: [] }] } };
    const with6 = { ...B, settings: { ...A.settings, use_part_settings: true, tower_v: 2, part_settings: { "1": { wall_loops: 6 } } }, stats: { ...A.stats, parts: [{ name: "Lid", values: { wall_loops: 6 }, areas: [] }, { name: "Base", values: { wall_loops: 3 }, areas: [] }] } };
    render(<SliceCompare a={with4} b={with6} onClose={() => {}} />);
    const lid = (await screen.findByText("Lid")).closest("tr")!;
    expect(lid).toHaveTextContent("Walls 4");
    expect(lid).toHaveTextContent("Walls 6");
    expect(screen.getByText("Base").closest("tr")).toHaveTextContent("Same as plate");
    expect(screen.queryByText("Tower v")).toBeNull();
    expect(screen.queryByText("Per-part settings")).toBeNull();   // the parts say it already
    expect(screen.queryByText("Wall loops")).toBeNull();
  });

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
