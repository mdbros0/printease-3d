import { useEffect, useState } from "react";
import { DesignerNotes } from "../components/DesignerNotes";
import { api } from "../api";
import { useAway } from "../away";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { PartsList } from "../components/PartsList";
import { CircleCheck, Combine, CircleX, Clock, Hourglass, Loader, Trash2, Weight } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { BackLayer } from "../backClose";
import { BackButton, Banner, Button, ICON_SM, Meta, SectionHeading } from "../components/ui";
import { printTime, seenAt } from "../format";
import { fileTools } from "../colourPlan";
import type { Model, SliceRow } from "../library";
import type { PrinterState } from "../types";
import { useDesktop } from "../useDesktop";
import { visibleInterval } from "../visibleInterval";
import { SliceResult } from "./SliceResult";
import { PrintSetup } from "./PrintSetup";
import { AddToProject } from "./Projects";
import { SliceCompare } from "../components/SliceCompare";
import { CombineSheet } from "../components/CombineSheet";

type Detail = Model & { slices: SliceRow[]; combined?: boolean;
  /** The last "Combine again" of this model, also when it was started before leaving the page. */
  rebuild?: { busy: boolean; model_id: string | null; error: string | null } | null };

const dot = "h-3 w-3 rounded-full border border-white/20";

const SLICE_STATUS: Record<string, [LucideIcon, string]> = {
  done: [CircleCheck, "text-accent"], failed: [CircleX, "text-danger"], cancelled: [CircleX, "text-muted"],
  running: [Loader, "text-accent"], queued: [Hourglass, "text-muted"],
};

/** The newest finished slice of each plate (the list comes newest first). */
function latestIds(slices: SliceRow[]): Set<string> {
  const byPlate = new Map<number, string>();
  for (const s of slices) if (s.status === "done" && !byPlate.has(s.plate)) byPlate.set(s.plate, s.id);
  return new Set(byPlate.values());
}

export function ModelPage({ together, onTogether, modelId, status, onBack, onDeleted, initialPlate, onOpenModel }: {
  together?: { id: string; name: string }[]; onTogether?: () => void; onOpenModel?: (id: string) => void;
  modelId: string; status: PrinterState | null; onBack: () => void; onDeleted?: () => void; initialPlate?: number;
}) {
  const [model, setModel] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [askDelete, setAskDelete] = useState<{ slice: SliceRow | null } | null>(null);
  const [deleteError, setDeleteError] = useState("");

  async function doDelete() {
    const target = askDelete;
    setAskDelete(null); setDeleteError("");
    if (!target || !model) return;
    try {
      if (target.slice) {
        await api(`/api/slices/${encodeURIComponent(target.slice.id)}`, { method: "DELETE" });
        setModel((m) => (m ? { ...m, slices: m.slices.filter((s) => s.id !== target.slice!.id) } : m));
      } else {
        await api(`/api/library/models/${encodeURIComponent(model.id)}`, { method: "DELETE" });
        (onDeleted ?? onBack)();
      }
    } catch (e) {
      setDeleteError((e as Error).message);
    }
  }
  const [clearing, setClearing] = useState(false);
  // failed slices hold no G-code, so they go without asking; one at a time, keeping any that refuse
  async function clearFailed() {
    if (!model) return;
    setClearing(true); setDeleteError("");
    const gone: string[] = [];
    for (const s of model.slices.filter((x) => x.status === "failed")) {
      try { await api(`/api/slices/${encodeURIComponent(s.id)}`, { method: "DELETE" }); gone.push(s.id); }
      catch (e) { setDeleteError((e as Error).message); }
    }
    setModel((m) => (m ? { ...m, slices: m.slices.filter((s) => !gone.includes(s.id)) } : m));
    setClearing(false);
  }
  const [plate, setPlate] = useState(1);
  const [combining, setCombining] = useState(false);
  const [again, setAgain] = useState({ busy: false, error: "" });
  async function combineAgain() {
    setAgain({ busy: true, error: "" });
    try {
      const r = await api<{ model: Model }>(`/api/library/models/${encodeURIComponent(modelId)}/combined/again`, { method: "POST" });
      if (!here.current) { finishedAway(`${r.model.name} is in your library`); return; }
      setAgain({ busy: false, error: "" });
      onOpenModel?.(r.model.id);
    } catch (e) {
      if (!here.current) { finishedAway(`Combine again failed: ${(e as Error).message}`, "error"); return; }
      // the phone may only have lost the connection: the laptop knows whether it is still at it
      const now = await api<Detail>(`/api/library/models/${encodeURIComponent(modelId)}`).catch(() => null);
      if (now?.rebuild) setModel((m) => (m ? { ...m, rebuild: now.rebuild } : m));
      setAgain({ busy: false, error: now?.rebuild?.busy || now?.rebuild?.model_id ? "" : (e as Error).message });
    }
  }
  const { here, finished: finishedAway } = useAway();
  const [opened, setOpened] = useState<SliceRow | null>(null);
  const [picking, setPicking] = useState<string[] | null>(null);
  const pick = (s: SliceRow) => setPicking((p) => (p ? (p.includes(s.id) ? p.filter((x) => x !== s.id) : [...p, s.id].slice(-2)) : p));
  const desktop = useDesktop();

  useEffect(() => {
    let live = true;
    setModel(null); setError(""); setOpened(null);
    api<Detail>(`/api/library/models/${encodeURIComponent(modelId)}`).then((m) => {
      if (!live) return;
      setModel(m);
      setPlate(m.info?.plates.find((p) => p.index === initialPlate)?.index ?? m.info?.plates[0]?.index ?? 1);
    }, (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [modelId]); // eslint-disable-line react-hooks/exhaustive-deps -- initialPlate only matters on first load

  // still being read, or combined again since before this page opened: look until that is over
  const reading = model?.status === "reading", rebuilding = !!model?.rebuild?.busy;
  useEffect(() => {
    if (!reading && !rebuilding) return;
    let live = true;
    const stop = visibleInterval(() => {
      api<Detail>(`/api/library/models/${encodeURIComponent(modelId)}`).then((m) => {
        if (!live) return;
        if (reading) {
          if (m.status === "reading") return;
          setModel(m);
          setPlate(m.info?.plates.find((p) => p.index === initialPlate)?.index ?? m.info?.plates[0]?.index ?? 1);
        } else if (!m.rebuild?.busy) {
          setModel((cur) => (cur ? { ...cur, rebuild: m.rebuild } : cur));
          window.dispatchEvent(new Event("printhub:refresh"));
        }
      }, () => {});
    }, 2000);
    return () => { live = false; stop(); };
  }, [reading, rebuilding, modelId]); // eslint-disable-line react-hooks/exhaustive-deps

  // the slice just viewed may be new or have finished meanwhile; if the reload fails the old list stays
  const closeSlice = () => {
    setOpened(null);
    api<Detail>(`/api/library/models/${encodeURIComponent(modelId)}`).then(
      (m) => setModel((cur) => (cur?.id === m.id ? { ...cur, slices: m.slices } : cur)), () => {});
  };

  const back = <BackButton onClick={onBack} className="mb-2" />;
  if (error) return <section aria-label="Model details" className="pb-6">{back}<Banner kind="error" role="alert">{error}</Banner></section>;
  if (!model) return <section aria-label="Model details" className="pb-6">{back}<p className="text-sm text-muted">Loading…</p></section>;

  const heading = <h2 className="text-base font-bold [overflow-wrap:anywhere]">{model.name}</h2>;
  const info = model.info;
  if (model.status !== "ready" || !info) {
    return (
      <section aria-label="Model details" className="pb-6">
        {back}{heading}
        <p className="mt-2 text-sm text-muted">{model.status === "reading" ? "Reading…" : model.error || "Could not read this file"}</p>
      </section>
    );
  }
  if (opened) {
    return (
      <section aria-label="Model details" className="pb-6">
        <BackLayer onClose={closeSlice} />
        <SliceResult sliceId={opened.id} model={model} status={status}
          onBack={closeSlice} onEditSettings={closeSlice} />
      </section>
    );
  }

  const cur = info.plates.find((p) => p.index === plate) ?? info.plates[0];
  const latest = latestIds(model.slices);
  const tools = fileTools(info, cur);
  const removed = [...new Set(Object.values(info.object_settings ?? {}).flat())];
  // OrcaSlicer's keys in plain words; skin/skeleton density only matter for one rare infill pattern
  const plainNames = (keys: string[]) => [...new Set(keys.filter((k) => !/^(skin|skeleton)_infill/.test(k))
    .map((k) => ({ sparse_infill_density: "infill", wall_loops: "walls" }[k] ?? k.replace(/_/g, " "))))].join(", ");
  const layer = info.designer?.layer_height;
  const d = info.designer ?? {};
  const facts: [string, string][] = [];
  if (d.wall_loops) facts.push(["Walls", d.wall_loops]);
  if (d.sparse_infill_density) facts.push(["Infill", d.sparse_infill_density]);
  if (d.sparse_infill_pattern) facts.push(["Pattern", d.sparse_infill_pattern.replace(/_/g, " ")]);
  if (d.enable_support) facts.push(["Supports", d.enable_support === "1" ? "yes" : "no"]);
  const warnings: string[] = [];
  if (cur.colours.length > 4) warnings.push(`This plate uses ${cur.colours.length} colours; CANVAS has 4.`);
  for (const n of cur.missing_colours) warnings.push(`Colour ${n} has no filament in the file; it prints with the slot you pick.`);
  if (!info.colours_known) warnings.push("This file doesn't say its colours; pick a slot for it.");

  return (
    <section aria-label="Model details" className="pb-6">
      {back}
      {heading}
      <div className={`mt-3 gap-6 ${desktop ? "grid grid-cols-2 items-start" : "space-y-4"}`}>
        <div className="space-y-3">
          <div role="group" aria-label="Plates" className="-mx-1 flex gap-2 no-scrollbar overflow-x-auto p-1">
            {info.plates.map((p) => (
              <button key={p.index} aria-label={p.name} aria-pressed={p.index === cur.index} onClick={() => setPlate(p.index)}
                className={`flex w-24 shrink-0 flex-col items-center gap-1 rounded-[12px] bg-raised p-2 text-xs ${p.index === cur.index ? "ring-1 ring-accent" : ""}`}>
                <img src={`/api/library/models/${model.id}/plates/${p.index}/thumbnail`} alt="" loading="lazy"
                  onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} className="h-16 w-16 object-contain" />
                <span className="w-full truncate font-semibold">{p.name}</span>
                <span className="flex gap-1">
                  {fileTools(info, p).map((t) => <span key={t.t} data-testid="colour-dot" className={dot} style={{ backgroundColor: t.color }} />)}
                </span>
              </button>
            ))}
          </div>
          {info.plates.length > 1 && (
            <Button className="w-full" onClick={() => setCombining(true)}><Combine {...ICON_SM} />Combine plates</Button>
          )}
          {model.combined && (
            <div>
              <Button className="w-full" disabled={again.busy || rebuilding} onClick={() => void combineAgain()}><Combine {...ICON_SM} />{again.busy || rebuilding ? "Combining…" : "Combine again"}</Button>
              <p className="mt-1 text-center text-xs text-muted">{again.busy || rebuilding ? "This can take a minute. You can leave this page." : "Makes a new copy from the original plates. This one stays."}</p>
              {!again.busy && model.rebuild?.model_id && (
                <Button className="mt-2 w-full" onClick={() => onOpenModel?.(model.rebuild!.model_id!)}>Open the new copy</Button>
              )}
              {!again.busy && (again.error || model.rebuild?.error) && (
                <div className="mt-2"><Banner kind="error" role="alert">{again.error || model.rebuild!.error}</Banner></div>
              )}
            </div>
          )}
          <DesignerNotes modelId={model.id} />
          {combining && <CombineSheet models={[model]} onClose={() => setCombining(false)}
            onDone={(id) => { setCombining(false); onOpenModel?.(id); }} />}
          {(cur.objects.length > 0 || layer || removed.length > 0) && (
            <div aria-label="From the designer" className="rounded-[16px] bg-raised p-3 text-xs">
              <SectionHeading className="mb-2">From the designer</SectionHeading>
              {cur.objects.length > 0 && <PartsList names={cur.objects} />}
              {facts.length > 0 && (
                <dl className="num mb-2 grid grid-cols-2 gap-x-3 gap-y-1">
                  {facts.map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-muted">{k}</dt><dd className="font-medium">{v}</dd></div>)}
                </dl>
              )}
              {layer && <p className="text-muted">{`Designer used ${layer} mm`}</p>}
              {removed.length > 0 && (
                <>
                  <p className="mt-1 text-muted">{`Set on single parts or areas, not carried over: ${plainNames(removed)}`}</p>
                  <p className="mt-1 text-faint">The whole-model settings still apply (Print setup, Use designer's settings).</p>
                </>
              )}
            </div>
          )}
          {warnings.map((w) => <Banner key={w} kind="warn">{w}</Banner>)}
          <AddToProject modelId={model.id} plate={cur.index} plateName={cur.name} />
          {model.slices.length > 0 && (
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <SectionHeading>{picking ? "Pick two slices to compare" : "Past slices"}</SectionHeading>
                <span className="flex items-center">
                  {!picking && model.slices.some((s) => s.status === "failed") && (
                    <button onClick={clearFailed} disabled={clearing} className="min-h-11 rounded-[12px] px-3 text-sm font-semibold text-danger disabled:opacity-40">
                      {`Clear failed (${model.slices.filter((s) => s.status === "failed").length})`}</button>
                  )}
                  {model.slices.filter((s) => s.status === "done").length >= 2 && (
                    <button onClick={() => setPicking(picking ? null : [])} className="min-h-11 rounded-[12px] px-3 text-sm font-semibold text-accent">
                      {picking ? "Cancel" : "Compare"}</button>
                  )}
                </span>
              </div>
              <ul className="space-y-1.5">
                {model.slices.map((s) => {
                  const st = s.stats ?? {};
                  const [StatusIcon, tone] = SLICE_STATUS[s.status] ?? [Clock, "text-muted"];
                  const picked = picking?.includes(s.id) ?? false;
                  return (
                    <li key={s.id} className="flex gap-1.5">
                      <button onClick={() => (picking ? pick(s) : setOpened(s))} disabled={!!picking && s.status !== "done"}
                        aria-pressed={picking ? picked : undefined}
                        className={`num flex min-h-14 min-w-0 flex-1 flex-col justify-center gap-0.5 rounded-[16px] bg-raised px-4 py-2 text-left text-sm disabled:opacity-40 ${picked ? "ring-2 ring-accent" : ""}`}>
                        <span className="flex items-center gap-2">
                          <span className="whitespace-nowrap font-semibold">{`Plate ${s.plate}`}</span>
                          {latest.has(s.id) && <span className="rounded-full bg-accent/15 px-2 py-0.5 text-xs font-semibold text-accent">Latest</span>}
                          <span className="ml-auto whitespace-nowrap text-xs text-muted">{seenAt(s.created)}</span>
                        </span>
                        <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">
                          <Meta icon={StatusIcon} label="Status" className={tone}>{s.status}</Meta>
                          {st.estimated_time ? <Meta icon={Clock} label="Print time">{printTime(st.estimated_time)}</Meta> : null}
                          {st.filament_g != null ? <Meta icon={Weight} label="Filament">{`${Math.round(Number(st.filament_g) * 10) / 10} g`}</Meta> : null}
                        </span>
                      </button>
                      <button aria-label={`Delete slice of plate ${s.plate}`} disabled={s.status === "running" || s.status === "queued"}
                        onClick={() => setAskDelete({ slice: s })}
                        className="grid w-14 shrink-0 place-items-center rounded-[16px] bg-raised text-danger disabled:opacity-40"><Trash2 {...ICON_SM} aria-hidden /></button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
        <div className={desktop ? "col-span-2" : ""}>
          <PrintSetup key={`${model.id}-${cur.index}`} model={model} plate={cur.index} status={status} together={together} onTogether={onTogether}
          onSliced={setOpened} onOpenModel={onOpenModel} />
        </div>
      </div>
      {deleteError && <div className="mt-3"><Banner kind="error" role="alert">{deleteError}</Banner></div>}
      {picking?.length === 2 && (() => {
        const [x, y] = picking.map((id) => model.slices.find((s) => s.id === id));
        return x && y ? <SliceCompare a={x} b={y} onClose={() => setPicking(null)} /> : null;
      })()}
      <button onClick={() => setAskDelete({ slice: null })}
        className="mt-4 min-h-11 w-full rounded-[12px] bg-raised text-sm font-semibold text-danger">Delete this model</button>
      {askDelete && (
        <ConfirmSheet danger title={askDelete.slice ? "Delete this slice?" : `Delete ${model.name}?`}
          message={askDelete.slice
            ? "Its G-code and preview are removed from the PC. Print history keeps its record."
            : "The model, its plate previews and all its slices are removed from the PC. This can't be undone."}
          confirmLabel="Yes, delete" onCancel={() => setAskDelete(null)} onConfirm={doDelete} />
      )}
    </section>
  );
}
