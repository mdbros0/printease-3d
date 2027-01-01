/** Pure helpers for the print setup and advanced settings screens (spec ids from library/settings_spec.py). */
import type { SettingSpec } from "./library";

export type { SettingSpec };

/** The two everyday process choices on the setup screen (the dropdown still lists every preset). `starts`: the
 *  preset's name up to its tag, which is a server setting; the first match is used. */
export const PROCESS_CHOICES = [
  { id: "everyday", label: "Everyday", starts: "0.20 Balanced – ", hint: "0.20 mm · most prints" },
  { id: "display", label: "Display", starts: "0.16 Display – ", hint: "0.16 mm · figures, busts" },
] as const;

/** The choices this server has a preset for. */
export const processChoices = (processes: string[]) => PROCESS_CHOICES.flatMap((c) => {
  const process = processes.find((p) => p.startsWith(c.starts));
  return process ? [{ ...c, process }] : [];
});

/** A part counts as small below this footprint (mm, each side); a plate of only small parts gets a brim. */
export const SMALL_PART_MM = 15;
export const SMALL_BRIM_MM = 3;

/** True when any given part bbox [x0, y0, z0, x1, y1, z1] is under SMALL_PART_MM on both sides. */
export function anySmall(bboxes: number[][]): boolean {
  return bboxes.some((b) => b[3] - b[0] < SMALL_PART_MM && b[4] - b[1] < SMALL_PART_MM);
}

export const QUALITY = [["draft", "Draft", 0.28], ["standard", "Standard", 0.2], ["quality", "Quality", 0.12]] as const;
export type Quality = (typeof QUALITY)[number][0];

export function qualityOf(layer: number): Quality | null {
  return QUALITY.find(([, , h]) => Math.abs(h - layer) < 1e-6)?.[0] ?? null;
}

type Values = Record<string, unknown>;

/** Number of keys whose value differs from the preset's. */
export function countOverrides(over: Values, preset: Values): number {
  return Object.keys(over).filter((k) => over[k] !== preset[k]).length;
}

/** "No changes", "1 change", "4 changes": how far the plate is from its preset. */
export const changesText = (n: number) => (n === 0 ? "No changes" : n === 1 ? "1 change" : `${n} changes`);

/** With the designer's paint in use, the support areas say what happens with it. */
export const PAINT_CHOICES: Record<string, string> = { auto: "Auto + painted", critical: "Critical + painted", painted: "Only where painted" };

/** The overrides worth sending or saving: only keys whose value differs from the preset's. */
export function diffOverrides(over: Values, preset: Values): Values {
  return Object.fromEntries(Object.entries(over).filter(([k, v]) => v !== preset[k]));
}

export const effective = (over: Values, preset: Values): Values => ({ ...preset, ...over });

const decimals = (n: number) => (String(n).split(".")[1] ?? "").length;

/** One tap of a stepper: moves by `step`, clamps to min/max and drops float noise. */
export function stepValue(spec: Pick<SettingSpec, "min" | "max" | "step">, v: number, dir: 1 | -1): number {
  const step = spec.step ?? 1;
  let n = Math.round((v + dir * step) / step) * step;
  if (spec.min !== null) n = Math.max(spec.min, n);
  if (spec.max !== null) n = Math.min(spec.max, n);
  return Number(n.toFixed(Math.max(decimals(step), spec.min !== null ? decimals(spec.min) : 0)));
}

/** Every colour (tool) of the plate printed from one slot. */
export function singleColourSlots(tools: number[], slot: number): Record<number, number> {
  return Object.fromEntries(tools.map((t) => [t, slot]));
}

// Choice labels from the spec, for the summaries (the screens also have the full spec at hand).
const PATTERN: Record<string, string> = {
  grid: "Grid", gyroid: "Gyroid", cubic: "Cubic", adaptivecubic: "Adaptive cubic", lightning: "Lightning",
  honeycomb: "Honeycomb", rectilinear: "Lines", zigzag: "Zigzag", crosshatch: "Crosshatch",
};
const STYLE: Record<string, string> = { grid: "Grid", snug: "Snug", trees: "Trees" };
const BRIM: Record<string, string> = { no_brim: "Off", auto_brim: "Auto", outer_only: "Outer only" };

const has = (v: unknown) => v !== undefined && v !== null;
const label = (m: Record<string, string>, v: unknown) => (has(v) ? m[String(v)] ?? String(v) : "");

/** One-line summary of a settings group, shown on its row. */
export function groupSummary(group: string, v: Values): string {
  const parts: string[] = [];
  switch (group) {
    case "quality":
      if (has(v.layer_height)) parts.push(`${Number(v.layer_height).toFixed(2)} mm`);
      break;
    case "strength":
      if (has(v.wall_loops)) parts.push(`${v.wall_loops} ${v.wall_loops === 1 ? "wall" : "walls"}`);
      if (has(v.sparse_infill_density)) parts.push(`${v.sparse_infill_density}% infill`);
      if (has(v.sparse_infill_pattern)) parts.push(label(PATTERN, v.sparse_infill_pattern));
      break;
    case "surfaces":
      if (has(v.layer_height)) parts.push(`${Number(v.layer_height).toFixed(2)} mm`);
      if (has(v.top_shell_layers)) parts.push(`${v.top_shell_layers} top`);
      if (has(v.bottom_shell_layers)) parts.push(`${v.bottom_shell_layers} bottom`);
      break;
    case "support":
      if (!v.supports) return "Off";
      parts.push("On");
      if (v.support_coverage === "critical") parts.push("Trees", "critical only");
      else if (has(v.support_style)) parts.push(label(STYLE, v.support_style));
      if (v.support_coverage === "painted") parts.push("only where painted");
      if (v.support_on_build_plate_only) parts.push("plate only");
      break;
    case "adhesion":
      if (has(v.brim_type)) parts.push(`Brim ${label(BRIM, v.brim_type).toLowerCase()}`);
      break;
    case "advanced":
      if (v.enable_prime_tower === false) parts.push("No prime tower");
      break;
    case "speed":
      if (has(v.speed_pct)) parts.push(`${v.speed_pct}%`);
      break;
  }
  return parts.join(" · ");
}

/** Skipping retraction inside Grid infill: its lines cross on every layer, so ooze builds up at the crossings. */
export const gridScrapes = (v: Values): boolean => v.reduce_infill_retraction === true && v.sparse_infill_pattern === "grid";

/** Settings that would do nothing for this print: a prime tower needs two filaments (support in another slot
 *  counts). */
export function hiddenSettings(v: Values, usedTrays: number[]): string[] {
  const support = v.supports && has(v.support_material) && v.support_material !== "model" ? [Number(v.support_material) - 1] : [];
  const out: string[] = [];
  if (new Set([...usedTrays, ...support]).size < 2) out.push("enable_prime_tower");
  return out;
}
