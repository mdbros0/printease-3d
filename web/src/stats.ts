import { useEffect, useState } from "react";
import { api } from "./api";
import type { Spool } from "./spools";

/** A print's frozen cost, as GET /api/history rows carry it. */
export interface Cost { filament: number; energy: number; total: number; estimate: boolean; currency: string }
export interface CostSettings { currency: string; fallback_per_kg: number | null; watts: number | null; kwh_price: number | null }
export type StatsRange = "30d" | "12m" | "all";
export interface StatsData {
  range: StatsRange; prints: number; completed: number; cancelled: number; hours: number; grams: number; cost: number | null;
  currency: string; rated: number; good: number; by_filament: { material: string; colour: string; grams: number; cost: number | null }[];
  top_models: { name: string; prints: number }[];
  /** completed prints that have a slicer estimate, against how long they really took (seconds) */
  timing?: { prints: number; estimated_s: number; actual_s: number; usual_diff_s: number } | null;
}

export function formatCost(total: number, currency: string): string {
  return `${currency}${total.toFixed(2)}`;
}

/** What a slice would cost, as the lowest and highest it can be. A colour with no slot yet (Claude's slices: the slot
 *  is picked at the start) could print from any loaded spool. Null unless every spool it could use has a price. */
export function sliceCost(tools: { g: number; tray: number | undefined }[], spools: Spool[]): { low: number; high: number } | null {
  const loaded = spools.filter((s) => !s.archived && s.tray_id != null);
  let low = 0, high = 0;
  for (const t of tools) {
    if (t.g <= 0) continue;
    const could = t.tray == null ? loaded : loaded.filter((s) => s.tray_id === t.tray).slice(0, 1);
    if (!could.length || could.some((s) => s.price == null || !s.start_g)) return null;
    const rates = could.map((s) => (s.price as number) / s.start_g);
    low += t.g * Math.min(...rates);
    high += t.g * Math.max(...rates);
  }
  const cents = (n: number) => Math.round(n * 100) / 100;
  return { low: cents(low), high: cents(high) };
}

export const getStats = (range: StatsRange) => api<StatsData>(`/api/stats?range=${range}`);
export const getCostSettings = () => api<CostSettings>("/api/stats/settings");
export const saveCostSettings = (s: CostSettings) => api<CostSettings>("/api/stats/settings", { method: "PUT", json: s });

/** The currency symbol, once loaded ("" until then or if unavailable). */
export function useCurrency(): string {
  const [c, setC] = useState("");
  useEffect(() => { getCostSettings().then((s) => setC(s.currency), () => {}); }, []);
  return c;
}
export const pricePastPrints = () => api<{ priced: number; unpriced: number }>("/api/stats/backfill", { method: "POST" });
