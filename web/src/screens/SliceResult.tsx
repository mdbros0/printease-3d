import { useEffect, useState } from "react";
import { api } from "../api";
import { visibleInterval } from "../visibleInterval";
import { duration, printTime, slicerSeconds } from "../format";
import { useExtra } from "../scheduled";
import { useToast } from "../toast";
import { checkMap, remembered, rememberedBed, StartConfirm, startPrint, START_KEY, type FileEntry, shortages } from "./StartConfirm";
import type { LucideIcon } from "lucide-react";
import { AlarmClock, Bookmark, Clock, Download, Grid3x3, Layers, ListChecks, ListPlus, Palette, Video, Weight, LoaderCircle } from "lucide-react";
import { ActionBar, BackButton, Banner, Button, ICON, ICON_SM, IconStat, Meta, pillPrimary, Toggle } from "../components/ui";
import { ToolpathPreview } from "../components/ToolpathPreview";
import { fileTools } from "../colourPlan";
import { Slicing } from "../components/Slicing";
import { cancelSlice, gcodeUrl, toolpathUrl, type Model, type SliceRow } from "../library";
import type { PrinterState } from "../types";
import { useSpools, type SpoolsData } from "../spools";
import { formatCost, sliceCost, useCurrency } from "../stats";
import { queueJob } from "../queue";
import { partsOf, useSpec } from "../components/SliceCompare";
import { printedLines } from "../partSettings";
import { PartLines } from "../components/PartLines";
import { Separately } from "../components/CombineSheet";

const MANY_SWAPS = 10;   // a combined print by layer with this many colour changes is usually faster By object

const POLL_MS = 700;
const LAYOUT_WARNING = "The file's original layout didn't fit the CC2's bed (its right-front corner is a no-print zone), so OrcaSlicer moved the parts. Check where they are in the preview before printing.";

const NO_TOWER: Record<string, string> = {
  layer_heights: "No prime tower: parts have different layer heights, and the slicer can't build one then. Colours may be less clean after a change.",
  no_room: "No prime tower: there was no room for it on this plate. Colours may be less clean after a change.",
};

const grams = (g: unknown) => `${Math.round(Number(g) * 10) / 10} g`;

interface Sent { file: FileEntry; slot_map: { t: number; canvas_id: number; tray_id: number }[]; name?: string }

export function SliceResult({ sliceId, model, status, onBack, onEditSettings }: {
  sliceId: string; model: Model; status: PrinterState | null;
  onBack: () => void; onEditSettings: () => void;
}) {
  const [slice, setSlice] = useState<SliceRow | null>(null);
  const [error, setError] = useState("");
  const toast = useToast();
  // what Send and print is doing: the upload alone can take a while, so each step is shown
  const [stage, setStage] = useState<"" | "sending" | "starting">("");
  const [later, setLater] = useState(false);
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!stage) { setSeconds(0); return; }
    const t = setInterval(() => setSeconds((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [!stage]); // eslint-disable-line react-hooks/exhaustive-deps
  const [sendMsg, setSendMsg] = useState("");
  const [sent, setSent] = useState<Sent | null>(null);
  const [queued, setQueued] = useState(false);
  const { data: spoolData } = useSpools();
  const currency = useCurrency();
  const extra = useExtra();
  const [timelapse, setTimelapse] = useState(() => remembered(START_KEY.timelapse));
  const [bedLevel, setBedLevel] = useState<boolean | null>(null);   // null until the slice's own choice is known
  const spec = useSpec(!!slice && !!partsOf(slice));
  const flip = (key: string, on: boolean, set: (v: boolean) => void) => { localStorage.setItem(key, on ? "1" : "0"); set(on); };
  const state = slice?.status;
  const active = !state || state === "queued" || state === "running";

  useEffect(() => {
    if (!active) return;
    let live = true;
    const poll = () => api<SliceRow>(`/api/slices/${encodeURIComponent(sliceId)}`).then(
      (s) => { if (live) { setSlice(s); setError(""); } },
      (e: Error) => { if (live) setError(e.message); });
    poll();
    const stop = visibleInterval(poll, POLL_MS);
    return () => { live = false; stop(); };
  }, [sliceId, active]);

  async function cancel() {
    try { await cancelSlice(sliceId); } catch (e) { setError((e as Error).message); }
  }

  async function send(later = false) {
    if (stage) return;
    setStage("sending");
    setSendMsg("");
    setLater(later);
    try {
      if (later) {  // nothing is sent now: the slice goes to the printer at the start time, so the printer may be off
        setSent(await api<Sent>(`/api/slices/${encodeURIComponent(sliceId)}/later`, { method: "POST" }));
        return;
      }
      const s = await api<Sent>(`/api/slices/${encodeURIComponent(sliceId)}/send`, { method: "POST" });
      // one tap: start straight away when every colour has a matching, loaded slot and the printer is idle
      if (!later && status && status.online && status.state === "idle") {
        const tools = s.file.color_map.length ? s.file.color_map : [{ t: 0, color: "", name: "" }];
        const map = Object.fromEntries(s.slot_map.map((m) => [m.t, m.tray_id]));
        const c = checkMap(tools, map, status.canvas);
        // read the spools again: this page may have been open since before another print used some
        const slots = (await api<SpoolsData>("/api/spools").catch(() => null))?.slots ?? spoolData?.slots;
        const short = shortages(s.file, tools, map, slots);
        if (c.problems.length === 0 && c.warnings.length === 0 && short.length === 0) {
          setStage("starting");
          await startPrint(s.file, status.canvas, map, tools, timelapse, bed);
          toast("Print started");
          onBack();
          location.hash = "printer"; // show it warming up
          return;
        }
      }
      if (!later) toast("Sent to printer");
      setSent(s);
    } catch (e) {
      setSendMsg((e as Error).message);
    } finally {
      setStage("");
    }
  }

  const wrap = (body: React.ReactNode) => (
    <section aria-label="Slice" className="space-y-3">
      <BackButton onClick={onBack} />
      <h2 className="text-base font-bold [overflow-wrap:anywhere]">{model.name}</h2>
      {body}
    </section>
  );

  if (!slice) return wrap(error ? <Banner kind="error" role="alert">{error}</Banner> : <p className="text-sm text-muted" role="status">Waiting for the slicer</p>);
  if (state === "queued" || state === "running") {
    return wrap(<>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      <Slicing row={slice} onCancel={cancel} />
    </>);
  }
  if (state === "cancelled") return wrap(<p className="text-sm font-semibold" role="status">Slice cancelled</p>);
  if (state === "failed") {
    return wrap(<>
      <Banner kind="error" role="alert">{slice.error || "Slicing failed"}</Banner>
      <Button onClick={onEditSettings}>Change settings</Button>
    </>);
  }

  const st = (slice.stats ?? {}) as Record<string, unknown>;
  const per = Array.isArray(st.filament_g_per_tool) ? (st.filament_g_per_tool as number[]) : [];
  const trays = Array.isArray(slice.tool_trays) ? (slice.tool_trays as number[]) : [];
  const info = model.info;
  const plate = info?.plates.find((p) => p.index === slice.plate) ?? info?.plates[0];
  const fileColours = info && plate ? fileTools(info, plate) : [];
  const tools = per.map((g, i) => {
    const tray = trays[i];
    const slot = status?.canvas.find((s) => s.tray_id === tray);
    return { g, tray, color: (slot && slot.status !== 0 ? slot.color : null) ?? fileColours[i]?.color ?? null };
  });
  const rows = tools.filter((r) => r.g > 0);
  const cost = spoolData && currency ? sliceCost(tools, spoolData.spools) : null;
  async function queue() {
    try {
      await queueJob({ slice_id: sliceId, timelapse, bed_level: bed,
        slot_map: tools.flatMap((r, t) => (r.tray === undefined || r.tray === null ? [] : [{ t, canvas_id: 0, tray_id: r.tray }])) });
      setQueued(true); toast("Added to Up next on the Printer tab");
    } catch (e) { toast((e as Error).message); }
  }

  const partLines = spec ? printedLines(spec, partsOf(slice)) : [];
  const stat = (icon: LucideIcon, label: string, value: string) => <IconStat icon={icon} label={label} value={value} />;
  const rowBed = (slice.settings as { bed_level?: unknown } | null)?.bed_level;
  const bed = bedLevel ?? (typeof rowBed === "boolean" ? rowBed : rememberedBed());
  if (sent && status) {
    const initialMap = Object.fromEntries(sent.slot_map.map((m) => [m.t, m.tray_id]));
    return <StartConfirm file={sent.file} status={status} initialMap={initialMap}
      bedLevel={bed} timelapse={timelapse} initialWhen={later ? "later" : "now"}
      later={later ? { sliceId, name: sent.name ?? model.name } : undefined}
      onClose={(started) => { setSent(null); if (started) onBack(); }} />;
  }
  return wrap(<>
    {slice.layout_changed && (st.auto_arranged
      ? <Banner kind="info">{`${st.auto_arranged} for supports, so PrintEase 3D spread the parts out (Arrange). The preview shows the layout that will print.`}</Banner>
      : slice.settings?.arrange
      ? <Banner kind="info">The parts were auto-arranged (you used Arrange), so they may sit differently from the editor. The preview shows the layout that will print.</Banner>
      : <Banner kind="warn">{LAYOUT_WARNING}</Banner>)}
    <div data-testid="preview-slot">
      <ToolpathPreview url={toolpathUrl(sliceId)} colours={tools.map((r) => r.color ?? "#cccccc")} hideStats
        stats={{ estimated_time: st.estimated_time as string | undefined, filament_g: st.filament_g as string | number | undefined,
          length_m: st.length_m as number | undefined }} />
    </div>
    {Number(st.preview_simplified) > 0 && (
      <p className="px-1 text-xs text-muted">Simplified preview: hidden infill and inner walls are left out so it stays smooth. The G-code you print is complete.</p>
    )}
    <div className="grid grid-cols-4 divide-x divide-white/5 rounded-[20px] bg-card py-4">
      {stat(Clock, "Time", printTime(st.estimated_time))}
      {stat(Weight, "Filament", grams(st.filament_g))}
      {stat(Palette, "Colour changes", String(st.tool_changes ?? 0))}
      {stat(Layers, "Layers", String(st.layers ?? ""))}
    </div>
    {Number(st.prime_tower_g) > 0 && (
      <p className="px-1 text-xs text-muted">{`Includes a ${grams(st.prime_tower_g)} prime tower for clean colour changes. It also adds some time; you can turn it off in Advanced settings.`}</p>
    )}
    {NO_TOWER[String(st.prime_tower)] && <Banner kind="warn">{NO_TOWER[String(st.prime_tower)]}</Banner>}
    {partLines.length > 0 && (
      <section aria-label="Per-part settings" className="rounded-[20px] bg-card px-4 py-3">
        <h3 className="text-sm font-semibold">{`${partLines.length} ${partLines.length === 1 ? "part has its" : "parts have their"} own settings`}</h3>
        <PartLines lines={partLines} />
      </section>
    )}
    {extra.prints > 0 && extra.seconds >= 60 && slicerSeconds(st.estimated_time) > 0 && (
      <p className="px-1 text-sm text-muted">Likely time{" "}
        <span className="num font-semibold text-fg">{duration(slicerSeconds(st.estimated_time) + extra.seconds)}</span>
        {" with heating and levelling"}</p>
    )}
    {/ – combined$/.test(model.name) && (
      <Separately modelId={model.id} combined={String(st.estimated_time ?? "")} className="rounded-[16px] bg-raised px-3 py-2.5 text-sm text-muted" />
    )}
    {/ – combined$/.test(model.name) && Number(st.tool_changes ?? 0) >= MANY_SWAPS
      && (slice.settings?.overrides as Record<string, unknown> | undefined)?.print_sequence !== "by object" && (
      <p className="rounded-[16px] bg-raised px-3 py-2.5 text-sm text-warn">
        {`${st.tool_changes} colour changes make this slow. To print it all in one colour, pick Single colour under Colour mode (Change settings). If each plate is one colour, combining again with Print style By object also cuts the changes (the Spider-Man eyes went from 51 to 18 min).`}
      </p>
    )}
    {cost != null && <p className="px-1 text-sm text-muted">Estimated cost <span className="num font-semibold text-fg">{formatCost(cost.low, currency)}{cost.high > cost.low && ` to ${formatCost(cost.high, currency)}`}</span>
      {rows.every((r) => r.tray != null) ? " from the spools in its slots" : cost.high > cost.low ? ", depending on the slot" : " from your loaded spools"}</p>}
    {rows.length > 0 && (
      <ul className="space-y-2 rounded-[20px] bg-card p-2">
        {rows.map((r, i) => (
          <li key={i} className="num flex items-center gap-3 rounded-[16px] px-3 py-2.5 text-sm">
            <span data-testid="colour-swatch" className="h-7 w-7 shrink-0 rounded-full border border-white/20" style={r.color ? { backgroundColor: r.color } : undefined} />
            <span className="flex-1 font-medium">{r.tray != null ? `Slot ${r.tray + 1}` : `Colour ${i + 1}`}</span>
            <Meta icon={Weight} label="Filament" className="text-muted">{grams(r.g)}</Meta>
          </li>
        ))}
      </ul>
    )}
    <section aria-label="Print options" className="divide-y divide-white/5 rounded-[20px] bg-card px-4">
      <div className="flex min-h-16 items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-raised text-muted"><Video {...ICON} /></span>
        <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">Timelapse</span><span className="block text-xs text-muted">Record a video of the print</span></span>
        <Toggle label="Timelapse" on={timelapse} onChange={() => flip(START_KEY.timelapse, !timelapse, setTimelapse)} />
      </div>
      <div className="flex min-h-16 items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-raised text-muted"><Grid3x3 {...ICON} /></span>
        <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">Bed levelling</span><span className="block text-xs text-muted">{bed ? "Levels before printing" : "Uses the printer's saved bed mesh"}</span></span>
        <Toggle label="Bed levelling" on={bed} onChange={() => flip(START_KEY.bed, !bed, setBedLevel)} />
      </div>
    </section>
    <div className="flex items-center justify-between gap-3 px-1">
      <p className="text-xs text-faint">Check the bed is clear before printing.</p>
      <button type="button" onClick={() => void send(true)} disabled={!status || !!stage}
        className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-full px-3 text-sm font-semibold text-accent disabled:opacity-40">
        <AlarmClock {...ICON_SM} />Print later</button>
    </div>
    {sendMsg && <Banner kind="info" role="status">{sendMsg}</Banner>}
    {stage && (
      <Banner kind="info" role="status">
        {stage === "sending" ? "Step 1 of 2: sending the file to the printer. Big files can take a minute."
          : "Step 2 of 2: file sent. Starting the print…"}
      </Banner>
    )}
    <ActionBar>
      <a href={gcodeUrl(sliceId)} download aria-label="Save G-code" className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-white/10 text-fg active:bg-white/20"><Download {...ICON} /></a>
      <button type="button" onClick={() => void queue()} disabled={queued} aria-label={queued ? "Queued" : "Add to queue"} title={queued ? "Queued" : "Add to Up next"}
        className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-white/10 text-fg active:bg-white/20 disabled:text-accent">
        {queued ? <ListChecks {...ICON} /> : <ListPlus {...ICON} />}</button>
      <button type="button" onClick={onBack} aria-label="Save for later" title="Save for later (it stays in the library)"
        className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-white/10 text-fg active:bg-white/20"><Bookmark {...ICON} /></button>
      <Button kind="primary" onClick={() => void send()} disabled={!status} className={`${pillPrimary} whitespace-nowrap`}>
        {stage
          ? <><LoaderCircle {...ICON_SM} className="animate-spin" />{`${stage === "sending" ? "Sending" : "Starting"}… ${seconds}s`}</>
          : "Send and print"}
      </Button>
    </ActionBar>
  </>);
}
