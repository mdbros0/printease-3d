import { api } from "./api";
import type { FileEntry } from "./screens/StartConfirm";

export interface SlotMapEntry { t: number; canvas_id: number; tray_id: number }
export interface QueueEntry {
  id: number; position: number; slice_id: string | null; filename: string | null; slot_map: SlotMapEntry[];
  timelapse: boolean; bed_level: boolean; label: string; added: string;
  estimated_time: string | number | null; filament_g: string | number | null; model_id: string | null; plate: number | null;
}
export interface QueueData { entries: QueueEntry[]; last_print: { id: number; name: string; result: string; rated: boolean } | null }
export interface Prepared { file: FileEntry; slot_map: SlotMapEntry[]; timelapse: boolean; bed_level: boolean; queue_id: number }
export interface QueueAdd { slice_id?: string; filename?: string; slot_map?: SlotMapEntry[]; timelapse?: boolean; bed_level?: boolean }

export const getQueue = () => api<QueueData>("/api/queue");
export const addToQueue = (body: QueueAdd) => api<QueueEntry>("/api/queue", { method: "POST", json: body });
export const moveEntry = (id: number, position: number) => api<QueueEntry>(`/api/queue/${id}`, { method: "PATCH", json: { position } });
export const removeEntry = (id: number) => api(`/api/queue/${id}`, { method: "DELETE" });
export const prepareEntry = (id: number) => api<Prepared>(`/api/queue/${id}/prepare`, { method: "POST" });

/** Other screens add to the queue; the Up next card listens so it shows at once. */
export const QUEUE_CHANGED = "printhub:queue";
export async function queueJob(body: QueueAdd): Promise<QueueEntry> {
  const e = await addToQueue(body);
  window.dispatchEvent(new Event(QUEUE_CHANGED));
  return e;
}
