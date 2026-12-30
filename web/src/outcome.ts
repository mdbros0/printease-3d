import { api } from "./api";

/** How a finished print went (stored per print in PrintEase 3D). */
export interface Outcome { outcome: "good" | "problem"; tags: string[]; note: string; updated: string }

export const OUTCOME_TAGS: { id: string; label: string }[] = [
  { id: "stringing", label: "Stringing" }, { id: "warping", label: "Warping" }, { id: "adhesion", label: "Poor adhesion" },
  { id: "layer_shift", label: "Layer shift" }, { id: "under_extrusion", label: "Under-extrusion" },
  { id: "blobs", label: "Blobs/zits" }, { id: "spaghetti", label: "Spaghetti" }, { id: "other", label: "Other" },
];

export const NOTE_MAX = 500;

export function saveOutcome(pid: number, o: { outcome: Outcome["outcome"]; tags: string[]; note: string }): Promise<Outcome> {
  return api<Outcome>(`/api/history/${pid}/outcome`, { method: "PUT", json: o });
}

export function clearOutcome(pid: number): Promise<void> {
  return api<void>(`/api/history/${pid}/outcome`, { method: "DELETE" });
}
