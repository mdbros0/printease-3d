import { useEffect, useState } from "react";
import { api } from "./api";
import type { SlotMapEntry } from "./queue";

export const HEAT_UP_MS = 10 * 60 * 1000;

/** How much longer than the slicer's time prints usually take; `prints` is how many it is based on (0 = the 10 minute default). */
export interface Extra { seconds: number; prints: number }
export function useExtra(): Extra {
  const [x, setX] = useState<Extra>({ seconds: HEAT_UP_MS / 1000, prints: 0 });
  useEffect(() => {
    let live = true;
    api<Extra>("/api/stats/extra").then((e) => { if (live && typeof e?.seconds === "number") setX(e); }, () => {});
    return () => { live = false; };
  }, []);
  return x;
}

export interface ScheduledJob {
  id: number; payload: { filename?: string; slice_id?: string; name?: string; slot_map?: SlotMapEntry[] }; start_at: string; finish_at: string | null;
  state: "waiting" | "started" | "cancelled" | "failed"; reason: string;
}
export interface ScheduledData { waiting: ScheduledJob | null; recent: ScheduledJob[] }
export interface ScheduleBody {
  /** a file already on the printer (filename), or a slice PrintEase 3D sends at the start time (slice_id + name) */
  payload: ({ filename: string } | { slice_id: string; name: string }) & { slot_map: SlotMapEntry[]; timelapse: boolean; bed_level: boolean; queue_id?: number };
  start_at?: string; finish_at?: string; duration_s?: number; bed_clear: true;
}

export const getScheduled = () => api<ScheduledData>("/api/scheduled");
export const schedulePrint = (body: ScheduleBody) => api<ScheduledJob>("/api/scheduled", { method: "POST", json: body });
export const cancelScheduled = (id: number) => api<ScheduledJob>(`/api/scheduled/${id}`, { method: "DELETE" });

/** The next time the clock reads `hhmm` (today if still ahead, else tomorrow). */
export function nextAt(hhmm: string, now = new Date()): Date {
  const [h, m] = hhmm.split(":").map(Number);
  const d = new Date(now);
  d.setHours(h, m, 0, 0);
  if (d <= now) d.setDate(d.getDate() + 1);
  return d;
}

/** Start and finish for "start at" or "finish by" a clock time; `extraMs` is what comes on top of the slicer's time. */
export function planTimes(mode: "start" | "finish", hhmm: string, durationS: number, now = new Date(), extraMs = HEAT_UP_MS): { start: Date; finish: Date } {
  const t = nextAt(hhmm, now);
  const run = durationS * 1000 + extraMs;
  return mode === "start" ? { start: t, finish: new Date(t.getTime() + run) } : { start: new Date(t.getTime() - run), finish: t };
}
