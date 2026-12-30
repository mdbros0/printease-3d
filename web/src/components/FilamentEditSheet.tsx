import { useEffect, useRef, useState } from "react";
import { Minus, Plus } from "lucide-react";
import {
  createFilamentCopy, deleteFilamentCopy, getCalibrationLog, getFilamentEdit, renameFilamentCopy, resetFilamentCopy, updateFilamentCopy,
  type CalibrationEntry, type FilamentEdit, type FilamentField,
} from "../library";
import { Banner, Button, ICON_SM, SectionHeading, Sheet } from "./ui";

const input = "h-11 min-w-0 flex-1 rounded-[12px] bg-raised px-3 text-sm text-fg";
const round = "grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised text-fg disabled:opacity-35";
const GROUPS: [string, string[]][] = [
  ["Nozzle", ["nozzle", "nozzle_first"]],
  ["Bed", ["bed_textured", "bed_textured_first", "bed_smooth", "bed_smooth_first"]],
  ["Calibration", ["flow", "pa", "max_flow"]],
  ["Retraction", ["retract_len", "retract_speed"]],
  ["Part cooling fan", ["fan_min", "fan_max"]],
];
type Vals = Record<string, number | null>;

const decimals = (step: number) => (step < 1 ? (String(step).split(".")[1] ?? "").length : 0);
const show = (f: FilamentField, v: number | null) => (v === null ? "Printer default" : `${v.toFixed(decimals(f.step))}${f.unit ? ` ${f.unit}` : ""}`);
const clamp = (f: FilamentField, v: number) => Math.min(f.max, Math.max(f.min, Number(v.toFixed(decimals(f.step)))));

/** Edit a filament's few safe settings. Saves as your own copy; stock OrcaSlicer profiles are never changed. */
export function FilamentEditSheet({ name, onClose, onChanged }: {
  name: string | null; onClose: () => void; onChanged: (picked: string | null) => void;
}) {
  const [data, setData] = useState<FilamentEdit | null>(null);
  const [vals, setVals] = useState<Vals>({});
  const [copyName, setCopyName] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [note, setNote] = useState("");
  const [log, setLog] = useState<CalibrationEntry[]>([]);

  // only the newest request may fill the list: an older answer arriving late (after a save or rename) is dropped
  const logSeq = useRef(0);
  const loadLog = (n: string) => {
    const seq = ++logSeq.current;
    return getCalibrationLog(n).then((l) => { if (seq === logSeq.current) setLog(Array.isArray(l) ? l : []); },
      () => { if (seq === logSeq.current) setLog([]); });
  };
  const load = (d: FilamentEdit) => { setData(d); setVals(d.values); setNote(""); if (d.user) void loadLog(d.name); };
  useEffect(() => {
    setData(null); setError(""); setRenaming(null); setConfirmDelete(false); setLog([]);
    if (!name) return;
    getFilamentEdit(name).then((d) => { load(d); setCopyName(d.user ? d.name : d.copy_name); }, (e: Error) => setError(e.message));
  }, [name]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!name) return null;

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const changed = data ? data.fields.filter((f) => vals[f.id] !== data.values[f.id]) : [];
  const payload = () => Object.fromEntries(changed.filter((f) => vals[f.id] !== null).map((f) => [f.id, vals[f.id] as number]));
  const hot = data?.fields.filter((f) => f.warn !== null && (vals[f.id] ?? 0) > (f.warn as number)) ?? [];
  const differs = data?.stock_values && data.fields.some((f) => data.values[f.id] !== data.stock_values![f.id]);

  const save = () => run(async () => {
    if (!data) return;
    if (data.user) {
      load(await updateFilamentCopy(data.name, payload(), note.trim()));
      onChanged(null);
    } else {
      const d = await createFilamentCopy(data.name, copyName.trim(), payload(), note.trim());
      onChanged(d.name); onClose();
    }
  });
  const step = (f: FilamentField, dir: 1 | -1) => setVals((v) => ({
    ...v, [f.id]: v[f.id] === null ? clamp(f, data!.stock_values?.[f.id] ?? (f.min + f.max) / 2) : clamp(f, (v[f.id] as number) + dir * f.step),
  }));

  return (
    <Sheet side label="Edit filament" title="Edit filament" sub={name.replace(/\uFFFD/g, "–")} onClose={onClose} footer={(
      <Button kind="primary" className="w-full" onClick={() => void save()} disabled={busy || !data || (data.user ? changed.length === 0 : !copyName.trim())}>
        {data?.user ? "Save" : "Save copy"}
      </Button>
    )}>
        <div className="space-y-3">
          {error && <Banner kind="error" role="alert">{error}</Banner>}
          {!data && !error && <div className="skeleton h-24 rounded-[16px]" aria-busy="true" />}
          {data && (
            <>
              {data.user ? (
                <p className="text-xs text-muted">{`Your copy of ${data.stock}. Stock profiles are never changed.`}</p>
              ) : (
                <div className="space-y-1">
                  <p className="text-xs text-muted">Saved as your own copy; the stock profile stays as it is.</p>
                  <input aria-label="Copy name" value={copyName} onChange={(e) => setCopyName(e.target.value)} className={`${input} w-full`} />
                </div>
              )}
              {hot.length > 0 && <Banner kind="warn" role="status">{`High nozzle temperature (${hot.map((f) => show(f, vals[f.id])).join(", ")}). Check the filament and nozzle can take it.`}</Banner>}
              {GROUPS.map(([title, ids]) => (
                <section key={title} aria-label={title} className="space-y-1 rounded-[16px] bg-raised px-4 py-2">
                  <SectionHeading className="pt-1">{title}</SectionHeading>
                  {ids.map((id) => data.fields.find((f) => f.id === id)).filter((f): f is FilamentField => !!f).map((f) => (
                    <div key={f.id} className="flex min-h-12 items-center justify-between gap-3">
                      <span className="min-w-0 text-sm">{f.label}{vals[f.id] !== data.values[f.id] && <span aria-label="changed" className="ml-2 inline-block h-2 w-2 rounded-full bg-accent" />}</span>
                      <div className="flex items-center gap-2">
                        <button type="button" aria-label={`Decrease ${f.label}`} className={round} disabled={vals[f.id] === null || (vals[f.id] as number) <= f.min} onClick={() => step(f, -1)}><Minus {...ICON_SM} /></button>
                        <span className="num min-w-20 text-center text-sm font-semibold">{show(f, vals[f.id] ?? null)}</span>
                        <button type="button" aria-label={`Increase ${f.label}`} className={round} disabled={vals[f.id] !== null && (vals[f.id] as number) >= f.max} onClick={() => step(f, 1)}><Plus {...ICON_SM} /></button>
                      </div>
                    </div>
                  ))}
                  {title === "Calibration" && (
                    <input aria-label="Calibration note (optional)" placeholder="Note, e.g. flow test" value={note} maxLength={200}
                      onChange={(e) => setNote(e.target.value)} className={`${input} my-1 w-full !bg-card`} />
                  )}
                </section>
              ))}
              {log.length > 0 && (
                <details className="rounded-[16px] bg-raised px-4 py-2">
                  <summary className="min-h-11 cursor-pointer pt-2.5 text-sm font-semibold">Calibration history</summary>
                  <ul className="space-y-1 pb-2 text-sm">
                    {log.map((e) => {
                      const f = data.fields.find((x) => x.id === e.key);
                      return (
                        <li key={e.id} className="flex justify-between gap-3">
                          <span>{`${f?.label ?? e.key} ${e.value}${f?.unit ? ` ${f.unit}` : ""}${e.note ? ` · ${e.note}` : ""}`}</span>
                          <span className="num shrink-0 text-muted">{e.on_date}</span>
                        </li>
                      );
                    })}
                  </ul>
                </details>
              )}
              {data.user && (
                <div className="space-y-2 rounded-[16px] bg-raised p-3">
                  {renaming !== null ? (
                    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { const d = await renameFilamentCopy(data.name, renaming.trim()); load(d); onChanged(d.name); setRenaming(null); }); }}>
                      <input aria-label="New name" autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)} className={input} />
                      <Button kind="primary" onClick={() => void run(async () => { const d = await renameFilamentCopy(data.name, renaming.trim()); load(d); onChanged(d.name); setRenaming(null); })} disabled={!renaming.trim() || busy}>Rename</Button>
                      <Button onClick={() => setRenaming(null)}>Cancel</Button>
                    </form>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      <Button onClick={() => setRenaming(data.name)}>Rename</Button>
                      <Button onClick={() => void run(async () => { load(await resetFilamentCopy(data.name)); onChanged(null); })} disabled={busy || !differs}>Reset to stock</Button>
                      {confirmDelete
                        ? <Button kind="danger" onClick={() => void run(async () => { await deleteFilamentCopy(data.name); onChanged(""); onClose(); })} disabled={busy}>Delete for good</Button>
                        : <Button onClick={() => setConfirmDelete(true)}>Delete</Button>}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
    </Sheet>
  );
}
