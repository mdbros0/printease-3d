import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight, Minus, Move3d, Plus, Trash2 } from "lucide-react";
import { Banner, Button, FIELD, ICON_SM, Sheet } from "../components/ui";
import { copyGroups, MAX_COPIES } from "./copies";
import { meshOf, type PartInfo, type PartsFile } from "./parts";
import type { PartEdit } from "./PlateView";
import { worldBounds } from "./transform";

/** Copy counts: `own` is how many parts the plate itself has per object (the stepper never goes below it). */
export interface CopiesControl {
  own: Record<string, number>; busy?: boolean; note?: string;
  onCount: (oid: string, n: number) => void; onReset?: () => void;
  /** Other models on this plate (ids start with +): the add button, remove, and the filament choice when the plate has several. */
  addModel?: () => void; removeModel?: (oid: string) => void;
  filaments?: { t: number; color: string }[]; colourOf?: (oid: string) => number; onColour?: (oid: string, t: number) => void;
}

/** Bottom sheet (side panel on desktop) listing every part with its include checkbox, size and a Pose button.
 *  With `copies`, parts of one object are grouped ("Ring ×6") with a copy-count stepper. */
export function PartsSheet({ open, file, edits, onChange, onEdit, onArrange, arranging, onClose, copies, split }: {
  open: boolean; file: PartsFile; edits: Record<string, PartEdit>; onChange: (next: Record<string, PartEdit>) => void;
  onEdit: (id: string) => void; onArrange: () => void; arranging?: boolean; onClose: () => void; copies?: CopiesControl;
  split?: { run: () => void; busy: boolean; error: string };
}) {
  const [shown, setShown] = useState<Set<string>>(new Set());
  if (!open) return null;
  const count = file.parts.filter((p) => edits[p.id].include).length;
  const setAll = (include: boolean) => onChange(Object.fromEntries(file.parts.map((p) => [p.id, { ...edits[p.id], include }])));
  const toggle = (id: string) => onChange({ ...edits, [id]: { ...edits[id], include: !edits[id].include } });
  const dims = (id: string) => {
    const p = file.parts.find((x) => x.id === id)!;
    const mesh = meshOf(file, p);
    if (!mesh.length) return [p.bbox[3] - p.bbox[0], p.bbox[4] - p.bbox[1], p.bbox[5] - p.bbox[2]];
    const b = worldBounds(mesh, edits[id].transform);
    return [0, 1, 2].map((k) => b.max[k] - b.min[k]);
  };
  const size = (id: string) => `${dims(id).map((v) => (Math.round(v * 10) / 10).toFixed(1)).join(" × ")} mm`;
  const groups = copyGroups(file);
  const busy = !!copies?.busy || !!arranging || !!split?.busy;
  const extra = copies ? groups.some((g) => g.parts.length > (copies.own[g.oid] ?? 1)) : false;

  const steps = !!copies;
  /** One grid for every row: lead slot (checkbox, chevron or spacer) | name and size | stepper column | action column. */
  const shell = (key: string, lead: ReactNode, title: string, sub: string, mid: ReactNode, action: ReactNode, nested = false) => (
    <div key={key} className={`grid min-h-16 items-center gap-x-1.5 rounded-[16px] bg-raised/50 px-2 ${steps ? "grid-cols-[32px_minmax(0,1fr)_112px_44px]" : "grid-cols-[32px_minmax(0,1fr)_44px]"} ${nested ? "ml-4" : ""}`}>
      <span className="grid h-11 place-items-center">{lead}</span>
      <span className="min-w-0 px-1">
        <span className="line-clamp-3 py-1 [overflow-wrap:anywhere] text-sm leading-snug font-semibold" title={title}>{title}</span>
        <span className="num block truncate text-xs text-muted">{sub}</span>
      </span>
      {steps && <span className="flex justify-center">{mid}</span>}
      <span className="grid h-11 place-items-center">{action}</span>
    </div>
  );
  const check = (p: PartInfo, label: string) => (
    <input type="checkbox" aria-label={label} checked={edits[p.id].include} onChange={() => toggle(p.id)} className="h-6 w-6 accent-[var(--color-accent)]" />
  );
  const poseBtn = (p: PartInfo) => (
    <button type="button" aria-label="Pose" title="Pose" onClick={() => onEdit(p.id)} className={iconBtn}><Move3d {...ICON_SM} /></button>
  );
  const row = (p: PartInfo, label: string, nested = false) => (
    <li key={p.id}>{shell(p.id, check(p, label), label, size(p.id), null, poseBtn(p), nested)}</li>
  );

  const iconBtn = "grid h-11 w-11 place-items-center rounded-full bg-raised active:bg-white/10 disabled:opacity-40";
  const stepper = (oid: string, name: string, n: number) => {
    const min = copies!.own[oid] ?? 1;
    return (
      <span className="flex items-center" role="group" aria-label={`${name} copies`}>
        <button type="button" aria-label={`Fewer ${name}`} disabled={busy || n <= min} onClick={() => copies!.onCount(oid, n - 1)} className={iconBtn}><Minus {...ICON_SM} /></button>
        <span aria-live="polite" className="num w-6 text-center text-sm font-semibold">{n}</span>
        <button type="button" aria-label={`More ${name}`} disabled={busy || n >= MAX_COPIES} onClick={() => copies!.onCount(oid, n + 1)} className={iconBtn}><Plus {...ICON_SM} /></button>
      </span>
    );
  };

  return (
    <Sheet side label="Parts" title={`Parts · ${count} of ${file.parts.length} will print`} onClose={onClose}
      pinned={(<>
        <div className="flex gap-2">
          <Button onClick={() => setAll(true)}>All</Button>
          <Button onClick={() => setAll(false)}>None</Button>
          <Button className="ml-auto" onClick={onArrange} disabled={busy}>{busy && !split?.busy ? "Arranging…" : "Auto-arrange"}</Button>
        </div>
        {count === 0 && <Banner kind="warn">Pick at least one part to print</Banner>}
        {copies?.note && <Banner kind="warn">{copies.note}</Banner>}
      </>)}
      footer={<Button kind="primary" className="w-full" onClick={onClose}>Done</Button>}>
        <ul className="space-y-2">
          {groups.map((g) => {
            const first = g.parts[0];
            const label0 = first.name || `Part ${file.parts.indexOf(first) + 1}`;
            if (!copies) return g.parts.map((p) => row(p, p.name || `Part ${file.parts.indexOf(p) + 1}`));
            const added = g.oid.startsWith("+");
            if (g.parts.length === 1 && !added) {
              return <li key={first.id}>{shell(first.id, check(first, label0), label0, size(first.id), stepper(g.oid, label0, 1), poseBtn(first))}</li>;
            }
            const on = g.parts.filter((p) => edits[p.id].include).length;
            const open = shown.has(g.oid);
            return (
              <li key={g.oid} className="space-y-2">
                {shell(g.oid,
                  <button type="button" aria-label={`${open ? "Hide" : "Show"} each ${label0}`} aria-expanded={open}
                    onClick={() => setShown(new Set(open ? [...shown].filter((x) => x !== g.oid) : [...shown, g.oid]))}
                    disabled={g.parts.length < 2} className="grid h-11 w-8 place-items-center disabled:opacity-0">{open ? <ChevronDown {...ICON_SM} /> : <ChevronRight {...ICON_SM} />}</button>,
                  g.parts.length > 1 ? `${label0} ×${g.parts.length}` : label0,
                  g.parts.length > 1 ? `${size(first.id)} · ${on} of ${g.parts.length} printing` : `${size(first.id)}${added ? " · added model" : ""}`,
                  stepper(g.oid, label0, g.parts.length),
                  added ? <button type="button" aria-label={`Remove ${label0}`} title="Remove" disabled={busy} onClick={() => copies.removeModel?.(g.oid)} className={`${iconBtn} text-danger`}><Trash2 {...ICON_SM} /></button> : null)}
                {added && copies.filaments && copies.filaments.length > 1 && (
                  <label className="ml-10 flex items-center gap-2 text-xs text-muted">Filament
                    <select aria-label={`${label0} filament`} value={copies.colourOf?.(g.oid) ?? 1} disabled={busy}
                      onChange={(e) => copies.onColour?.(g.oid, Number(e.target.value))} className={`${FIELD} min-w-0 flex-1`}>
                      {copies.filaments.map((f) => <option key={f.t} value={f.t}>{`Colour ${f.t}`}</option>)}
                    </select>
                  </label>
                )}
                {open && <ul className="space-y-2">{g.parts.map((p, i) => row(p, `${label0} ${i + 1}`, true))}</ul>}
              </li>
            );
          })}
          {copies?.addModel && (
            <li><Button onClick={copies.addModel} disabled={busy} className="w-full">Add model to this plate</Button></li>
          )}
          {split && (
            <li className="space-y-2">
              <Button onClick={split.run} disabled={busy} className="w-full">{split.busy ? "Splitting…" : "Split into parts"}</Button>
              {split.error
                ? <Banner kind="error" role="alert">{split.error}</Banner>
                : <p className="px-1 text-xs text-muted">Makes a new model with each loose piece as its own part. This one stays as it is.</p>}
            </li>
          )}
          {copies?.onReset && extra && (
            <li><Button onClick={copies.onReset} disabled={busy} className="w-full">Reset copies</Button></li>
          )}
        </ul>
    </Sheet>
  );
}
