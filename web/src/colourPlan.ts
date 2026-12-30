import type { ModelInfo, Plate } from "./library";
import type { ToolColour } from "./slotMatch";

export const GREY = "#808080";

/** The colours a plate prints with: t = the file's colour number, colour = its filament colour
 *  (grey when the file has none), name = the filament type. A file that doesn't say its
 *  colours still needs one slot, so an empty plate gives colour 1. */
export function fileTools(info: ModelInfo, plate: Plate): ToolColour[] {
  const used = plate.colours.length ? plate.colours : [1];
  return used.map((t) => {
    const f = info.filaments.find((x) => x.index === t);
    return { t, color: f?.colour || GREY, name: f?.type || "PLA" };
  });
}

/** tray -> the file colours that share it; only trays with more than one colour. */
export function mergedBySlot(map: Record<number, number>): Record<number, number[]> {
  const by: Record<number, number[]> = {};
  for (const [t, tray] of Object.entries(map)) (by[tray] ??= []).push(Number(t));
  const out: Record<number, number[]> = {};
  for (const [tray, ts] of Object.entries(by)) if (ts.length > 1) out[Number(tray)] = ts.sort((a, b) => a - b);
  return out;
}
