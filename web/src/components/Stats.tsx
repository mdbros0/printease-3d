import { useEffect, useState } from "react";
import { Settings2 } from "lucide-react";
import { colourName, duration, hoursText, timeDiff } from "../format";
import { Banner, Button, CARD, Chip, ICON_SM, SectionHeading, Sheet } from "./ui";
import { SkeletonList } from "./feedback";
import { formatCost, getCostSettings, getStats, pricePastPrints, saveCostSettings, type CostSettings, type StatsData, type StatsRange } from "../stats";

const RANGES: [StatsRange, string][] = [["30d", "30 days"], ["12m", "12 months"], ["all", "All"]];

/** Me > Stats: what PrintEase 3D has printed, for how long, with how much filament, at what cost, and how often it went well. */
export function Stats() {
  const [range, setRange] = useState<StatsRange>("30d");
  const [data, setData] = useState<StatsData | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let live = true;
    setError("");
    getStats(range).then((d) => live && (typeof d?.prints === "number" ? setData({ ...d, by_filament: d.by_filament ?? [], top_models: d.top_models ?? [] }) : setError("Stats are not available")), (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [range, reload]);

  const tile = (label: string, value: string) => (
    <div className="rounded-[16px] bg-raised/50 p-3">
      <p className="text-xs text-muted">{label}</p>
      <p className="num mt-1 text-lg font-semibold">{value}</p>
    </div>
  );
  const kg = (g: number) => (g >= 1000 ? `${(g / 1000).toFixed(2)} kg` : `${Math.round(g)} g`);

  return (
    <div className={CARD}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex gap-1.5">
          {RANGES.map(([v, l]) => (
            <Chip key={v} on={range === v} onClick={() => setRange(v)}>{l}</Chip>
          ))}
        </div>
        <button type="button" aria-label="Cost settings" onClick={() => setEditing(true)}
          className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised"><Settings2 {...ICON_SM} /></button>
      </div>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {!data && !error && <SkeletonList rows={2} />}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 desk:grid-cols-3">
            {tile("Prints", String(data.prints))}
            {tile("Print hours", hoursText(data.hours) || "0h")}
            {tile("Filament", kg(data.grams))}
            {tile("Cost", data.cost == null ? "—" : formatCost(data.cost, data.currency))}
            {tile("Went well", data.rated ? `${Math.round((data.good / data.rated) * 100)}%` : "—")}
            {tile("Finished / cancelled", `${data.completed} / ${data.cancelled}`)}
          </div>
          {data.rated === 0 && data.prints > 0 && <p className="text-xs text-muted">Rate prints in History to see how often they go well.</p>}
          {data.timing && (
            <div>
              <SectionHeading className="mb-1">Estimated vs actual</SectionHeading>
              <dl className="divide-y divide-line text-sm">
                {[["Slicer estimate", duration(data.timing.estimated_s)], ["Really took", duration(data.timing.actual_s)],
                  ["Usual difference", timeDiff(data.timing.usual_diff_s)]].map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 py-2"><dt>{k}</dt><dd className="num text-muted">{v}</dd></div>
                ))}
              </dl>
              <p className="mt-1 text-xs text-muted">{`From ${data.timing.prints} finished ${data.timing.prints === 1 ? "print" : "prints"} with an estimate. Real times include heating, bed levelling and pauses.`}</p>
            </div>
          )}
          {data.by_filament.length > 0 && (
            <div>
              <SectionHeading className="mb-1">Filament used</SectionHeading>
              <ul className="divide-y divide-line text-sm">
                {data.by_filament.map((f) => (
                  <li key={`${f.material}${f.colour}`} className="flex items-center gap-2 py-2">
                    <span className="h-3 w-3 rounded-full ring-1 ring-white/20" style={{ background: f.colour || "#555" }} />
                    <span className="flex-1">{[f.material, colourName(f.colour)].filter(Boolean).join(" · ")}</span>
                    <span className="num text-muted">{kg(f.grams)}{f.cost != null ? ` · ${formatCost(f.cost, data.currency)}` : ""}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {data.top_models.length > 0 && (
            <div>
              <SectionHeading className="mb-1">Printed most</SectionHeading>
              <ul className="divide-y divide-line text-sm">
                {data.top_models.slice(0, 5).map((m) => (
                  <li key={m.name} className="flex justify-between gap-2 py-2"><span className="truncate">{m.name}</span>
                    <span className="num text-muted">{m.prints}×</span></li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
      {editing && <CostSettingsSheet onClose={(saved) => { setEditing(false); if (saved) setReload((n) => n + 1); }} />}
    </div>
  );
}

function CostSettingsSheet({ onClose }: { onClose: (saved: boolean) => void }) {
  const [s, setS] = useState<CostSettings | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { getCostSettings().then(setS, (e: Error) => setError(e.message)); }, []);
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const field = "mt-1 w-full rounded-[12px] bg-raised px-3 py-2 text-sm text-fg";
  async function save() {
    if (!s) return;
    setBusy(true); setError("");
    try { await saveCostSettings(s); onClose(true); } catch (e) { setError((e as Error).message); setBusy(false); }
  }
  const [backfilled, setBackfilled] = useState("");
  async function pricePast() {
    if (!s) return;
    setBusy(true); setError(""); setBackfilled("");
    try {
      await saveCostSettings(s);   // price with what's on screen
      const r = await pricePastPrints();
      const n = (k: number) => `${k} past ${k === 1 ? "print" : "prints"}`;
      setBackfilled(r.priced === 0 && r.unpriced === 0 ? "Every finished print already has a cost."
        : `Priced ${n(r.priced)}.${r.unpriced ? ` ${r.unpriced} have no price yet: add a spool price or a fallback price per kg.` : ""}`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const input = (label: string, key: "fallback_per_kg" | "watts" | "kwh_price", hint: string) => (
    <label className="block text-xs font-medium text-muted">{label}
      <input aria-label={label} type="number" inputMode="decimal" min={0} className={field} value={s?.[key] ?? ""}
        onChange={(e) => s && setS({ ...s, [key]: num(e.target.value) })} />
      <span className="mt-1 block text-[11px]">{hint}</span>
    </label>
  );
  return (
    <Sheet label="Cost settings" title="Cost settings" onClose={() => onClose(false)}
      footer={<Button kind="primary" className="w-full" disabled={!s || busy} onClick={() => void save()}>Save</Button>}>
        <div className="space-y-3">
          {error && <Banner kind="error" role="alert">{error}</Banner>}
          <label className="block text-xs font-medium text-muted">Currency symbol
            <input aria-label="Currency symbol" maxLength={5} className={field} value={s?.currency ?? ""}
              onChange={(e) => s && setS({ ...s, currency: e.target.value })} /></label>
          {input("Fallback price per kg", "fallback_per_kg", "Used for filament from spools without a price. Leave empty to skip.")}
          {input("Printer power (watts)", "watts", "Average draw while printing, for electricity cost. Optional.")}
          {input("Electricity price per kWh", "kwh_price", "Optional; both power and price are needed.")}
          <p className="text-[11px] text-muted">Changes apply to prints from now on; past prints keep their cost.</p>
          <div className="rounded-[16px] bg-raised p-3">
            <p className="text-sm font-semibold">Past prints without a cost</p>
            <p className="mt-0.5 text-[11px] text-muted">Prices finished prints that have no cost yet, using the prices above. They're marked as estimates; prints that already have a cost aren't changed.</p>
            {backfilled && <p role="status" className="mt-2 text-xs text-fg">{backfilled}</p>}
            <Button className="mt-2 w-full" disabled={!s || busy} onClick={() => void pricePast()}>Price past prints</Button>
          </div>
        </div>
    </Sheet>
  );
}
