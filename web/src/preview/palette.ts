import type { Toolpath } from "./toolpath";

export type Mode = "filament" | "type" | "speed";
export type RGB = [number, number, number];

export const UNKNOWN_COLOUR = "#8a8a8a";

/** OrcaSlicer-like line type colours (spec §5.6); a type not listed is grey. */
export const TYPE_COLOURS: Record<string, string> = {
  "Outer wall": "#f97316",
  "Inner wall": "#facc15",
  "Overhang wall": "#3b82f6",
  "Sparse infill": "#b91c1c",
  "Internal solid infill": "#8b5cf6",
  "Solid infill": "#8b5cf6",
  "Top surface": "#ef4444",
  "Bottom surface": "#14b8a6",
  "Bridge": "#06b6d4",
  "Internal bridge": "#06b6d4",
  "Internal Bridge": "#06b6d4",
  "Gap infill": "#f5f5f5",
  "Support": "#22c55e",
  "Support interface": "#86efac",
  "Skirt": "#9ca3af",
  "Brim": "#9ca3af",
  "Custom": "#6b7280",
  "Ironing": "#f472b6",
  "Prime tower": "#d8b4fe",
};

export function hexToRgb(hex: string): RGB {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return [0x8a, 0x8a, 0x8a];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export const rgbToHex = ([r, g, b]: RGB) => `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;

const STOPS: RGB[] = [[0, 0, 255], [0, 255, 255], [0, 255, 0], [255, 255, 0], [255, 0, 0]]; // blue cyan green yellow red

/** Blue (slowest) -> cyan -> green -> yellow -> red (fastest). */
export function speedColour(v: number, min: number, max: number): RGB {
  const t = max > min ? Math.min(1, Math.max(0, (v - min) / (max - min))) : 0;
  const x = t * (STOPS.length - 1);
  const i = Math.min(STOPS.length - 2, Math.floor(x));
  const f = x - i;
  const a = STOPS[i], b = STOPS[i + 1];
  return [Math.round(a[0] + (b[0] - a[0]) * f), Math.round(a[1] + (b[1] - a[1]) * f), Math.round(a[2] + (b[2] - a[2]) * f)];
}

/** Slowest and fastest extrusion speed (mm/s) in the file; zero speeds (unknown) are ignored. */
export function speedRange(tp: Toolpath): [number, number] {
  let lo = Infinity, hi = 0;
  const s = tp.speed;
  for (let i = 0; i < s.length; i++) { const v = s[i]; if (v > 0) { if (v < lo) lo = v; if (v > hi) hi = v; } }
  return lo === Infinity ? [0, 0] : [lo, hi];
}

export interface ColourContext { toolColours: RGB[]; typeColours: RGB[]; min: number; max: number }

export function makeContext(tp: Toolpath, toolColours: string[]): ColourContext {
  const [min, max] = speedRange(tp);
  return {
    toolColours: toolColours.map((c) => hexToRgb(onDark(c))),
    typeColours: tp.types.map((t) => hexToRgb(TYPE_COLOURS[t] ?? UNKNOWN_COLOUR)),
    min, max,
  };
}

/** Colour of extrusion segment `i` in the given mode. */
export function colourFor(mode: Mode, i: number, tp: Toolpath, ctx: ColourContext): RGB {
  if (mode === "type") return ctx.typeColours[tp.type[i]] ?? hexToRgb(UNKNOWN_COLOUR);
  if (mode === "speed") return speedColour(tp.speed[i], ctx.min, ctx.max);
  return ctx.toolColours[tp.tool[i]] ?? hexToRgb(UNKNOWN_COLOUR);
}

const FLOOR = "#3a3a3a";
/** A colour for display on the dark plate: black and near-black filaments are lifted to a dark grey. */
export function onDark(hex: string): string {
  const [r, g, b] = hexToRgb(hex);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0x3a ? FLOOR : hex;
}
