import { useBackClose } from "../backClose";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ChevronRight, Eye, EyeOff, LayoutGrid, SlidersHorizontal, X } from "lucide-react";
import { Button, ICON, ICON_SM, Toggle } from "../components/ui";
import { copyGroups, objectOf } from "./copies";
import { meshOf, type Marks, type PartInfo, type PartsFile } from "./parts";
import type { SettingsControl } from "./PartsSheet";
import { PlateView, type PartEdit } from "./PlateView";
import { BED, compose, decompose, faceDown, fitScale, offBed, recentre, worldBounds, type Box, type Pose } from "./transform";

type Edits = Record<string, PartEdit>;
type Tab = "Scale" | "Rotate" | "Mirror" | "Move" | "Face";
const TABS: Tab[] = ["Scale", "Rotate", "Mirror", "Move", "Face"];
const STEPS = [1, 5, 10];
const PRESETS = [50, 75, 100, 125, 150];
const AXES = ["X", "Y", "Z"] as const;
const chip = "min-h-11 min-w-11 rounded-[12px] px-3 text-sm font-semibold";

const size = (b: Box) => [0, 1, 2].map((k) => b.max[k] - b.min[k]);
const fmt = (v: number) => (Math.round(v * 10) / 10).toFixed(1);

/** A number field that keeps what is being typed and commits every valid value as it changes. */
function NumField({ label, value, onCommit, unit }: { label: string; value: number; onCommit: (v: number) => void; unit?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <label className="flex min-w-0 flex-1 items-center gap-1 rounded-[12px] bg-raised px-2 text-sm">
      <span className="text-muted">{label.split(" ")[0]}</span>
      <input aria-label={label} type="number" inputMode="decimal" value={draft ?? String(Math.round(value * 10) / 10)}
        onChange={(e) => { setDraft(e.target.value); const v = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(v)) onCommit(v); }}
        onBlur={() => setDraft(null)} className="num h-11 min-w-0 flex-1 bg-transparent text-right text-fg" />
      {unit && <span className="text-xs text-muted">{unit}</span>}
    </label>
  );
}

/** Fullscreen 3D editor for one plate's parts (spec 5.2). Edits are controlled by the parent; positions are G-code-frame mm. */
export function Editor({ file, edits, onChange, partId, onClose, onArrange, arranging, filamentColours = {}, marks, settings }: {
  file: PartsFile; edits: Edits; onChange: (next: Edits) => void; partId: string; onClose: () => void;
  onArrange: () => void; arranging?: boolean; filamentColours?: Record<number, string>; marks?: Marks | null;
  /** Settings of single parts: tapping the picked part again opens them. */
  settings?: SettingsControl;
}) {
  useBackClose(onClose);
  const [sel, setSel] = useState(file.parts.some((p) => p.id === partId) ? partId : file.parts[0]?.id);
  const [tab, setTab] = useState<Tab>("Move");
  const [step, setStep] = useState(5);
  const [lock, setLock] = useState(true);
  const [ghosts, setGhosts] = useState(false);

  const meshes = useMemo(() => new Map(file.parts.map((p) => [p.id, meshOf(file, p)])), [file]);
  const labels = useMemo(() => {   // copies of one part are numbered: "Ring 1", "Ring 2"
    const out = new Map<string, string>();
    for (const g of copyGroups(file)) g.parts.forEach((p, i) => out.set(p.id, g.parts.length > 1 ? `${g.name} ${i + 1}` : p.name || `Part ${file.parts.indexOf(p) + 1}`));
    return out;
  }, [file]);
  const part = file.parts.find((p) => p.id === sel) as PartInfo;
  const idx = file.parts.indexOf(part);
  const m = edits[part.id].transform;
  const mesh = meshes.get(part.id)!;
  const bounds = worldBounds(mesh, m);
  const pose = decompose(m);
  const base = decompose(part.transform).scale;
  const local = size(worldBounds(mesh, compose({ pos: [0, 0], rot: [0, 0, 0], scale: [1, 1, 1], mirror: [false, false, false] })));
  const dims = [0, 1, 2].map((k) => local[k] * pose.scale[k]);

  const flags = useMemo(() => {
    const out: Record<string, "off" | "corner" | null> = {};
    for (const p of file.parts) {
      const e = edits[p.id];
      const f = e.include && meshes.get(p.id)!.length ? offBed(worldBounds(meshes.get(p.id)!, e.transform)) : null;
      if (f) out[p.id] = f;
    }
    return out;
  }, [file, edits, meshes]);

  // pointer moves can arrive several times per render, so changes build on the latest edits, not the rendered ones
  const latest = useRef(edits);
  latest.current = edits;
  const set = (id: string, transform: number[]) => {
    latest.current = { ...latest.current, [id]: { ...latest.current[id], transform } };
    onChange(latest.current);
  };
  /** Change the pose, keep the part's centre where it was and sit it on the bed. */
  const repose = (fn: (p: Pose) => void) => {
    const next = decompose(m);
    fn(next);
    set(part.id, recentre(mesh, compose(next), bounds));
  };
  const shift = (dx: number, dy: number, id = part.id) => {
    const t = latest.current[id].transform.slice();
    t[12] += dx; t[13] += dy;
    set(id, t);
  };
  const fit = () => {
    const next = decompose(m);
    const f = fitScale(bounds);
    next.scale = next.scale.map((v) => v * f) as Pose["scale"];
    set(part.id, recentre(mesh, compose(next), { min: [0, 0, 0], max: [BED, BED, 0] })); // centred on the bed
  };
  const scaleBy = (f: number) => repose((p) => { p.scale = p.scale.map((v) => v * f) as Pose["scale"]; });
  const pct = Math.round((100 * pose.scale[0]) / base[0]);
  const mirror = (k: number) => {
    const t = m.slice();
    for (let i = 0; i < 4; i++) t[i * 4 + k] = -t[i * 4 + k];
    set(part.id, recentre(mesh, t, bounds));
  };

  const control = (body: ReactNode) => <div className="space-y-3">{body}</div>;
  const panel: Record<Tab, ReactNode> = {
    Scale: control(
      <>
        <div className="flex items-center gap-3">
          <input type="range" aria-label="Scale percent" min={10} max={300} step={1} value={pct} onChange={(e) => scaleBy(Number(e.target.value) / pct)} className="h-11 flex-1" />
          <span className="num w-14 text-right text-sm font-semibold">{`${pct}%`}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((v) => (
            <button key={v} type="button" onClick={() => scaleBy(v / pct)} className={`${chip} ${pct === v ? "bg-accent text-black" : "bg-raised"}`}>{`${v}%`}</button>
          ))}
          <button type="button" onClick={fit} className={`${chip} bg-raised`}>Fit</button>
        </div>
        <div className="flex gap-2">
          {AXES.map((a, k) => (
            <NumField key={a} label={`${a} size (mm)`} unit="mm" value={dims[k]} onCommit={(v) => {
              if (v <= 0) return;
              const f = v / dims[k];
              repose((p) => { p.scale = lock ? (p.scale.map((s) => s * f) as Pose["scale"]) : (p.scale.map((s, i) => (i === k ? s * f : s)) as Pose["scale"]); });
            }} />
          ))}
        </div>
        <div className="flex items-center justify-between rounded-[12px] bg-raised px-3 py-2 text-sm"><span>Lock ratio</span><Toggle label="Lock ratio" on={lock} onChange={() => setLock(!lock)} /></div>
      </>),
    Rotate: control(
      AXES.map((a, k) => (
        <div key={a} className="flex items-center gap-2">
          <span className="w-4 text-sm font-semibold text-muted">{a}</span>
          {[-90, -15, 15, 90].map((d) => (
            <button key={d} type="button" aria-label={`Rotate ${a} ${d > 0 ? "+" : "−"}${Math.abs(d)}°`} className={`${chip} flex-1 bg-raised`}
              onClick={() => repose((p) => { p.rot = p.rot.map((v, i) => (i === k ? v + d : v)) as Pose["rot"]; })}>{`${d > 0 ? "+" : "−"}${Math.abs(d)}`}</button>
          ))}
          <NumField label={`${a} degrees`} unit="°" value={pose.rot[k]} onCommit={(v) => repose((p) => { p.rot = p.rot.map((r, i) => (i === k ? v : r)) as Pose["rot"]; })} />
        </div>
      ))),
    Mirror: control(
      <div className="flex gap-2">
        {AXES.map((a, k) => <button key={a} type="button" aria-label={`Mirror ${a}`} onClick={() => mirror(k)} className={`${chip} flex-1 bg-raised`}>{`Mirror ${a}`}</button>)}
      </div>),
    Move: control(
      <div className="mx-auto grid w-fit grid-cols-3 gap-2">
        <span />
        <button type="button" aria-label="Move up" onClick={() => shift(0, step)} className={`${chip} grid place-items-center bg-raised`}><ArrowUp {...ICON} /></button>
        <span />
        <button type="button" aria-label="Move left" onClick={() => shift(-step, 0)} className={`${chip} grid place-items-center bg-raised`}><ArrowLeft {...ICON} /></button>
        <button type="button" aria-label={`Step ${step} mm`} onClick={() => setStep(STEPS[(STEPS.indexOf(step) + 1) % STEPS.length])}
          className={`${chip} num bg-card text-accent`}>{`${step} mm`}</button>
        <button type="button" aria-label="Move right" onClick={() => shift(step, 0)} className={`${chip} grid place-items-center bg-raised`}><ArrowRight {...ICON} /></button>
        <span />
        <button type="button" aria-label="Move down" onClick={() => shift(0, -step)} className={`${chip} grid place-items-center bg-raised`}><ArrowDown {...ICON} /></button>
        <span />
      </div>),
    Face: <p className="py-2 text-sm text-muted">Tap the face that should touch the bed</p>,
  };

  const own = settings ? settings.summary(objectOf(part.id)) : "";
  const tinted = settings ? file.parts.filter((p) => settings.summary(objectOf(p.id))).map((p) => p.id) : [];
  const skipped = file.parts.filter((p) => !edits[p.id].include).length;
  const w = size(bounds);
  return (
    <div role="dialog" aria-label="3D editor" className="fixed inset-0 z-50 flex flex-col bg-bg">
      <div className="flex items-start justify-between gap-3 px-4 pt-3">
        <div className="min-w-0">
          <h2 className="num text-base font-semibold">{`Part ${idx + 1} · ${pose.rot.map((v, k) => `${Math.round(v) || 0}° ${AXES[k]}`).join(" · ")}`}</h2>
          <p className="num text-sm text-muted">{`${fmt(w[0])} × ${fmt(w[1])} mm on plate · ${fmt(w[2])} mm tall`}</p>
        </div>
        <button type="button" aria-label="Close editor" onClick={onClose} className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised"><X {...ICON} /></button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-[calc(16px+env(safe-area-inset-bottom))]">
        <div className="mx-auto max-w-xl space-y-3 pt-3">
          <PlateView parts={file.parts} meshes={file} filamentColours={filamentColours} edits={edits} selected={part.id} flags={flags} tinted={tinted} ghosts={ghosts} marks={marks}
            onDrag={(id, dx, dy) => shift(dx, dy, id)}
            onPick={(id, normal) => {
              if (tab === "Face" && id === part.id && normal) set(id, faceDown(normal, edits[id].transform, meshes.get(id)!));
              else if (id === part.id && settings && tab !== "Face") settings.onOpen([objectOf(id)]);
              else setSel(id);
            }} />
          {Object.entries(flags).map(([id, f]) => (
            <p key={id} className="rounded-[12px] bg-red-500/10 px-4 py-2 text-sm text-danger">
              {`Part ${file.parts.findIndex((p) => p.id === id) + 1} is ${f === "corner" ? "in the printer's no-print corner" : "off the bed"}`}
            </p>
          ))}
          <div className="flex items-center gap-2">
            <div className="-mx-1 flex min-w-0 flex-1 gap-2 no-scrollbar overflow-x-auto p-1">
              {file.parts.map((p) => (
                <button key={p.id} type="button" onClick={() => setSel(p.id)} aria-pressed={p.id === part.id}
                  className={`min-h-11 shrink-0 rounded-full border px-3 text-sm ${p.id === part.id ? "border-accent" : "border-white/10"} bg-raised ${edits[p.id].include ? "" : "text-muted line-through"}`}>{labels.get(p.id)}</button>
              ))}
            </div>
            <button type="button" aria-label={ghosts ? "Hide skipped parts" : "Show skipped parts"} onClick={() => setGhosts(!ghosts)}
              disabled={skipped === 0} title={skipped === 0 ? "No parts are skipped. Untick a part in Manage to skip it, then show it here as a ghost." : "Show skipped parts as ghosts"}
              className={`grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised disabled:opacity-40 ${ghosts ? "text-accent" : ""}`}>{ghosts ? <Eye {...ICON} /> : <EyeOff {...ICON} />}</button>
            <button type="button" aria-label="Auto-arrange" onClick={onArrange} disabled={arranging}
              className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised disabled:opacity-40"><LayoutGrid {...ICON} /></button>
          </div>
          {settings && (
            <button type="button" aria-label={`${labels.get(part.id)} settings`} onClick={() => settings.onOpen([objectOf(part.id)])}
              className="flex min-h-11 w-full items-center gap-3 rounded-[12px] bg-raised px-3 py-1.5 text-left">
              <SlidersHorizontal {...ICON_SM} className="shrink-0 text-muted" />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">Part settings</span>
                <span className={`num block text-xs [overflow-wrap:anywhere] ${own ? "text-accent" : "text-muted"}`}>{own || "Same as plate"}</span>
              </span>
              <ChevronRight {...ICON_SM} className="shrink-0 text-faint" />
            </button>
          )}
          <div className="flex items-center gap-2">
            <div role="tablist" aria-label="Edit" className="flex min-w-0 flex-1 rounded-[12px] bg-raised p-1">
              {TABS.map((t) => (
                <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                  className={`min-h-11 flex-1 rounded-[9px] text-sm font-semibold ${tab === t ? "bg-card text-fg" : "text-muted"}`}>{t}</button>
              ))}
            </div>
            <Button onClick={() => set(part.id, part.transform.slice())}>Reset</Button>
          </div>
          {panel[tab]}
        </div>
      </div>
    </div>
  );
}
