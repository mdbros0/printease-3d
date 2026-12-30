import { useState } from "react";
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, House } from "lucide-react";
import { control } from "../api";
import type { PrinterState } from "../types";
import { ConfirmSheet } from "./ConfirmSheet";
import { ICON, ICON_SM, SectionHeading } from "./ui";

const STEPS = [0.1, 1, 10, 50];
const HOMES = {
  xy: { title: "Home X/Y?", message: "The print head moves to its home corner; the bed stays put. The printer may warm the nozzle for this." },
  z: { title: "Home the bed?", message: "The bed rises to the nozzle. The printer heats the nozzle to 140 °C for this." },
  xyz: { title: "Home all axes?", message: "The head and bed move. The printer heats the nozzle to 140 °C for this." },
};

export function lockReason(s: PrinterState): string {
  if (!s.online) return "Printer offline";
  if (s.state === "printing" || s.state === "paused") return "Movement is locked while printing";
  if (s.state !== "idle") return `Printer is ${s.state}`;
  return "";
}

/** X/Y pad around Home, bed Z on the side. Every move needs the printer idle and homed. */
export function Jog({ status, maxMm, onHomed, onError }: {
  status: PrinterState; maxMm: number; onHomed?: () => void; onError?: (m: string) => void;
}) {
  const [step, setStep] = useState(1);
  const [confirmHome, setConfirmHome] = useState<keyof typeof HOMES | null>(null);
  const locked = lockReason(status);
  const homed = status.homed_axes ?? "";
  const xyOff = !!locked || !(homed.includes("x") && homed.includes("y"));
  const zOff = !!locked || !homed.includes("z");
  const hint = locked || (!homed ? "Home first to move" : !homed.includes("z") ? "Home the bed to move it" : xyOff ? "Home X/Y to move the head" : "");
  const run = (action: string, params: Record<string, unknown>) =>
    control(action, params).catch((e: Error) => onError?.(e.message));
  /** dir is the arrow's direction; on the CC2 the bed rises with negative Z. */
  const jog = (axis: string, dir: number) => run("jog", { axis, mm: Math.round(dir * step * 10) / 10 });

  const pad = "absolute flex h-11 w-11 items-center justify-center rounded-full text-fg active:bg-zinc-600 disabled:opacity-30";
  const zBtn = "flex h-11 w-full items-center justify-center gap-1 rounded-[12px] bg-raised text-sm font-semibold active:bg-zinc-600 disabled:opacity-30";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <SectionHeading>Move</SectionHeading>
        {hint && <span className="text-xs font-medium text-warn">{hint}</span>}
      </div>
      <div className="flex gap-1 rounded-[12px] bg-raised p-1">
        {STEPS.filter((s) => s <= maxMm).map((s) => (
          <button key={s} disabled={!!locked} onClick={() => setStep(s)} aria-pressed={s === step}
            className={`num h-9 flex-1 rounded-[9px] text-xs font-semibold disabled:opacity-40 ${s === step ? "bg-card text-fg" : "text-muted"}`}>
            {s} mm
          </button>
        ))}
      </div>
      <div className="flex items-center justify-between gap-4">
        <div className="relative h-[168px] w-[168px] shrink-0 rounded-full bg-raised">
          <button aria-label="Y +" disabled={xyOff} onClick={() => jog("y", 1)} className={`${pad} top-2 left-1/2 -translate-x-1/2`}><ChevronUp {...ICON} /></button>
          <button aria-label="Y −" disabled={xyOff} onClick={() => jog("y", -1)} className={`${pad} bottom-2 left-1/2 -translate-x-1/2`}><ChevronDown {...ICON} /></button>
          <button aria-label="X −" disabled={xyOff} onClick={() => jog("x", -1)} className={`${pad} top-1/2 left-2 -translate-y-1/2`}><ChevronLeft {...ICON} /></button>
          <button aria-label="X +" disabled={xyOff} onClick={() => jog("x", 1)} className={`${pad} top-1/2 right-2 -translate-y-1/2`}><ChevronRight {...ICON} /></button>
          <button aria-label="Home X/Y" disabled={!!locked} onClick={() => setConfirmHome("xy")}
            className="absolute inset-[56px] flex items-center justify-center rounded-full bg-zinc-700 text-accent active:bg-zinc-600 disabled:opacity-30">
            <House {...ICON} />
          </button>
        </div>
        <div className="flex flex-1 flex-col gap-2">
          <span className="text-center text-xs font-medium text-muted">Bed</span>
          <button aria-label="Bed up" disabled={zOff} onClick={() => jog("z", -1)} className={zBtn}><ChevronUp {...ICON} /></button>
          <button aria-label="Home bed (Z)" disabled={!!locked} onClick={() => setConfirmHome("z")} className={`${zBtn} text-accent`}><House {...ICON_SM} />Z</button>
          <button aria-label="Bed down" disabled={zOff} onClick={() => jog("z", 1)} className={zBtn}><ChevronDown {...ICON} /></button>
        </div>
      </div>
      <button disabled={!!locked} onClick={() => setConfirmHome("xyz")}
        className="flex h-11 w-full items-center justify-center gap-2 rounded-[12px] bg-raised text-sm font-semibold disabled:opacity-40">
        <House {...ICON_SM} />Home all
      </button>
      {confirmHome && (
        <ConfirmSheet title={HOMES[confirmHome].title} confirmLabel="Yes, home" message={HOMES[confirmHome].message}
          onCancel={() => setConfirmHome(null)}
          onConfirm={() => {
            const axes = confirmHome;
            setConfirmHome(null);
            run("home", { axes }).then(() => onHomed?.());
          }} />
      )}
    </div>
  );
}
