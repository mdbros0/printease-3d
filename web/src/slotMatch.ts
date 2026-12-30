import type { Slot } from "./types";

export interface ToolColour { t: number; color: string; name: string }

function rgb(hex: string): [number, number, number] | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex?.trim() ?? "");
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function rgbDistance(a: string, b: string): number {
  const x = rgb(a), y = rgb(b);
  if (!x || !y) return Infinity;
  return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

/** Tool → tray_id: a loaded slot of the same material with the nearest colour, else the
 *  nearest-colour loaded slot. Tools with no loaded slot at all stay unmapped. */
export function preselect(tools: ToolColour[], slots: Slot[]): Record<number, number> {
  const loaded = slots.filter((s) => s.status !== 0);
  const out: Record<number, number> = {};
  for (const tool of tools) {
    const same = loaded.filter((s) => s.material.toLowerCase() === tool.name.trim().toLowerCase());
    const pool = same.length ? same : loaded;
    const best = [...pool].sort((a, b) => rgbDistance(tool.color, a.color) - rgbDistance(tool.color, b.color))[0];
    if (best) out[tool.t] = best.tray_id;
  }
  return out;
}
