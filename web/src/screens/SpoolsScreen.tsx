import { useState } from "react";
import { Archive, History, Pencil, Plus } from "lucide-react";

const iconBtn = "grid h-10 w-10 place-items-center rounded-full bg-raised text-muted active:bg-white/15";
import { api } from "../api";
import { Banner, Button, ICON_SM } from "../components/ui";
import { SpoolHistory } from "../components/SpoolHistory";
import { SpoolSheet } from "../components/SpoolSheet";
import { LOW_G, useSpools, type Spool } from "../spools";

const chip = "rounded-full px-2 py-0.5 text-xs font-semibold";

export function SpoolsScreen() {
  const { data, error: loadError, reload } = useSpools();
  const [hist, setHist] = useState<Spool | null>(null);
  const [sheet, setSheet] = useState<Spool | "new" | null>(null);
  const [error, setError] = useState("");

  async function archive(s: Spool) {
    try { await api(`/api/spools/${s.id}`, { method: "PATCH", json: { archived: true } }); reload(); }
    catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-3">
      {(error || loadError) && <Banner kind="error" role="alert">{error || loadError}</Banner>}
      {data?.spools.length === 0 && <p className="py-4 text-center text-sm text-muted">No spools yet</p>}
      <ul className="space-y-3">
        {data?.spools.map((s) => {
          const pct = s.start_g > 0 ? Math.max(0, Math.min(100, Math.round((s.remaining_g / s.start_g) * 100))) : 0;
          const low = s.remaining_g < LOW_G;
          return (
            <li key={s.id} className="rounded-[20px] bg-card p-3">
              <div className="flex items-center gap-3">
                <button type="button" aria-label={`History of ${s.name}`} onClick={() => setHist(s)} className="flex min-w-0 flex-1 items-center gap-3 text-left">
                <span className="h-8 w-8 shrink-0 rounded-full ring-1 ring-white/10" style={{ background: s.colour }} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold">{s.name}</p>
                  <p className="num text-xs text-muted">{s.material}{s.tray_id != null ? ` · ` : ""}{s.tray_id != null && <span>{`Slot ${s.tray_id + 1}`}</span>}</p>
                </div>
                </button>
                {low && <span className={`${chip} bg-warn/15 text-warn`}>Low</span>}
              </div>
              <div role="progressbar" aria-label={`${s.name} remaining`} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
                className="mt-2 h-1.5 overflow-hidden rounded-full bg-line">
                <div className={`h-full rounded-full ${low ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
              </div>
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="num text-xs text-muted">{`${Math.round(s.remaining_g)} / ${Math.round(s.start_g)} g`}</span>
                <span className="flex gap-1">
                  <button type="button" aria-label={`History ${s.name}`} title="History" onClick={() => setHist(s)} className={iconBtn}><History {...ICON_SM} /></button>
                  <button type="button" aria-label={`Edit ${s.name}`} title="Edit" onClick={() => setSheet(s)} className={iconBtn}><Pencil {...ICON_SM} /></button>
                  <button type="button" aria-label={`Archive ${s.name}`} title="Archive" onClick={() => archive(s)} className={iconBtn}><Archive {...ICON_SM} /></button>
                </span>
              </div>
            </li>
          );
        })}
      </ul>
      <Button label="Add spool" onClick={() => setSheet("new")} className="w-full"><Plus {...ICON_SM} />Add spool</Button>
      {hist && <SpoolHistory spool={hist} onClose={() => setHist(null)} />}
      {sheet && (
        <SpoolSheet spool={sheet === "new" ? undefined : sheet} onClose={(changed) => { setSheet(null); if (changed) reload(); }} />
      )}
    </div>
  );
}
