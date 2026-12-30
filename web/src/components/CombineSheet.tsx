import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useAway } from "../away";
import { fileTools } from "../colourPlan";
import { hoursText } from "../format";
import { getDefaults, type Model } from "../library";
import { Banner, Button, Segmented, Sheet, TickBox } from "./ui";

export interface CombineSource {
  model_id: string; plate: number; name: string; seconds: number | null; tool_changes: number | null;
  busy?: { progress: number; queue_pos: number | null } | null;   // still slicing for the comparison
  failed?: string | null;                                          // its latest slice failed: why
}
const MAX_COLOURS = 4;
export const OVERHEAD_KEY = "printhub.combine.overhead_min";
export const overheadMin = () => Math.max(0, Number(localStorage.getItem(OVERHEAD_KEY) ?? 10) || 0);

/** "Separately: 2 prints · 22m + 10 min plate change" from each source plate's last slice. */
export function separatelyText(sources: CombineSource[], overhead: number): string {
  const n = sources.length, extra = overhead * (n - 1);
  const known = sources.reduce((t, s) => t + (s.seconds ?? 0), 0);
  const missing = sources.filter((s) => s.seconds == null).length;
  const time = hoursText(known / 3600);
  const change = `${extra}m plate change${n > 2 ? "s" : ""}`;
  return missing
    ? `Separately: ${n} prints · ${time ? `at least ${time} + ` : ""}${change} (${missing} plate${missing > 1 ? "s" : ""} not sliced yet)`
    : `Separately: ${n} prints · ${time} + ${change}`;
}

/** The "separately" comparison for a combined model, with a button that slices the plates never sliced
 * (in the background, same process) and keeps checking until their times are in. */
export function Separately({ modelId, initial, combined, overhead = overheadMin(), pollMs = 5000, className = "text-xs text-muted" }:
  { modelId: string; initial?: CombineSource[]; combined?: string; overhead?: number; pollMs?: number; className?: string }) {
  const [sources, setSources] = useState<CombineSource[] | null>(initial ?? null);
  const [state, setState] = useState<"" | "busy" | "error">("");
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const url = `/api/library/models/${encodeURIComponent(modelId)}/combined`;
  const load = () => api<{ sources: CombineSource[] }>(url).then((r) => { setSources(r.sources); return r.sources; });
  useEffect(() => { if (!initial) load().catch(() => {}); return () => clearTimeout(timer.current); }, [modelId]); // eslint-disable-line react-hooks/exhaustive-deps
  const missing = (sources ?? []).filter((s) => s.seconds == null).length;
  const busy = (sources ?? []).filter((s) => s.busy);
  const failed = (sources ?? []).filter((s) => s.seconds == null && !s.busy && s.failed);
  const idlePolls = useRef(0);
  // keep polling while plates are slicing (also after leaving the page and coming back: the server knows)
  const waiting = missing > 0 && (busy.length > 0 || (state === "busy" && failed.length === 0));
  useEffect(() => {
    if (!waiting) return;
    idlePolls.current = busy.length ? 0 : idlePolls.current + 1;
    if (idlePolls.current > 5) { setState(""); return; }   // nothing ever started: offer the button again
    timer.current = setTimeout(() => { load().catch(() => {}); }, pollMs);
    return () => clearTimeout(timer.current);
  }, [sources, state]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (state === "busy" && (missing === 0 || (busy.length === 0 && failed.length > 0))) setState("");
  }, [sources, state]); // eslint-disable-line react-hooks/exhaustive-deps
  async function sliceRest() {
    setState("busy");
    idlePolls.current = 0;
    try {
      await api(`${url}/slice-sources`, { method: "POST" });
      await load().catch(() => {});
    } catch { setState("error"); }
  }
  if (!sources) return null;
  const slicing = waiting;
  return (
    <div className={className}>
      <p>{separatelyText(sources, overhead)}</p>
      {combined && missing === 0 && <p className="mt-0.5 font-semibold text-fg">{savingText(sources, overhead, combined)}</p>}
      {slicing && (
        <div className="mt-2 space-y-2">
          {busy.map((s) => {
            const pct = Math.round((s.busy!.progress ?? 0) * 100);
            const label = `Plate ${s.plate}`;
            return (
              <div key={`${s.model_id}:${s.plate}`}>
                <p className="text-xs">{s.busy!.queue_pos ? `${label}: waiting in the queue` : `${label}: slicing · ${pct}%`}</p>
                <div role="progressbar" aria-label={`${label} slicing`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}
                  className="mt-1 h-1.5 overflow-hidden rounded-full bg-card">
                  <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
          {busy.length === 0 && <p className="text-xs">Starting…</p>}
          <p className="text-xs">This runs in the background: you can leave this page and come back.</p>
        </div>
      )}
      {!slicing && failed.map((s) => (
        <p key={`${s.model_id}:${s.plate}`} className="mt-1 text-xs text-danger">{`Plate ${s.plate} couldn't be sliced: ${s.failed!.split(":")[0]}`}</p>
      ))}
      {!slicing && failed.length > 0 && <p className="mt-1 text-xs">Try again spreads the parts out a little; it only affects this comparison.</p>}
      {missing > 0 && !slicing && (
        <button type="button" onClick={sliceRest} className="mt-1.5 min-h-9 rounded-full bg-card px-3 font-semibold text-fg">
          {state === "error" ? "Couldn't start. Try again" : failed.length ? "Try again" : "Slice it"}</button>
      )}
    </div>
  );
}

/** "1h 2m 3s" -> seconds (the slicer's own format). */
export function sliceSeconds(t: string): number {
  let s = 0;
  for (const [, n, u] of t.matchAll(/(\d+)\s*([dhms])/g)) s += Number(n) * ({ d: 86400, h: 3600, m: 60, s: 1 } as Record<string, number>)[u];
  return s;
}

/** One combined print against printing the plates one by one (with a plate change between them). */
export function savingText(sources: CombineSource[], overhead: number, combined: string): string {
  const changes = sources.length - 1;
  const apart = sources.reduce((t, s) => t + (s.seconds ?? 0), 0) + overhead * 60 * changes;
  const diff = apart - sliceSeconds(combined);
  const lost = `${changes} plate change${changes === 1 ? "" : "s"}`;
  if (diff >= 60) return `One print saves about ${hoursText(diff / 3600)} and ${lost}`;
  if (diff <= -60) return `One print takes ${hoursText(-diff / 3600)} longer but saves ${lost}`;
  return `About the same time, and it saves ${lost}`;
}

type Pick = { model: Model; plate: number };
const key = (p: Pick) => `${p.model.id}:${p.plate}`;

/** Combine plates: tick 2+ plates (of these models), pick the process, and the server builds "<name> – combined". */
export function CombineSheet({ models, onClose, onDone, initial, jobs = 0, onRemoveJobs }: {
  models: Model[]; onClose: () => void; onDone: (modelId: string) => void;
  /** plates to start ticked (from Up next), and the queued jobs they came from */
  initial?: { model_id: string; plate: number }[]; jobs?: number; onRemoveJobs?: () => Promise<void> | void;
}) {
  const [picked, setPicked] = useState<Pick[]>(() => (initial ?? []).flatMap((i) => {
    const model = models.find((m) => m.id === i.model_id);
    return model ? [{ model, plate: i.plate }] : [];
  }));
  const [removed, setRemoved] = useState<"" | "busy" | "done">("");
  const [processes, setProcesses] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<Record<string, string>>({});
  const [process, setProcess] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ model: Model; sources: CombineSource[] } | null>(null);
  const [overhead, setOverhead] = useState(overheadMin);
  const [chosenMode, setMode] = useState<"layers" | "object" | null>(null);

  useEffect(() => {
    api<{ process: string[] }>("/api/library/presets").then((r) => setProcesses(r.process ?? []), () => {});
  }, []);
  // each ticked plate's own process (saved setup, Claude's suggestion or the default)
  useEffect(() => {
    for (const p of picked) {
      const k = key(p);
      if (suggested[k] !== undefined) continue;
      setSuggested((s) => ({ ...s, [k]: "" }));
      getDefaults(p.model.id, p.plate).then((d) => setSuggested((s) => ({ ...s, [k]: d.process ?? "" })), () => {});
    }
  }, [picked]); // eslint-disable-line react-hooks/exhaustive-deps
  const first = picked.length ? suggested[key(picked[0])] : "";
  useEffect(() => { if (first && !process) setProcess(first); }, [first, process]);
  const differ = new Set(picked.map((p) => suggested[key(p)]).filter(Boolean)).size > 1;

  const colours = useMemo(() => {
    const seen = new Set<string>();
    for (const p of picked) {
      const info = p.model.info!;
      const pl = info.plates.find((x) => x.index === p.plate)!;
      for (const c of pl.colours.length ? pl.colours : [1]) {
        const f = info.filaments.find((x) => x.index === c);
        seen.add(`${(f?.colour ?? "#FFFFFF").toUpperCase()}|${f?.type ?? "PLA"}`);
      }
    }
    return seen.size;
  }, [picked]);
  const tooMany = colours > MAX_COLOURS;
  const oneColourEach = picked.every((p) => (p.model.info!.plates.find((x) => x.index === p.plate)?.colours.length ?? 1) <= 1);
  // one at a time saves swaps when every plate is one colour and they differ; the user can change it
  const mode = chosenMode ?? (oneColourEach && colours > 1 ? "object" : "layers");
  const swapsText = mode === "object"
    ? (colours > 1 ? `About ${colours - 1} colour swap${colours > 2 ? "s" : ""}: each plate prints whole, the tallest last` : "No colour swaps: each plate prints whole, the tallest last")
    : colours > 1 ? "Colours swap on every layer where they meet" : "No colour swaps";

  const toggle = (p: Pick) => setPicked((cur) => (cur.some((x) => key(x) === key(p)) ? cur.filter((x) => key(x) !== key(p)) : [...cur, p]));
  const { here, finished: finishedAway } = useAway();
  async function go() {
    setBusy(true); setError("");
    try {
      const r = await api<{ model: Model; sources: CombineSource[] }>("/api/library/combine", {
        method: "POST", json: { items: picked.map((p) => ({ model_id: p.model.id, plate: p.plate })), process, mode },
      });
      if (!here.current) { finishedAway(`${r.model.name} is in your library`); return; }
      setResult(r);
    } catch (e) {
      if (!here.current) { finishedAway(`Combine failed: ${(e as Error).message}`, "error"); return; }
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const setOver = (v: number) => { const n = Math.max(0, Math.min(60, v)); setOverhead(n); localStorage.setItem(OVERHEAD_KEY, String(n)); };

  return (
    <Sheet label="Combine plates" title="Combine plates" onClose={onClose}
        footer={!result && (<>
          {busy && <p className="mb-2 text-center text-xs text-muted">This can take a minute. You can leave; the model will be in your library.</p>}
          <div className="grid grid-cols-2 gap-3">
            <Button onClick={onClose}>Cancel</Button>
            <Button kind="primary" onClick={() => void go()} disabled={picked.length < 2 || tooMany || !process || busy}>{busy ? "Combining…" : "Combine"}</Button>
          </div>
        </>)}>
        {result ? (
          <div className="space-y-3 text-sm">
            <p>{`Made "${result.model.name}". Open it and Slice to see the combined print time and colour swaps.`}</p>
            <Separately modelId={result.model.id} initial={result.sources} overhead={overhead} className="text-muted" />
            <Button kind="primary" onClick={() => onDone(result.model.id)} label={`Open ${result.model.name}`} className="w-full">Open</Button>
            {onRemoveJobs && jobs > 0 && (removed === "done"
              ? <p className="text-center text-xs text-muted">Taken out of Up next. Slice the combined model and add it to Up next.</p>
              : <button type="button" disabled={removed === "busy"}
                  onClick={async () => { setRemoved("busy"); try { await onRemoveJobs(); setRemoved("done"); } catch { setRemoved(""); } }}
                  className="min-h-11 w-full rounded-[12px] bg-raised text-sm font-semibold">{`Take the ${jobs} separate jobs out of Up next`}</button>)}
          </div>
        ) : (
          <>
            <p className="text-sm text-muted">Tick the plates to print in one go. Same colours share a slot.</p>
            <ul className="mt-3 space-y-1">
              {models.flatMap((m) => (m.info?.plates ?? []).map((pl) => {
                const p = { model: m, plate: pl.index };
                const on = picked.some((x) => key(x) === key(p));
                return (
                  <li key={key(p)}>
                    <label className={`flex min-h-14 items-center gap-3 rounded-[12px] bg-raised px-3 py-2 text-sm ${on ? "ring-1 ring-accent" : ""}`}>
                      <TickBox checked={on} onChange={() => toggle(p)} label={`${m.name} · ${pl.name}`} />
                      <img src={`/api/library/models/${m.id}/plates/${pl.index}/thumbnail`} alt="" loading="lazy"
                        onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} className="h-10 w-10 shrink-0 object-contain" />
                      <span className="min-w-0 flex-1 truncate">{models.length > 1 ? `${m.name} · ${pl.name}` : pl.name}</span>
                      <span className="flex gap-1">{fileTools(m.info!, pl).map((t) => <span key={t.t} className="h-3 w-3 rounded-full border border-white/20" style={{ backgroundColor: t.color }} />)}</span>
                    </label>
                  </li>
                );
              }))}
            </ul>
            {picked.length > 0 && (tooMany || picked.length < 2) && (
              <p className={`mt-2 text-xs ${tooMany ? "text-danger" : "text-muted"}`}>
                {tooMany ? `Needs ${colours} colours; CANVAS holds ${MAX_COLOURS}` : `${colours} colour${colours === 1 ? "" : "s"} · tick one more plate`}
              </p>
            )}
            {picked.length > 1 && (
              <div className="mt-3">
                <Segmented label="Print style" value={mode} onChange={(v) => setMode(v as "layers" | "object")}
                  options={[["layers", "By layer"], ["object", "By object"]] as const} />
                {!tooMany && <p className="mt-1.5 text-xs text-muted">{`${colours} colour${colours === 1 ? "" : "s"} · ${swapsText}`}</p>}
              </div>
            )}
            {picked.length > 1 && (
              <label className="mt-3 block text-xs text-muted">Process
                <select aria-label="Process" value={process} onChange={(e) => setProcess(e.target.value)}
                  className="mt-1 min-h-11 w-full rounded-[12px] bg-raised px-3 text-sm text-text">
                  {[...new Set([process, ...processes].filter(Boolean))].map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
              </label>
            )}
            {differ && process && <div className="mt-2"><Banner kind="warn">{`Plates use different presets; using ${process}`}</Banner></div>}
            <label className="mt-3 flex items-center justify-between gap-3 text-xs text-muted">
              <span>Plate change time<span className="block text-[11px]">for the "separately" comparison</span></span>
              <span className="flex shrink-0 items-center gap-2">
                <button type="button" aria-label="Less plate change time" onClick={() => setOver(overhead - 5)} className="h-8 w-8 rounded-full bg-raised">−</button>
                <span className="num w-12 text-center text-text">{`${overhead}m`}</span>
                <button type="button" aria-label="More plate change time" onClick={() => setOver(overhead + 5)} className="h-8 w-8 rounded-full bg-raised">+</button>
              </span>
            </label>
            {error && <div className="mt-3"><Banner kind="error" role="alert">{error}</Banner></div>}
          </>
        )}
    </Sheet>
  );
}
