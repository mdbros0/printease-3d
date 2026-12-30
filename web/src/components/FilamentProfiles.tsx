import { useEffect, useState } from "react";
import { colourName } from "../format";
import { getFilaments, type FilamentList, type FilamentProfile } from "../library";
import type { PrinterState } from "../types";
import { FilamentEditSheet } from "./FilamentEditSheet";
import { CARD, FIELD, HELP, SectionHeading } from "./ui";

const bedOf = (p: FilamentProfile, smooth: boolean) => (smooth ? p.bed_smooth ?? p.bed : p.bed);
const temps = (p: FilamentProfile | undefined, smooth: boolean) =>
  (p ? `${p.nozzle ?? "?"} °C nozzle · ${bedOf(p, smooth) ?? "?"} °C bed (${smooth ? "smooth" : "textured"} plate)` : "");

/** One row per slot the plate uses: the filament profile that sets nozzle and bed temperatures. Automatic unless picked. */
export function FilamentProfiles({ trays, status, profiles, smooth = false, onPick }: {
  trays: number[]; status: PrinterState | null; profiles: Record<number, string>; smooth?: boolean; onPick: (tray: number, name: string | null) => void;
}) {
  const [list, setList] = useState<FilamentList | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<{ tray: number; name: string } | null>(null);
  const reload = () => getFilaments().then(setList, (e: Error) => setError(e.message));
  useEffect(() => { void reload(); }, []);
  if (error) return <p className={`${CARD} ${HELP}`}>{`Filament profiles unavailable: ${error}`}</p>;
  if (!list) return <section className={CARD} aria-busy="true"><SectionHeading>Filament profiles</SectionHeading><p className="sr-only">Loading your filament profiles…</p><div className="skeleton h-11 rounded-[12px]" /><div className="skeleton h-11 rounded-[12px]" /></section>;
  if (!Array.isArray(list.profiles)) return null;
  const byName = new Map(list.profiles.map((p) => [p.name, p]));
  const own = list.profiles.filter((p) => p.own);
  const others = list.profiles.filter((p) => !p.own);
  return (
    <section className={CARD}>
      <SectionHeading>Filament profiles</SectionHeading>
      {trays.map((tray) => {
        const slot = status?.canvas.find((s) => s.tray_id === tray);
        const auto = list.auto[String(tray)] ?? "Elegoo PLA @ECC2";
        const picked = profiles[tray];
        const shown = byName.get(picked ?? auto);
        const row = (p: FilamentProfile) => <option key={p.name} value={p.name}>{`${p.name.replace(/�/g, "–")} · ${p.nozzle ?? "?"}/${bedOf(p, smooth) ?? "?"} °C`}</option>;
        return (
          <div key={tray} className="space-y-1.5 rounded-[16px] bg-raised/50 p-3">
            <div className="flex items-center gap-2">
              <span className="h-6 w-6 shrink-0 rounded-full border border-white/20" style={{ backgroundColor: slot?.color ?? "#555" }} />
              <span className="num text-sm font-semibold">{`Slot ${tray + 1}`}</span>
              {slot && <span className="min-w-0 flex-1 truncate text-right text-xs text-muted">{`${slot.material} ${colourName(slot.color)}`.trim()}</span>}
            </div>
            <div className="flex items-center gap-2">
              <select aria-label={`Filament profile for slot ${tray + 1}`} value={picked ?? ""} className={`${FIELD} min-w-0 flex-1 !bg-card`}
                onChange={(e) => onPick(tray, e.target.value || null)}>
                <option value="">{`Automatic · ${auto.replace(/�/g, "–")}`}</option>
                {own.length > 0 && <optgroup label="Your profiles">{own.map(row)}</optgroup>}
                <optgroup label="Elegoo and generic">{others.map(row)}</optgroup>
              </select>
              <button type="button" aria-label={`Edit filament for slot ${tray + 1}`} onClick={() => setEditing({ tray, name: picked ?? auto })}
                className="h-11 w-16 shrink-0 rounded-[12px] bg-card text-sm font-semibold text-fg active:bg-white/10">Edit</button>
            </div>
            {shown && <p className={HELP}>{temps(shown, smooth)}</p>}
          </div>
        );
      })}
      <FilamentEditSheet name={editing?.name ?? null} onClose={() => setEditing(null)}
        onChanged={(picked) => {
          void reload();
          if (editing && picked !== null) { onPick(editing.tray, picked || null); if (picked) setEditing({ ...editing, name: picked }); }
        }} />
    </section>
  );
}
