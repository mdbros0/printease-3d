import { useState } from "react";
import { useBackClose, useEscape } from "../backClose";
import { useToast } from "../toast";
import { control } from "../api";
import { ArrowRight } from "lucide-react";
import { BackButton, Banner, Button, ICON_SM, SectionTitle, Segmented, Toggle } from "../components/ui";
import { planTimes, schedulePrint, useExtra } from "../scheduled";

import { SCHEDULED_CHANGED } from "../components/Scheduled";
import { cleanName, clock12, colourName, duration, seenAt } from "../format";
import { preselect, type ToolColour } from "../slotMatch";
import { LOW_G, useSpools, type SlotInfo } from "../spools";
import type { PrinterState } from "../types";

export interface FileEntry {
  filename: string; size?: number; print_time?: number; total_filament_used?: number;
  /** grams each colour uses (index = tool), when PrintEase 3D sliced the file */
  tool_grams?: number[];
  thumbnail_url?: string; color_map: ToolColour[];
  layer?: number; create_time?: number; total_print_times?: number; last_print_time?: number;
}

/** Bed levelling defaults ON (what the printer did before the toggle drove printer_check); "0" means the user turned it off. */
export const rememberedBed = () => localStorage.getItem("printhub.start.bed_level") !== "0";
export const START_KEY = { timelapse: "printhub.start.timelapse", bed: "printhub.start.bed_level" };
const KEY = START_KEY;
export const remembered = (k: string) => localStorage.getItem(k) === "1";

/** What stops a print (problems) or deserves a second look (warnings) for a colour -> slot map. */
export function checkMap(tools: ToolColour[], map: Record<number, number>, canvas: PrinterState["canvas"]) {
  const problems: string[] = [], warnings: string[] = [];
  tools.forEach((tool, i) => {
    const s = canvas.find((c) => c.tray_id === map[tool.t]);
    if (!s) problems.push(`Pick a slot for colour ${i + 1}`);
    else if (s.status === 0) problems.push(`Slot ${s.tray_id + 1} is empty`);
    else if (tool.name && s.material.toLowerCase() !== tool.name.toLowerCase())
      warnings.push(`Slot ${s.tray_id + 1} has ${s.material}; file wants ${tool.name}`);
  });
  return { problems, warnings };
}

/** Spools with less filament left than this print takes from their slot. Colours sharing a slot add up. */
export function shortages(file: FileEntry, tools: ToolColour[], map: Record<number, number>, slots: SlotInfo[] | undefined): string[] {
  const need = new Map<number, number>();
  for (const tool of tools) {
    const g = file.tool_grams?.[tool.t] ?? (tools.length === 1 ? file.total_filament_used : undefined);
    if (g) need.set(map[tool.t], (need.get(map[tool.t]) ?? 0) + g);
  }
  return [...need].flatMap(([tray, g]) => {
    const spool = slots?.find((s) => s.tray_id === tray)?.spool;
    return spool && spool.remaining_g < g
      ? [`Slot ${tray + 1} has ${Math.max(0, Math.floor(spool.remaining_g))} g left, but this print needs ${Math.ceil(g)} g. It may run out before the end.`] : [];
  });
}

/** Starts the print on the printer exactly as the start screen does. */
export async function startPrint(file: FileEntry, canvas: PrinterState["canvas"], map: Record<number, number>,
  tools: ToolColour[], timelapse: boolean, bedLevel: boolean) {
  await control("start", { filename: file.filename, slot_map: slotMap(canvas, map, tools), timelapse, bed_level: bedLevel });
}

/** The start command's slot map for a colour -> slot choice. */
export function slotMap(canvas: PrinterState["canvas"], map: Record<number, number>, tools: ToolColour[]) {
  return tools.map((tool) => {
    const s = canvas.find((c) => c.tray_id === map[tool.t])!;
    return { t: tool.t, canvas_id: s.canvas_id, tray_id: s.tray_id };
  }).sort((a, b) => a.t - b.t);
}

export function StartConfirm({ file, status, onClose, initialMap, bedLevel: sliceBedLevel, timelapse: sliceTimelapse, initialWhen = "now", queueId, later }: {
  /** Print later from a slice: nothing is on the printer yet; PrintEase 3D sends the slice at the start time */
  later?: { sliceId: string; name: string };
  /** `how` is "scheduled" when Later was used (the print hasn't started yet) */
  file: FileEntry; status: PrinterState; onClose: (started: boolean, how?: "now" | "scheduled") => void;
  /** an Up next entry: a scheduled start removes it from the queue when the print actually starts */
  queueId?: number;
  /** open with Start now or Later chosen */
  initialWhen?: "now" | "later";
  /** tool -> tray chosen by a slice; used instead of the colour match */
  initialMap?: Record<number, number>;
  /** the slice's bed levelling choice; the remembered value is used only when the slice has none */
  bedLevel?: boolean;
  timelapse?: boolean;
}) {
  useBackClose(() => onClose(false));
  useEscape(() => onClose(false));
  const toast = useToast();
  const tools: ToolColour[] = file.color_map.length ? file.color_map : [{ t: 0, color: "", name: "" }];
  const [map, setMap] = useState<Record<number, number>>(() => ({ ...preselect(tools, status.canvas), ...initialMap }));
  const [timelapse, setTimelapse] = useState(() => sliceTimelapse ?? remembered(KEY.timelapse));
  const [bedLevel, setBedLevel] = useState(() => sliceBedLevel ?? rememberedBed());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [when, setWhen] = useState<"now" | "later">(initialWhen);
  const [mode, setMode] = useState<"start" | "finish">("start");
  const [at, setAt] = useState("08:00");
  const [bedClear, setBedClear] = useState(false);
  const secs = file.print_time ?? 0;
  const extra = useExtra();
  const plan = /^\d\d:\d\d$/.test(at) ? planTimes(mode, at, secs, new Date(), extra.seconds * 1000) : null;
  const planOk = !!plan && plan.start.getTime() > Date.now() && plan.start.getTime() <= Date.now() + 24 * 3600 * 1000
    && (mode === "start" || secs > 0);
  const { data: spoolData } = useSpools();
  const slot = (tray: number | undefined) => status.canvas.find((s) => s.tray_id === tray);

  // the printer is off: its slots can't be read, so they are checked when it starts (the slice's own slots are used)
  const offlineLater = !!later && !status.online;
  // with the slots as last seen they can be picked and checked, but only as a warning: the start checks the real ones
  const seenSlots = offlineLater && status.canvas.length > 0;
  const checked = checkMap(tools, map, status.canvas);
  const { problems, warnings } = !offlineLater ? checked
    : { problems: [] as string[], warnings: seenSlots ? [...checked.problems, ...checked.warnings] : [] };
  const short = shortages(file, tools, map, spoolData?.slots);
  const idle = status.online && status.state === "idle";
  const canStart = idle && problems.length === 0 && !busy;
  const canSchedule = offlineLater ? !busy : canStart;

  const toggle = (k: string, v: boolean, set: (v: boolean) => void) => { localStorage.setItem(k, v ? "1" : "0"); set(v); };

  async function schedule() {
    if (!plan) return;
    setBusy(true); setError("");
    try {
      const slots = offlineLater
        ? tools.map((tool) => ({ t: tool.t, canvas_id: slot(map[tool.t])?.canvas_id ?? 0, tray_id: map[tool.t] ?? 0 })).sort((a, b) => a.t - b.t)
        : slotMap(status.canvas, map, tools);
      const payload = {
        ...(later ? { slice_id: later.sliceId, name: later.name } : { filename: file.filename }),
        slot_map: slots, timelapse, bed_level: bedLevel, ...(queueId != null ? { queue_id: queueId } : {}) };
      await schedulePrint(mode === "start" ? { payload, start_at: plan.start.toISOString(), bed_clear: true }
        : { payload, finish_at: plan.finish.toISOString(), duration_s: secs, bed_clear: true });
      window.dispatchEvent(new Event(SCHEDULED_CHANGED));
      toast(`Scheduled: starts at ${clock12(plan.start)}`);
      onClose(true, "scheduled");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function start() {
    setBusy(true);
    setError("");
    try {
      await startPrint(file, status.canvas, map, tools, timelapse, bedLevel);
      toast("Print started");
      onClose(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-30 overflow-y-auto bg-bg px-4 pt-4 pb-[calc(24px+env(safe-area-inset-bottom))] desk:flex desk:items-start desk:justify-center desk:bg-black/60 desk:py-12">
      <div className="mx-auto max-w-xl space-y-3 desk:w-full desk:max-w-[560px] desk:rounded-[24px] desk:bg-bg desk:p-6">
        <BackButton onClick={() => onClose(false)} />
        <div className="flex items-center gap-3 rounded-[20px] bg-card p-4">
          {file.thumbnail_url && <img src={file.thumbnail_url} alt="" className="h-16 w-16 shrink-0 rounded-[12px] bg-raised object-contain"
            onError={(e) => (e.currentTarget.style.visibility = "hidden")} />}
          <div className="min-w-0">
            <p className="line-clamp-2 [overflow-wrap:anywhere] text-base leading-snug font-semibold" title={file.filename}>{cleanName(file.filename)}</p>
            <p className="num mt-0.5 text-xs text-muted">
              {[file.print_time != null && duration(file.print_time),
                file.total_filament_used != null && `${file.total_filament_used} g`].filter(Boolean).join(" · ")}
            </p>
            {secs > 0 && extra.prints > 0 && extra.seconds >= 60 && (
              <p className="num mt-0.5 text-xs font-medium" title={`From your last ${extra.prints} finished prints`}>
                {`Likely ${duration(secs + extra.seconds)}`}
                {when === "now" && idle && ` · done ~${clock12(new Date(Date.now() + (secs + extra.seconds) * 1000))}`}
              </p>
            )}
          </div>
        </div>

        <SectionTitle title="Filament" />
        <section className="space-y-3 rounded-[20px] bg-card p-4">
          {tools.map((tool, i) => {
            const s = slot(map[tool.t]);
            const spool = s && s.status !== 0 ? spoolData?.slots.find((x) => x.tray_id === s.tray_id)?.spool ?? null : null;
            const low = !!spool && spool.remaining_g < LOW_G;
            return (
              <div key={tool.t} className="space-y-1.5">
              <div className="flex items-center gap-2">
                <span className="h-7 w-7 shrink-0 rounded-full ring-1 ring-white/15" title="Colour in the file"
                  style={{ background: tool.color || "transparent" }} />
                <span className="w-10 text-xs font-medium text-muted">{tool.name || "–"}</span>
                <ArrowRight {...ICON_SM} className="shrink-0 text-faint" aria-hidden="true" />
                <span className="h-7 w-7 shrink-0 rounded-full ring-1 ring-white/15"
                  style={{ background: s && s.status !== 0 ? s.color : "transparent" }} />
                {offlineLater && !seenSlots
                  ? <span className="flex h-11 min-w-0 flex-1 items-center rounded-[12px] bg-raised px-3 text-sm">{`Slot ${(map[tool.t] ?? 0) + 1}`}</span>
                  : <select aria-label={`Colour ${i + 1}`} value={map[tool.t] ?? ""}
                  onChange={(e) => setMap({ ...map, [tool.t]: Number(e.target.value) })}
                  className="h-11 min-w-0 flex-1 rounded-[12px] bg-raised px-3 text-sm">
                  <option value="" disabled>Pick a slot</option>
                  {status.canvas.map((c) => (
                    <option key={c.tray_id} value={c.tray_id}>
                      Slot {c.tray_id + 1} · {c.status === 0 ? "empty" : `${c.material} ${colourName(c.color) || c.name}`}
                    </option>
                  ))}
                </select>}
              </div>
              {spool && (
                <div className="flex items-center gap-2 pl-1" data-testid="start-spool-bar">
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10">
                    <div className={`h-full rounded-full ${low ? "bg-warn" : "bg-accent"}`}
                      style={{ width: `${Math.max(0, Math.min(100, spool.start_g > 0 ? (spool.remaining_g / spool.start_g) * 100 : 0))}%` }} />
                  </div>
                  <span className={`num text-xs font-medium ${low ? "text-warn" : "text-muted"}`}>{`${Math.round(spool.remaining_g)} g left`}</span>
                </div>
              )}
              </div>
            );
          })}
          {[...problems, ...warnings].map((m) => <p key={m} className="text-xs font-medium text-warn">{m}</p>)}
          {short.map((m) => <Banner key={m} kind="warn" role="status">{m}</Banner>)}
        </section>

        <SectionTitle title="Options" />
        <section className="divide-y divide-white/5 rounded-[20px] bg-card px-4">
          <div className="flex min-h-14 items-center justify-between">
            <span className="text-sm font-medium">Timelapse</span>
            <Toggle label="Timelapse" on={timelapse} onChange={() => toggle(KEY.timelapse, !timelapse, setTimelapse)} />
          </div>
          <div className="flex min-h-14 items-center justify-between">
            <span className="text-sm font-medium">Bed levelling</span>
            <Toggle label="Bed levelling" on={bedLevel} onChange={() => toggle(KEY.bed, !bedLevel, setBedLevel)} />
          </div>
        </section>

        {!offlineLater && <Segmented label="When" value={when} options={[["now", "Start now"], ["later", "Later"]] as const} onChange={setWhen} />}
        {when === "later" && (
          <section className="space-y-3 rounded-[20px] bg-card p-4">
            <Segmented label="Plan by" value={mode} options={[["start", "Start at"], ["finish", "Finish by"]] as const} onChange={setMode} />
            <label className="flex items-center justify-between gap-3 text-sm font-medium">Time
              <input type="time" aria-label="Time" value={at} onChange={(e) => setAt(e.target.value)} className="h-11 rounded-[12px] bg-raised px-3 text-sm" /></label>
            {plan && <p className="num text-xs text-muted">{`Starts ${clock12(plan.start)}`}{secs > 0 ? ` · finishes ~${clock12(plan.finish)}` : ""}</p>}
            {mode === "finish" && secs <= 0 && <p className="text-xs text-warn">This file doesn't say how long it prints, so pick a start time instead.</p>}
            {plan && !planOk && secs > 0 && <p className="text-xs text-warn">{mode === "finish" && plan.start.getTime() <= Date.now()
              ? `That finish time is too soon: the print needs about ${duration(secs + extra.seconds)} including heating. Pick a later finish time or use Start now.`
              : "That is not within the next 24 hours."}</p>}
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" checked={bedClear} onChange={(e) => setBedClear(e.target.checked)} className="mt-0.5 h-5 w-5 accent-[rgb(34,197,94)]" />
              <span>The bed is clear and will stay clear until then</span></label>
            <p className="text-xs text-faint">It starts by itself only if nothing prints before then. You can cancel it on the Printer tab.</p>
          </section>
        )}
        {offlineLater
          ? <Banner kind="info">{`The printer is off. Nothing is sent now: at the start time PrintEase 3D sends the file and starts it if the printer is on and idle, with these slots loaded. Turn it on before then.${status.canvas_seen ? ` Slots as last seen ${seenAt(status.canvas_seen)}.` : ""}`}</Banner>
          : !idle && <Banner kind="warn">The printer is {status.state}; it must be idle to start.</Banner>}
        {error && <Banner kind="error" role="alert">{error}</Banner>}
        <p className="px-1 pt-2 text-xs text-faint">Check the bed is clear before starting.</p>
        <div className="sticky bottom-3 z-10 rounded-full bg-white/[0.08] p-1.5 shadow-[0_10px_30px_-10px_rgb(0_0_0/0.8)] ring-1 ring-white/10 backdrop-blur-xl">
          {when === "now"
            ? <Button kind="primary" onClick={start} disabled={!canStart} className="w-full !min-h-12 !rounded-full shadow-[0_6px_20px_-6px_rgb(34_197_94/0.65)]">Start print</Button>
            : <Button kind="primary" onClick={() => void schedule()} disabled={!canSchedule || !bedClear || !planOk} className="w-full !min-h-12 !rounded-full">Schedule</Button>}
        </div>
      </div>
    </div>
  );
}
