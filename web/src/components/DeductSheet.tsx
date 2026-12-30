import { useState } from "react";
import { api } from "../api";
import { cleanName } from "../format";
import { Banner, Button, Sheet } from "./ui";

export interface DeductRow {
  id: number; name: string; used_g: number; trays_seen: number[]; grams: { suggested?: Record<string, number> } | null;
}

/** Slots to ask about and their prefilled grams: the server's suggested split, else the measured grams on the first slot seen. */
export function initialSplit(row: DeductRow, allTrays: number[]): Record<number, string> {
  const sug = row.grams?.suggested;
  if (sug && Object.keys(sug).length) {
    const trays = [...new Set([...Object.keys(sug).map(Number), ...row.trays_seen])].sort((a, b) => a - b);
    return Object.fromEntries(trays.map((t) => [t, String(sug[String(t)] ?? 0)]));
  }
  const trays = row.trays_seen.length ? [...new Set(row.trays_seen)] : allTrays;
  return Object.fromEntries(trays.map((t, i) => [t, String(i === 0 ? row.used_g : 0)]));
}

export function DeductSheet({ row, allTrays, onClose }: {
  row: DeductRow; allTrays?: number[]; onClose: (done: boolean) => void;
}) {
  const [vals, setVals] = useState(() => initialSplit(row, allTrays?.length ? allTrays : [0, 1, 2, 3]));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const total = Object.values(vals).reduce((a, v) => a + (Number(v) > 0 ? Number(v) : 0), 0);

  async function confirm() {
    setBusy(true); setError("");
    const grams: Record<string, number> = {};
    for (const [t, v] of Object.entries(vals)) {
      const g = Number(v);
      if (!Number.isFinite(g) || g < 0) { setError("Grams must be a number, not negative."); setBusy(false); return; }
      if (g > 0) grams[t] = g;
    }
    try { await api(`/api/history/${row.id}/deduct`, { method: "POST", json: { grams } }); onClose(true); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  }

  return (
    <Sheet label="Confirm filament used" title={`How much filament did ${cleanName(row.name)} use?`} onClose={() => onClose(false)} footer={(
        <div className="grid grid-cols-2 gap-3">
          <Button onClick={() => onClose(false)}>Cancel</Button>
          <Button kind="primary" onClick={() => void confirm()} disabled={busy || !total}>Confirm</Button>
        </div>
      )}>
        <p className="text-sm text-muted">Check the grams from each slot. They come off those spools.</p>
        {error && <div className="mt-3"><Banner kind="error" role="alert">{error}</Banner></div>}
        <div className="mt-3 space-y-3">
          {Object.entries(vals).map(([t, v]) => (
            <label key={t} className="flex items-center justify-between gap-3 text-sm font-medium">
              <span>Slot {Number(t) + 1}</span>
              <input type="number" inputMode="decimal" min={0} aria-label={`Slot ${Number(t) + 1} grams`} value={v}
                onChange={(e) => setVals({ ...vals, [t]: e.target.value })}
                className="num h-11 w-28 rounded-[12px] bg-raised px-3 text-right" />
            </label>
          ))}
        </div>
    </Sheet>
  );
}
