import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

export const LOW_G = 150;

export interface Spool {
  id: number; name: string; material: string; colour: string; start_g: number; remaining_g: number;
  tray_id: number | null; archived: boolean; created: string;
  /** What the whole spool cost (optional). */
  price?: number | null;
}
export interface SlotInfo { tray_id: number; canvas_id: number; material: string; colour: string; spool: Spool | null; mismatch: boolean }
export interface SpoolsData { spools: Spool[]; slots: SlotInfo[] }

/** GET /api/spools; null until it loads (or if the answer is not the expected shape). */
export function useSpools(): { data: SpoolsData | null; error: string; reload: () => void } {
  const [data, setData] = useState<SpoolsData | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    api<SpoolsData>("/api/spools").then((d) => {
      if (d && Array.isArray(d.spools) && Array.isArray(d.slots)) { setData(d); setError(""); }
    }, (e: Error) => setError(e.message));
  }, []);
  useEffect(reload, [reload]);
  return { data, error, reload };
}
