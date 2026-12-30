export const temp = (c: number | null) => (c == null ? "–" : Math.round(c).toString());

/** A length of time in seconds, written the same way everywhere: "34m", "3h", "3h 34m". */
export function duration(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return "";
  const m = Math.round(s / 60);
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h${m % 60 ? ` ${m % 60}m` : ""}`;
}

/** How a real time compares with the estimate: "12m longer", "5m shorter", "as estimated" (under a minute apart). */
export function timeDiff(s: number): string {
  return Math.abs(s) < 60 ? "as estimated" : `${duration(Math.abs(s))} ${s > 0 ? "longer" : "shorter"}`;
}

/** A printer file name for people: PrintEase 3D's plate and slice code ("Box p2 a035ab.gcode") become "Box · plate 2",
 *  and plate 1 goes without saying. Show the real name where the exact file matters. */
export function cleanName(filename: string | null | undefined): string {
  const stem = (filename ?? "").replace(/\.gcode$/i, "");
  const m = /^(.+) p(\d+) [0-9a-f]{6}$/.exec(stem);
  return m ? `${m[1]}${m[2] === "1" ? "" : ` · plate ${m[2]}`}` : stem;
}

/** 12-hour clock, e.g. "9:41 PM", whatever the device locale. */
export const clock12 = (d: Date) => d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", hour12: true });

/** When the printer's slots were last read (the server's local ISO time): "9:30 AM" today, else "Dec 18, 9:30 AM". */
export function seenAt(iso: string): string {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString() ? clock12(d)
    : `${d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${clock12(d)}`;
}

/** "Dec 7, 2026, 9:41 PM". */
export const dateTime12 = (d: Date) =>
  `${d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}, ${clock12(d)}`;

/** "3:45 PM", or "3:45 PM (Tue)" when it is not today. */
export function finishClock(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const t = clock12(d);
  const today = new Date().toDateString() === d.toDateString();
  return `${t}${today ? "" : ` (${d.toLocaleDateString([], { weekday: "short" })})`}`;
}

export function finishAt(iso: string | null): string {
  return iso ? `Done at ${finishClock(iso)}` : "";
}

/** What the printer is doing right now, in words: "Heating bed", "Auto leveling", "Printing"… */
export function activity(s: { online: boolean; state: string; sub_state: number | null; layer: number | null;
  nozzle_c: number | null; nozzle_target: number | null; bed_c: number | null; bed_target: number | null }): string {
  if (!s.online) return "Offline";
  const bedHeating = !!s.bed_target && s.bed_c != null && s.bed_c < s.bed_target - 3;
  const nozzleHeating = !!s.nozzle_target && s.nozzle_c != null && s.nozzle_c < s.nozzle_target - 5;
  const base = s.state.charAt(0).toUpperCase() + s.state.slice(1);
  if (s.state === "printing") {
    if ((s.layer ?? 0) <= 0) {
      if (s.sub_state === 2901) return "Auto leveling";
      if (s.sub_state === 2801 || s.sub_state === 2802) return "Homing";
      if (bedHeating || s.sub_state === 1405) return "Heating bed";
      if (nozzleHeating) return "Heating nozzle";
      return "Starting";
    }
    return nozzleHeating && s.nozzle_c! < s.nozzle_target! - 15 ? "Heating nozzle" : "Printing";
  }
  if (s.state === "idle") return bedHeating || nozzleHeating ? (bedHeating && nozzleHeating ? "Heating nozzle & bed" : bedHeating ? "Heating bed" : "Heating nozzle") : "Idle";
  return base;
}

export const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** A plain colour word for a CANVAS hex colour ("#F72221" → "Red"). */
export function colourName(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return "";
  const n = parseInt(m[1], 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 510;
  if (max - min < 32) return l > 0.85 ? "White" : l < 0.15 ? "Black" : "Grey";
  const d = max - min;
  let h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  h = (h * 60 + 360) % 360;
  if (h < 15 || h >= 345) return "Red";
  if (h < 40) return l < 0.35 ? "Brown" : "Orange";
  if (h < 70) return "Yellow";
  if (h < 165) return "Green";
  if (h < 260) return "Blue";
  if (h < 290) return "Purple";
  return "Pink";
}

/** The slicer's "1d 3h 33m 59s" as "27h 33m" (seconds dropped once there are minutes). */
export function printTime(raw: unknown): string {
  const s = String(raw ?? "");
  const n = (unit: string) => Number(new RegExp(`(\\d+)\\s*${unit}`).exec(s)?.[1] ?? 0);
  const mins = n("d") * 1440 + n("h") * 60 + n("m");
  if (mins) return duration(mins * 60);
  return n("s") ? `${n("s")}s` : s;
}

/** The slicer's "1d 2h 3m 4s" (or a plain number) in seconds; 0 when unknown. */
export function slicerSeconds(raw: unknown): number {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : 0;
  const unit = { d: 86400, h: 3600, m: 60, s: 1 } as const;
  return [...String(raw ?? "").matchAll(/(\d+)\s*([dhms])/g)].reduce((t, [, n, u]) => t + Number(n) * unit[u as keyof typeof unit], 0);
}

/** 3.88 (hours) as "3h 53m". */
export function hoursText(h: number | null | undefined): string {
  return h && h > 0 ? duration(h * 3600) : "";
}
