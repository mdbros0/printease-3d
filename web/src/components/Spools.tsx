import { useState } from "react";
import { control } from "../api";
import { colourName } from "../format";
import { LOW_G, type SpoolsData } from "../spools";
import type { PrinterState, Slot } from "../types";
import { ConfirmSheet } from "./ConfirmSheet";
import { SpoolSheet } from "./SpoolSheet";

/** The four CANVAS slots as spools in their real colours; Load/Unload only while idle. */
export function Spools({ status, spools, onSpoolsChanged, onNoSpool, onError }: {
  status: PrinterState; spools?: SpoolsData | null; onSpoolsChanged?: () => void; onNoSpool?: (s: Slot) => void; onError?: (m: string) => void;
}) {
  const [pick, setPick] = useState<Slot | null>(null);
  const [confirm, setConfirm] = useState<{ action: "load" | "unload"; slot: Slot } | null>(null);
  const idle = status.online && status.state === "idle";
  const active = status.active_tray;

  return (
    <section className="grid grid-cols-4 gap-2 rounded-[20px] bg-card p-3">
      {status.canvas.map((s) => {
        const isActive = !!active && active[0] === s.canvas_id && active[1] === s.tray_id;
        const empty = s.status === 0;
        const n = s.tray_id + 1;
        const spool = spools?.slots.find((x) => x.tray_id === s.tray_id)?.spool ?? null;
        const low = !!spool && spool.remaining_g < LOW_G;
        return (
          <div key={`${s.canvas_id}-${s.tray_id}`} data-testid="slot"
            className={`flex flex-col items-center gap-2 rounded-[16px] px-1 py-3 ${isActive ? "bg-accent/10 ring-[1.5px] ring-accent" : ""}`}>
            <div className="relative h-12 w-12 rounded-full ring-1 ring-white/10"
              style={{ background: empty ? "transparent" : s.color, border: empty ? "2px dashed #3f3f46" : undefined }}>
              <div className="absolute inset-[16px] rounded-full bg-bg ring-2 ring-white/15" />
            </div>
            <div className="text-center leading-tight">
              <p className="num text-xs font-semibold" data-testid={isActive ? "slot-active" : undefined}>{n} · {empty ? "–" : s.material}</p>
              <p className="mt-0.5 text-xs text-muted">{empty ? "Empty" : colourName(s.color) || s.name}</p>
              {spool && <p className="num mt-0.5 text-xs text-muted">{`${Math.round(spool.remaining_g)} g`}</p>}
              {spool && spool.start_g > 0 && (
                <div className="mx-auto mt-1 h-1 w-10 overflow-hidden rounded-full bg-white/10" data-testid="spool-bar"
                  title={`${Math.round((spool.remaining_g / spool.start_g) * 100)}% left`}>
                  <div className={`h-full rounded-full ${low ? "bg-warn" : "bg-accent"}`}
                    style={{ width: `${Math.max(0, Math.min(100, (spool.remaining_g / spool.start_g) * 100))}%` }} />
                </div>
              )}
              {low && <span className="mt-1 inline-block rounded-full bg-warn/15 px-2 py-0.5 text-xs font-semibold text-warn">Low</span>}
            </div>
            {spools && !empty && (
              <button aria-label={`Choose spool for slot ${n}`} onClick={() => setPick(s)}
                className="h-7 rounded-full bg-raised px-3 text-xs font-semibold">Spool</button>
            )}
            {idle && !empty && !isActive && (
              <button aria-label={`Load slot ${n}`} onClick={() => setConfirm({ action: "load", slot: s })}
                className="h-7 rounded-full bg-raised px-3 text-xs font-semibold">Load</button>
            )}
            {idle && isActive && (
              <button aria-label={`Unload slot ${n}`} onClick={() => setConfirm({ action: "unload", slot: s })}
                className="h-7 rounded-full bg-raised px-3 text-xs font-semibold">Unload</button>
            )}
          </div>
        );
      })}
      {pick && spools && (
        <SpoolSheet onNoSpool={() => onNoSpool?.(pick)} slot={{ tray_id: pick.tray_id, material: pick.material, colour: pick.color }} spools={spools.spools}
          onClose={(changed) => { setPick(null); if (changed) onSpoolsChanged?.(); }} />
      )}
      {confirm && (
        <ConfirmSheet title={`${confirm.action === "load" ? "Load" : "Unload"} slot ${confirm.slot.tray_id + 1}?`}
          confirmLabel={confirm.action === "load" ? "Yes, load" : "Yes, unload"}
          message="The printer heats the nozzle and moves filament; this takes about a minute."
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const { action, slot } = confirm;
            setConfirm(null);
            control(action, { tray: slot.tray_id }).catch((e: Error) => onError?.(e.message));
          }} />
      )}
    </section>
  );
}
