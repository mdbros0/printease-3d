import { useCallback, useEffect, useState } from "react";
import { Film, History as HistoryIcon, RotateCcw, Star } from "lucide-react";
import { api } from "../api";
import { EmptyState, SkeletonList } from "../components/feedback";
import { Banner, Button, ICON, ICON_SM, MetaLine, SectionHeading, Sheet, StatusDot } from "../components/ui";
import { cleanName, colourName, dateTime12, duration, timeDiff } from "../format";
import type { PrinterState } from "../types";
import { DeductSheet } from "../components/DeductSheet";
import { StartConfirm, type FileEntry } from "./StartConfirm";
import { clearOutcome, NOTE_MAX, OUTCOME_TAGS, saveOutcome, type Outcome } from "../outcome";
import { formatCost, type Cost } from "../stats";
import { queueJob, type SlotMapEntry } from "../queue";
import { useToast } from "../toast";

/** A picture that leaves a plain tile, not a broken-image icon, when it cannot load. */
function Snap({ src, alt }: { src: string; alt: string }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [src]);
  return (
    <div className="h-16 w-16 shrink-0 overflow-hidden rounded-[12px] bg-raised">
      {!broken && <img src={src} alt={alt} onError={() => setBroken(true)} className="h-full w-full object-cover" />}
    </div>
  );
}

interface Timelapse { name: string; ready: boolean; url: string }
interface PrintRow {
  id: number; progress: number | null; filename: string; name: string; started: string; ended: string | null; result: string;
  used_g: number; deduction: string; trays_seen: number[]; grams: { suggested?: Record<string, number> } | null; snapshots: Record<string, string>; timelapse: Timelapse | null;
  outcome?: Outcome | null;
  cost?: Cost | null;
  /** the slicer's print time, seconds */
  estimated_s?: number | null;
  slot_map?: SlotMapEntry[] | null;
  slice_id?: string | null;
}
interface Reprint { file: FileEntry; slot_map: { t: number; canvas_id: number; tray_id: number }[] }

const RESULT: Record<string, [string, "good" | "bad" | "warn" | "live" | "muted"]> = {
  completed: ["Done", "good"], cancelled: ["Cancelled", "muted"], failed: ["Failed", "bad"],
  printing: ["Printing", "live"],
};

const costText = (c: Cost) => `${formatCost(c.total, c.currency)}${c.estimate ? " est." : ""}`;

function tookS(r: PrintRow): number | null {
  const s = r.ended ? (Date.parse(r.ended) - Date.parse(r.started)) / 1000 : NaN;
  return Number.isFinite(s) && s >= 0 ? s : null;
}
const took = (r: PrintRow) => duration(tookS(r));

/** Only a finished print can be compared with the slicer's time. */
function vsEstimate(r: PrintRow): string {
  const s = tookS(r);
  return r.result === "completed" && r.estimated_s && s !== null ? timeDiff(s - r.estimated_s) : "";
}

export function History({ status }: { status: PrinterState | null }) {
  const [rows, setRows] = useState<PrintRow[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);
  const [sent, setSent] = useState<Reprint | null>(null);
  const [deduct, setDeduct] = useState<PrintRow | null>(null);
  const [open, setOpen] = useState<PrintRow | null>(null);

  const load = useCallback(() => {
    api<PrintRow[]>("/api/history").then((r) => { setRows(r); setError(""); }, (e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    window.addEventListener("printhub:refresh", load);
    return () => window.removeEventListener("printhub:refresh", load);
  }, [load]);
  // #library/history/<id> (from a spool's history) opens that print
  useEffect(() => {
    const id = Number(location.hash.replace(/^#/, "").split("/")[2]);
    if (rows && id) { const hit = rows.find((r) => r.id === id); if (hit) setOpen(hit); }
  }, [rows]);
  const close = () => {
    setOpen(null);
    if (/^#library\/history\/\d+/.test(location.hash)) history.replaceState(null, "", "#library/history");
  };

  async function reprint(r: PrintRow) {
    setBusy(r.id); setError("");
    try { setSent(await api<Reprint>(`/api/history/${r.id}/reprint`, { method: "POST" })); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  }

  if (sent && status) {
    const initialMap = Object.fromEntries(sent.slot_map.map((m) => [m.t, m.tray_id]));
    return <StartConfirm file={sent.file} status={status} initialMap={initialMap}
      onClose={(started) => { setSent(null); if (started) load(); }} />;
  }

  return (
    <div className="space-y-3">
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {rows === null && !error && <SkeletonList rows={3} />}
      {rows?.length === 0 && <EmptyState icon={<HistoryIcon {...ICON} size={32} />} title="No prints yet" hint="Prints you start from PrintEase 3D or the printer show up here." />}
      {deduct && (
        <DeductSheet row={deduct} allTrays={status?.canvas.map((c) => c.tray_id)}
          onClose={(done) => { setDeduct(null); if (done) load(); }} />
      )}
      {open && (
        <DetailSheet row={open} status={status} busy={busy !== null}
          onReprint={() => { const r = open; setOpen(null); void reprint(r); }}
          onDeduct={() => { const r = open; setOpen(null); setDeduct(r); }} onClose={close}
          onRated={(o) => {
            setOpen({ ...open, outcome: o });
            setRows((rs) => rs?.map((x) => (x.id === open.id ? { ...x, outcome: o } : x)) ?? rs);
          }} />
      )}
      <ul className="space-y-3">
        {rows?.map((r) => {
          const [label, tone] = RESULT[r.result] ?? ["Unknown", "muted"];
          const snap = r.snapshots.finished ?? r.snapshots.first_layer_done ?? r.snapshots.thumbnail
            ?? `/api/files/${encodeURIComponent(r.filename)}/thumbnail`;
          const when = dateTime12(new Date(r.started));
          const rate = !r.outcome && r.ended && (r.result === "completed" || r.result === "cancelled");
          const link = "inline-flex min-h-8 items-center gap-1 text-xs font-semibold";
          return (
            <li key={r.id} onClick={() => setOpen(r)} className="flex cursor-pointer items-center gap-3 rounded-[20px] bg-card p-3 active:bg-raised">
              <Snap src={snap} alt={`${r.name} snapshot`} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{cleanName(r.name)}</p>
                <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5">
                  <StatusDot tone={tone}>{label}</StatusDot>
                  {r.outcome && <StatusDot tone={r.outcome.outcome === "good" ? "good" : "bad"}>{r.outcome.outcome === "good" ? "Good" : "Problem"}</StatusDot>}
                  {r.cost && <span className="num text-xs font-semibold text-fg">{costText(r.cost)}</span>}
                </span>
                <p className="num mt-0.5 text-xs text-muted">{when}</p>
                <MetaLine items={[took(r), r.used_g > 0 && `${Math.round(r.used_g * 10) / 10} g`]} />
                {(rate || r.deduction === "needs_confirm" || r.timelapse?.ready) && (
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-4">
                    {rate && (
                      <button type="button" aria-label={`Rate ${r.name}`} onClick={(e) => { e.stopPropagation(); setOpen(r); }}
                        className={`${link} text-fg`}><Star {...ICON_SM} className="h-3.5 w-3.5" />Rate</button>
                    )}
                    {r.deduction === "needs_confirm" && (
                      <button type="button" onClick={(e) => { e.stopPropagation(); setDeduct(r); }} className={`${link} text-warn`}>Needs your OK</button>
                    )}
                    {r.timelapse?.ready && (
                      <a href="#timelapses" onClick={(e) => e.stopPropagation()} aria-label={`Timelapse of ${r.name}`} className={`${link} text-accent`}>
                        <Film {...ICON_SM} className="h-3.5 w-3.5" />Timelapse</a>
                    )}
                  </span>
                )}
              </div>
              <button type="button" onClick={(e) => { e.stopPropagation(); void reprint(r); }} disabled={busy !== null || !status}
                aria-label={`Reprint ${r.name}`} title="Reprint"
                className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised text-fg active:bg-white/15 disabled:opacity-40"><RotateCcw {...ICON_SM} /></button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** "How did it go?": Good saves at once; Problem asks for tags and a note. */
function RateBlock({ row: r, onRated }: { row: PrintRow; onRated: (o: Outcome | null) => void }) {
  const [problem, setProblem] = useState(r.outcome?.outcome === "problem");
  const [tags, setTags] = useState<string[]>(r.outcome?.tags ?? []);
  const [note, setNote] = useState(r.outcome?.note ?? "");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  async function save(outcome: Outcome["outcome"]) {
    setSaving(true); setMsg("");
    try {
      onRated(await saveOutcome(r.id, { outcome, tags: outcome === "good" ? [] : tags, note }));
      setMsg("Saved");
    } catch (e) { setMsg((e as Error).message); } finally { setSaving(false); }
  }
  async function clear() {
    setSaving(true); setMsg("");
    try { await clearOutcome(r.id); onRated(null); setProblem(false); setTags([]); setNote(""); }
    catch (e) { setMsg((e as Error).message); } finally { setSaving(false); }
  }
  const pick = (on: boolean, tone: string) => `rounded-full px-4 py-2 text-sm font-semibold ${on ? tone : "bg-raised text-muted"}`;
  const good = r.outcome?.outcome === "good" && !problem;
  return (
    <section className="mt-4 rounded-[16px] bg-raised/40 p-3">
      <div className="flex items-center justify-between gap-2">
        <SectionHeading>How did it go?</SectionHeading>
        {r.outcome && <button type="button" onClick={() => void clear()} disabled={saving} className="text-xs text-muted underline">Clear</button>}
      </div>
      <div className="mt-2 flex gap-2">
        <button type="button" aria-pressed={good} disabled={saving} onClick={() => { setProblem(false); void save("good"); }}
          className={pick(good, "bg-accent/20 text-accent")}>Good</button>
        <button type="button" aria-pressed={problem} disabled={saving} onClick={() => setProblem(true)}
          className={pick(problem, "bg-red-500/20 text-danger")}>Problem</button>
      </div>
      {problem && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap gap-2">
            {OUTCOME_TAGS.map((t) => {
              const on = tags.includes(t.id);
              return (
                <button key={t.id} type="button" aria-pressed={on}
                  onClick={() => setTags(on ? tags.filter((x) => x !== t.id) : [...tags, t.id])}
                  className={`rounded-full border px-3 py-1 text-xs ${on ? "border-danger/60 bg-red-500/15 text-danger" : "border-line text-muted"}`}>{t.label}</button>
              );
            })}
          </div>
          <textarea aria-label="Note" value={note} maxLength={NOTE_MAX} rows={2} onChange={(e) => setNote(e.target.value)}
            placeholder="What went wrong? (optional)" className="w-full rounded-[12px] bg-raised p-2 text-sm" />
          <Button kind="primary" className="w-full" disabled={saving} onClick={() => void save("problem")}>{saving ? "Saving…" : "Save rating"}</Button>
        </div>
      )}
      {msg && <p role="status" className="mt-2 text-xs text-muted">{msg}</p>}
    </section>
  );
}

function DetailSheet({ row: r, status, busy, onReprint, onDeduct, onClose, onRated }: {
  row: PrintRow; status: PrinterState | null; busy: boolean; onReprint: () => void; onDeduct: () => void; onClose: () => void;
  onRated: (o: Outcome | null) => void;
}) {
  const [label, tone] = RESULT[r.result] ?? ["Unknown", "muted" as const];
  const name = cleanName(r.name);
  const [queued, setQueued] = useState(false);
  const toast = useToast();
  async function queueAgain() {
    try {
      await queueJob(r.slice_id ? { slice_id: r.slice_id, slot_map: r.slot_map ?? [] } : { filename: r.filename, slot_map: r.slot_map ?? [] });
      setQueued(true); toast("Added to Up next on the Printer tab");
    } catch (e) { toast((e as Error).message); }
  }
  const snaps = [["Finished", r.snapshots.finished], ["First layer", r.snapshots.first_layer_done]].filter((x): x is [string, string] => !!x[1]);
  const [video, setVideo] = useState(false);
  const [making, setMaking] = useState(false);
  const [madeMsg, setMadeMsg] = useState("");
  async function makeVideo() {
    if (!r.timelapse) return;
    setMaking(true); setMadeMsg("");
    try {
      await api(`/api/timelapses/${encodeURIComponent(r.timelapse.name)}/render`, { method: "POST" });
      setMadeMsg("The printer is building it. Reopen this print in about a minute.");
    } catch (e) {
      setMadeMsg((e as Error).message);
    } finally {
      setMaking(false);
    }
  }
  const [broken, setBroken] = useState(false);
  const thumb = `/api/files/${encodeURIComponent(r.filename)}/thumbnail`;
  const by = r.grams && "by_tray" in r.grams ? (r.grams as { by_tray?: Record<string, number> }).by_tray : undefined;
  const trays = Object.keys(by ?? {}).length ? Object.entries(by!).map(([t, g]) => [Number(t), g] as [number, number]) : r.trays_seen.map((t) => [t, 0] as [number, number]);
  const row = (l: string, v: string) => v ? <div className="flex justify-between gap-4 py-2 text-sm"><dt className="text-muted">{l}</dt><dd className="num text-right font-semibold">{v}</dd></div> : null;
  return (
    <Sheet label={`${name} details`} title={name} sub={<StatusDot tone={tone}>{label}</StatusDot>} onClose={onClose}>
        <img src={r.snapshots.finished ?? thumb} alt="" onError={() => setBroken(true)} hidden={broken}
          className="aspect-[4/3] w-full rounded-[16px] bg-raised object-contain" />
        {snaps.length > 1 && (
          <div className="mt-2 flex gap-2">{snaps.map(([n, u]) => <img key={n} src={u} alt={`${n} snapshot`} className="h-16 w-16 rounded-[12px] bg-raised object-cover" />)}</div>
        )}
        <dl className="mt-3 divide-y divide-line">
          {row("Started", dateTime12(new Date(r.started)))}
          {row("Ended", r.ended ? dateTime12(new Date(r.ended)) : "")}
          {row("Estimated", duration(r.estimated_s))}
          {row("Took", [took(r), vsEstimate(r)].filter(Boolean).join(" · "))}
          {row("Progress", r.result === "completed" ? "100%" : `${r.progress ?? 0}%`)}
          {row("Filament used", r.used_g > 0 ? `${r.used_g} g` : "")}
          {row("Cost", r.cost ? costText(r.cost) : "")}
          {row("File", r.filename)}
        </dl>
        {trays.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {trays.map(([t, g]) => {
              const slot = status?.canvas.find((s) => s.tray_id === t);
              return (
                <span key={t} className="num flex items-center gap-2 rounded-full bg-raised px-3 py-1 text-xs">
                  <span className="h-3 w-3 rounded-full ring-1 ring-white/20" style={{ background: slot?.color ?? "#555" }} />
                  {`Slot ${t + 1}${slot ? ` ${colourName(slot.color)}` : ""}${g ? ` · ${Math.round(g * 10) / 10} g` : ""}`}
                </span>
              );
            })}
          </div>
        )}
        {r.timelapse && !r.timelapse.ready && (
          <div className="mt-3">
            <Button onClick={() => void makeVideo()} disabled={making} className="w-full"><Film {...ICON_SM} />{making ? "Asking the printer…" : "Make the timelapse video"}</Button>
            {madeMsg && <p className="mt-1 text-xs text-muted">{madeMsg}</p>}
          </div>
        )}
        {r.timelapse?.ready && (
          <div className="mt-3">
            <Button onClick={() => setVideo(!video)} className="w-full"><Film {...ICON_SM} />{video ? "Hide timelapse" : "Play timelapse"}</Button>
            {video && <video src={r.timelapse.url} controls autoPlay playsInline className="mt-2 w-full rounded-[12px]" />}
          </div>
        )}
        {r.ended && (r.result === "completed" || r.result === "cancelled") && <RateBlock row={r} onRated={onRated} />}
        <div className="mt-4 grid gap-2">
          {r.deduction === "needs_confirm" && <Button onClick={onDeduct}>Confirm filament used</Button>}
          <Button kind="primary" onClick={onReprint} disabled={busy || !status}>Print again</Button>
          <Button onClick={() => void queueAgain()} disabled={queued}>{queued ? "Queued in Up next" : "Queue again"}</Button>
        </div>
    </Sheet>
  );
}
