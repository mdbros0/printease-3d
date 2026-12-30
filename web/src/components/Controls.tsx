import { useEffect, useRef, useState } from "react";
import { Box, Fan, Minus, Plus, Wind, type LucideIcon } from "lucide-react";
import { control } from "../api";
import { SPEED_MODES, type Caps, type PrinterState } from "../types";
import { Jog } from "./Jog";
import { Banner, FillSlider, ICON_SM } from "./ui";

export type SheetTab = "motion" | "fans" | "speed";
const TABS: [SheetTab, string][] = [["motion", "Temp & Motion"], ["fans", "Fans"], ["speed", "Speed"]];
const FANS: [string, string, LucideIcon][] = [["fan", "Part fan", Fan], ["aux_fan", "Aux fan", Wind], ["box_fan", "Chamber fan", Box]];
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Temps, motion, fans and speed. Used inside the phone's ControlSheet and as the desktop's
 *  permanent panel, so targets and fan values follow live status (except a slider being dragged). */
export function Controls({ status, caps, initialTab, disabled = false }: {
  status: PrinterState; caps: Caps; initialTab: SheetTab; disabled?: boolean;
}) {
  const [tab, setTab] = useState<SheetTab>(initialTab);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [temps, setTemps] = useState({
    nozzle: String(status.nozzle_target ?? 0), bed: String(status.bed_target ?? 0),
  });
  const [fans, setFans] = useState<Record<string, number>>(status.fans);
  const dragging = useRef<string | null>(null);
  const latestFans = useRef(fans);
  latestFans.current = fans;

  useEffect(() => setTemps((t) => ({ ...t, nozzle: String(status.nozzle_target ?? 0) })), [status.nozzle_target]);
  useEffect(() => setTemps((t) => ({ ...t, bed: String(status.bed_target ?? 0) })), [status.bed_target]);
  const fanKey = JSON.stringify(status.fans);
  useEffect(() => {
    setFans((f) => (dragging.current ? { ...status.fans, [dragging.current]: f[dragging.current] } : status.fans));
  }, [fanKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = (action: string, params: Record<string, unknown> = {}) => {
    setError("");
    return control(action, params).catch((e: Error) => setError(e.message));
  };
  const cap = (key: "nozzle" | "bed") => (key === "nozzle" ? caps.max_nozzle_c : caps.max_bed_c);
  const setTemp = (key: "nozzle" | "bed", raw: string) => {
    const v = clamp(Math.round(Number(raw) || 0), 0, cap(key));
    setTemps((t) => ({ ...t, [key]: String(v) }));
    run("temps", { [key]: v });
  };
  const nudge = (key: "nozzle" | "bed", d: number) =>
    setTemps((t) => ({ ...t, [key]: String(clamp((Number(t[key]) || 0) + d, 0, cap(key))) }));
  const sendFan = (name: string) => { dragging.current = null; run("fans", { name, percent: latestFans.current[name] ?? 0 }); };
  // A mouse released off the slider never fires its pointerup: finish the drag from the window.
  const startDrag = (name: string) => {
    dragging.current = name;
    const end = () => { window.removeEventListener("pointerup", end); if (dragging.current === name) sendFan(name); };
    window.addEventListener("pointerup", end);
  };

  return (
    <fieldset disabled={disabled} className="m-0 min-w-0 border-0 p-0 disabled:opacity-50">
      <div className="flex gap-1 rounded-[12px] bg-raised p-1">
        {TABS.map(([t, label]) => (
          <button key={t} onClick={() => setTab(t)} aria-pressed={tab === t}
            className={`h-9 flex-1 rounded-[9px] text-xs font-semibold ${tab === t ? "bg-card text-fg" : "text-muted"}`}>
            {label}
          </button>
        ))}
      </div>

      <div className="mt-4 space-y-3">
        {error && <Banner kind="error" role="alert">{error}</Banner>}
        {notice && <Banner kind="warn">{notice}</Banner>}
      </div>

      {tab === "motion" && (
        <div className="mt-4 space-y-6">
          <div className="grid grid-cols-2 gap-3">
            {(["nozzle", "bed"] as const).map((key) => {
              const label = key === "nozzle" ? "Nozzle" : "Bed";
              const now = key === "nozzle" ? status.nozzle_c : status.bed_c;
              return (
                <div key={key} className="rounded-[16px] bg-raised p-3">
                  <div className="flex items-baseline justify-between text-xs font-medium text-muted">
                    <label htmlFor={`t-${key}`}>{label} °C</label>
                    <span className="num">now {now == null ? "–" : Math.round(now)}</span>
                  </div>
                  <div className="mt-2 flex items-center gap-2">
                    <button aria-label={`Lower ${key}`} onClick={() => nudge(key, -5)}
                      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-zinc-700"><Minus {...ICON_SM} /></button>
                    <input id={`t-${key}`} aria-label={`${label} °C`} type="number" inputMode="numeric" min={0} max={cap(key)}
                      value={temps[key]} onChange={(e) => setTemps({ ...temps, [key]: e.target.value })}
                      className="num w-full min-w-0 bg-transparent text-center text-xl font-bold outline-none" />
                    <button aria-label={`Raise ${key}`} onClick={() => nudge(key, 5)}
                      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-zinc-700"><Plus {...ICON_SM} /></button>
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-2">
                    <button aria-label={`${label} off`} onClick={() => setTemp(key, "0")}
                      className="h-11 rounded-[12px] bg-card text-sm font-semibold">Off</button>
                    <button aria-label={`Set ${key}`} onClick={() => setTemp(key, temps[key])}
                      className="h-11 rounded-[12px] bg-accent text-sm font-semibold text-black">Set</button>
                  </div>
                  <p className="num mt-2 text-center text-xs text-faint">max {cap(key)}</p>
                </div>
              );
            })}
          </div>
          <Jog status={status} maxMm={caps.max_jog_mm} onError={setError}
            onHomed={() => setNotice("If the nozzle was off, PrintEase 3D switches it off again about 15 s after homing ends (homing heats it to 140 °C).")} />
        </div>
      )}

      {tab === "fans" && (
        <div className="mt-4 grid gap-3 md:grid-cols-3">
          {FANS.map(([name, label, icon]) => (
            <FillSlider key={name} label={label} icon={icon} value={fans[name] ?? 0}
              onChange={(v) => setFans({ ...fans, [name]: v })}
              onDragStart={() => startDrag(name)} onCommit={() => sendFan(name)} />
          ))}
        </div>
      )}

      {tab === "speed" && (
        <div className="mt-4 grid grid-cols-2 gap-3">
          {SPEED_MODES.map((m, i) => (
            <button key={m} onClick={() => run("speed", { mode: i })} aria-pressed={status.speed_mode === i}
              className={`h-16 rounded-[16px] text-sm font-semibold ${status.speed_mode === i ? "bg-accent/15 text-accent ring-1 ring-accent" : "bg-raised"}`}>
              {m}
            </button>
          ))}
        </div>
      )}
    </fieldset>
  );
}
