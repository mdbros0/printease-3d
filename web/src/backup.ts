/** What goes in a format-2 backup from this device. A fixed list: nothing is swept up by prefix,
 *  so a key added later (a token, say) can never leak into a file by accident. */
export const BACKUP_LOCAL_KEYS = [
  "printhub.favourites", "printhub.browse.saved", "printhub.autoslice", "printhub.start.timelapse", "printhub.start.bed_level",
] as const;

export const BACKUP_FORMAT = 2;

export function readLocal(): Record<string, string> {
  const out: Record<string, string> = {};
  for (const k of BACKUP_LOCAL_KEYS) { const v = localStorage.getItem(k); if (v !== null) out[k] = v; }
  return out;
}

export function applyLocal(local: unknown): number {
  if (!local || typeof local !== "object") return 0;
  let n = 0;
  for (const k of BACKUP_LOCAL_KEYS) {
    const v = (local as Record<string, unknown>)[k];
    if (typeof v === "string") { localStorage.setItem(k, v); n++; }
  }
  return n;
}

/** Throws a plain message when the file is not a backup this app can read. */
export function checkBackup(json: unknown): { format: number } {
  const o = json as { app?: unknown; format?: unknown } | null;
  if (!o || typeof o !== "object" || o.app !== "printhub" || typeof o.format !== "number" || !Number.isInteger(o.format) || o.format < 1)
    throw new Error("That is not a PrintEase 3D presets file");
  if (o.format > BACKUP_FORMAT) throw new Error("This backup is from a newer PrintEase 3D; update the app first");
  return { format: o.format };
}
