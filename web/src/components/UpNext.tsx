import { useCallback, useEffect, useState } from "react";
import { AlarmClock, ArrowDown, ArrowUp, ChevronDown, Combine, ListOrdered, Play, Star, X } from "lucide-react";
import { Banner, Button, ICON_SM } from "./ui";
import { cleanName, printTime } from "../format";
import { useToast } from "../toast";
import type { PrinterState } from "../types";
import { StartConfirm, type FileEntry } from "../screens/StartConfirm";
import { CombineSheet } from "./CombineSheet";
import { api } from "../api";
import type { Model } from "../library";
import { getQueue, moveEntry, prepareEntry, QUEUE_CHANGED, removeEntry, type Prepared, type QueueData, type SlotMapEntry } from "../queue";

const iconBtn = "grid h-10 w-10 shrink-0 place-items-center rounded-full text-muted active:bg-raised disabled:opacity-25";
const OPEN_KEY = "printhub.upnext.open";
const meta = (e: QueueData["entries"][number]) =>
  [e.estimated_time != null ? printTime(e.estimated_time) : "", e.filament_g != null ? `${Math.round(Number(e.filament_g))} g` : ""].filter(Boolean).join(" · ");

/** Printer tab: the jobs lined up next. Nothing starts by itself: Start next opens the start screen for the first job. */
export function UpNext({ status }: { status: PrinterState | null }) {
  const [data, setData] = useState<QueueData | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState<(Prepared & { later?: { sliceId: string; name: string } }) | null>(null);
  const [open, setOpen] = useState(() => localStorage.getItem(OPEN_KEY) === "1");
  const [combining, setCombining] = useState<Model[] | null>(null);
  const toast = useToast();
  const load = useCallback(() => {
    getQueue().then((d) => setData(Array.isArray(d?.entries) ? d : null), () => {});
  }, []);
  useEffect(() => {
    window.addEventListener(QUEUE_CHANGED, load);
    return () => window.removeEventListener(QUEUE_CHANGED, load);
  }, [load]);
  // a print ending changes the last print and what can start
  const state = status?.state;
  useEffect(() => { load(); }, [state, load]);

  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); load(); } catch (e) { setError((e as Error).message); }
  };
  async function startNext() {
    if (!data?.entries.length) return;
    setBusy(true); setError("");
    try { setReady(await prepareEntry(data.entries[0].id)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  // the printer is off: nothing can be sent, but a slice can be planned (PrintEase 3D sends it at the start time)
  async function planNext() {
    const e = data?.entries[0];
    if (!e?.slice_id) return;
    setBusy(true); setError("");
    try {
      const p = await api<{ file: FileEntry; slot_map: SlotMapEntry[]; name: string }>(`/api/slices/${encodeURIComponent(e.slice_id)}/later`, { method: "POST" });
      setReady({ file: p.file, slot_map: e.slot_map.length ? e.slot_map : p.slot_map, timelapse: e.timelapse, bed_level: e.bed_level,
        queue_id: e.id, later: { sliceId: e.slice_id, name: p.name } });
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }

  if (ready && status) {
    const initialMap = Object.fromEntries(ready.slot_map.map((m) => [m.t, m.tray_id]));
    return <StartConfirm file={ready.file} status={status} initialMap={initialMap} bedLevel={ready.bed_level} timelapse={ready.timelapse}
      queueId={ready.queue_id} later={ready.later} initialWhen={ready.later ? "later" : "now"}
      onClose={(started, how) => {
        const id = ready.queue_id;
        setReady(null);
        // a scheduled job stays in Up next until it really starts (PrintEase 3D removes it then), so a failed or cancelled schedule loses nothing
        if (started && how !== "scheduled") void removeEntry(id).then(load, () => toast("Started; remove it from Up next by hand"));
      }} />;
  }
  // queued plates of Library models (one per plate) that could become one print
  const combinable = (data?.entries ?? []).filter((e, k, all) => e.model_id && e.plate
    && all.findIndex((o) => o.model_id === e.model_id && o.plate === e.plate) === k);
  async function openCombine() {
    try {
      const ids = [...new Set(combinable.map((e) => e.model_id as string))];
      const models = await Promise.all(ids.map((id) => api<Model>(`/api/library/models/${encodeURIComponent(id)}`)));
      setCombining(models.filter((m) => m.status === "ready"));
    } catch (e) { setError((e as Error).message); }
  }
  if (!data || data.entries.length === 0) return null;
  const idle = !!status?.online && status.state === "idle";
  const off = !!status && !status.online;
  const last = data.last_print;
  const [next, ...rest] = data.entries;
  const toggle = () => setOpen((o) => { localStorage.setItem(OPEN_KEY, o ? "0" : "1"); return !o; });

  return (
    <section role="region" aria-label="Up next" className="rounded-[20px] bg-card p-3">
      <button type="button" onClick={toggle} aria-expanded={open}
        className="flex min-h-11 w-full items-center gap-3 rounded-[16px] px-1 text-left">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-accent/15 text-accent"><ListOrdered {...ICON_SM} /></span>
        <span className="min-w-0 flex-1">
          <span className="block text-xs font-medium uppercase tracking-wide text-muted">Up next</span>
          {open
            ? <span className="num block text-sm font-semibold">{`${data.entries.length} queued`}</span>
            : <span className="block truncate text-sm font-semibold">{next.label}
                <span className="num font-normal text-muted">{meta(next) ? ` · ${meta(next)}` : ""}</span></span>}
        </span>
        {!open && rest.length > 0 && <span className="num shrink-0 rounded-full bg-raised px-2 py-0.5 text-xs text-muted">{`+${rest.length} more`}</span>}
        <ChevronDown {...ICON_SM} className={`shrink-0 text-muted transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {error && <div className="mt-2"><Banner kind="error" role="alert">{error}</Banner></div>}
      {open && (
        <>
          <ol className="mt-1 space-y-1">
            {data.entries.map((e, n) => (
              <li key={e.id} className={`flex items-center gap-2 rounded-[16px] px-2 py-1.5 ${n === 0 ? "bg-raised" : ""}`}>
                <span className={`num grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs ${n === 0 ? "bg-accent text-black" : "bg-raised text-muted"}`}>{n + 1}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{e.label}</span>
                  {meta(e) && <span className="num block text-xs text-muted">{meta(e)}</span>}
                </span>
                {data.entries.length > 1 && (<>
                  <button aria-label={`Move ${e.label} up`} disabled={n === 0} className={iconBtn} onClick={() => void act(() => moveEntry(e.id, n - 1))}><ArrowUp {...ICON_SM} /></button>
                  <button aria-label={`Move ${e.label} down`} disabled={n === data.entries.length - 1} className={iconBtn} onClick={() => void act(() => moveEntry(e.id, n + 1))}><ArrowDown {...ICON_SM} /></button>
                </>)}
                <button aria-label={`Remove ${e.label}`} className={iconBtn} onClick={() => void act(() => removeEntry(e.id))}><X {...ICON_SM} /></button>
              </li>
            ))}
          </ol>
          {combinable.length >= 2 && (
            <button type="button" onClick={() => void openCombine()}
              className="mt-1 flex min-h-11 w-full items-center gap-2 rounded-[16px] px-2 text-left text-xs text-muted">
              <Combine {...ICON_SM} className="shrink-0" /><span className="flex-1">{`Combine ${combinable.length} into one print`}</span>
            </button>
          )}
          {idle && last && !last.rated && (last.result === "completed" || last.result === "cancelled") && (
            <a href={`#library/history/${last.id}`} aria-label={`Rate ${last.name}`}
              className="mt-1 flex min-h-11 items-center gap-2 px-2 text-xs text-muted">
              <Star {...ICON_SM} className="shrink-0" /><span className="truncate">{`Rate the last print (${cleanName(last.name)})`}</span>
            </a>
          )}
        </>
      )}
      {off && next.slice_id
        ? <Button className="mt-2 w-full" disabled={busy} onClick={() => void planNext()} label="Print later">
            <AlarmClock {...ICON_SM} className="shrink-0" />{busy ? "Getting it ready…" : "Print later"}
          </Button>
        : <Button kind="primary" className="mt-2 w-full" disabled={!idle || busy} onClick={() => void startNext()} label="Start next">
            <Play {...ICON_SM} className="shrink-0" /><span className="truncate">{busy ? "Getting it ready…" : `Start ${next.label}`}</span>
          </Button>}
      {!idle && <p className="mt-1 text-center text-xs text-muted">{off
        ? next.slice_id ? "The printer is off. Turn it on to start now, or pick a time." : "The printer is off. Turn it on to start this."
        : "Start next works when the printer is idle and the bed is clear."}</p>}
      {combining && (
        <CombineSheet models={combining} initial={combinable.map((e) => ({ model_id: e.model_id as string, plate: e.plate as number }))}
          jobs={combinable.length}
          onRemoveJobs={async () => { for (const e of combinable) await removeEntry(e.id); window.dispatchEvent(new Event(QUEUE_CHANGED)); }}
          onClose={() => setCombining(null)}
          onDone={(id) => { setCombining(null); location.hash = `library/model/${id}`; }} />
      )}
    </section>
  );
}
