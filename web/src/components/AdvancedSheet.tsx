import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Minus, Plus } from "lucide-react";
import {
  createPreset, deletePreset, listPresets, renamePreset, type Preset, type SettingSpec, type SettingsSpec, type SettingValues,
} from "../library";
import { changesText, countOverrides, diffOverrides, effective, gridScrapes, groupSummary, PAINT_CHOICES, stepValue } from "../settings";
import { Banner, Button, ICON_SM, Toggle, Sheet } from "./ui";

const input = "h-11 min-w-0 flex-1 rounded-[12px] bg-raised px-3 text-sm text-fg";
const round = "grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised text-fg disabled:opacity-35";

export function Control({ s, value, onChange }: { s: SettingSpec; value: unknown; onChange: (v: unknown) => void }) {
  if (s.kind === "toggle") return <Toggle label={s.label} on={!!value} onChange={() => onChange(!value)} />;
  if (s.kind === "choice") {
    // buttons only where they fit beside the name on a phone
    if (s.choices.length <= 3 && s.choices.reduce((n, [, label]) => n + label.length, 0) <= 24) {
      return (
        <div role="radiogroup" aria-label={s.label} className="flex rounded-[12px] bg-raised p-1">
          {s.choices.map(([id, label]) => (
            <button key={id} type="button" role="radio" aria-checked={value === id} onClick={() => onChange(id)}
              className={`min-h-9 whitespace-nowrap rounded-[9px] px-3 text-sm font-semibold ${value === id ? "bg-card text-fg" : "text-muted"}`}>{label}</button>
          ))}
        </div>
      );
    }
    return (
      <select aria-label={s.label} value={String(value)} onChange={(e) => onChange(e.target.value)}
        className="h-11 max-w-[55%] rounded-[12px] bg-raised px-3 text-sm text-fg">
        {s.choices.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select>
    );
  }
  return <Stepper s={s} n={Number(value)} onChange={onChange} />;
}

/** − / + move in the setting's steps; tapping the number lets you type any value in range. */
function Stepper({ s, n, onChange }: { s: SettingSpec; n: number; onChange: (v: unknown) => void }) {
  const [typing, setTyping] = useState<string | null>(null);
  const commit = () => {
    const x = Number(typing?.trim().replace(",", ".") || NaN);
    setTyping(null);
    if (!Number.isFinite(x)) return;
    const v = Math.min(s.max ?? x, Math.max(s.min ?? x, x));
    onChange(Number.isInteger(s.step) ? Math.round(v) : Number(v.toFixed(2)));
  };
  return (
    <div className="flex items-center gap-2">
      <button type="button" aria-label={`Decrease ${s.label}`} className={round} disabled={s.min !== null && n <= s.min}
        onClick={() => onChange(stepValue(s, n, -1))}><Minus {...ICON_SM} /></button>
      {typing === null
        ? <button type="button" aria-label={`Type ${s.label}`} onClick={() => setTyping(String(n))}
            className="num min-h-11 min-w-14 text-center text-sm font-semibold underline decoration-dotted underline-offset-4">
            {`${n}${s.unit ? (s.unit === "%" || s.unit === "°" ? "" : " ") + s.unit : ""}`}</button>
        : <input autoFocus inputMode="decimal" aria-label={`${s.label} value`} value={typing} onFocus={(e) => e.target.select()}
            onChange={(e) => setTyping(e.target.value)} onBlur={commit}
            onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
            className="num h-11 w-16 rounded-[12px] bg-card text-center text-sm font-semibold text-fg" />}
      <button type="button" aria-label={`Increase ${s.label}`} className={round} disabled={s.max !== null && n >= s.max}
        onClick={() => onChange(stepValue(s, n, 1))}><Plus {...ICON_SM} /></button>
    </div>
  );
}

function Presets({ process, overrides, preset, onApply }: {
  process: string; overrides: SettingValues; preset: SettingValues; onApply: (p: Preset) => void;
}) {
  const [list, setList] = useState<Preset[]>([]);
  const [open, setOpen] = useState(false);
  const [naming, setNaming] = useState<{ id: number | null; name: string } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { listPresets().then((l) => setList(Array.isArray(l) ? l : []), () => {}); }, []);
  const run = async (fn: () => Promise<void>) => { setError(""); try { await fn(); } catch (e) { setError((e as Error).message); } };

  const commit = () => run(async () => {
    if (!naming || !naming.name.trim()) return;
    if (naming.id === null) {
      const p = await createPreset(naming.name.trim(), process, diffOverrides(overrides, preset));
      setList((l) => [...l, p]); setOpen(true);
    } else {
      const p = await renamePreset(naming.id, naming.name.trim());
      setList((l) => l.map((x) => (x.id === p.id ? p : x)));
    }
    setNaming(null);
  });

  return (
    <div className="space-y-2 rounded-[16px] bg-raised p-3">
      <div className="flex gap-2">
        <Button className="flex-1" onClick={() => setOpen(!open)}>{`Saved presets${list.length ? ` · ${list.length}` : ""}`}</Button>
        <Button className="flex-1" onClick={() => setNaming({ id: null, name: "" })}>Save current</Button>
      </div>
      {naming && (
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void commit(); }}>
          <input aria-label="Preset name" autoFocus value={naming.name} onChange={(e) => setNaming({ ...naming, name: e.target.value })} className={input} />
          <Button kind="primary" onClick={() => void commit()} disabled={!naming.name.trim()}>Save</Button>
          <Button onClick={() => setNaming(null)}>Cancel</Button>
        </form>
      )}
      {open && (list.length === 0 ? <p className="px-1 text-xs text-muted">No saved presets yet</p> : (
        <ul className="space-y-1">
          {list.map((p) => (
            <li key={p.id} className="flex items-center gap-1">
              <button type="button" aria-label={`Apply ${p.name}`} onClick={() => onApply(p)}
                className="min-h-11 min-w-0 flex-1 truncate rounded-[12px] bg-card px-3 text-left text-sm font-semibold">{p.name}</button>
              <button type="button" aria-label={`Rename ${p.name}`} onClick={() => setNaming({ id: p.id, name: p.name })}
                className="min-h-11 rounded-[12px] bg-card px-3 text-sm font-semibold">Rename</button>
              <button type="button" aria-label={`Delete ${p.name}`}
                onClick={() => run(async () => { await deletePreset(p.id); setList((l) => l.filter((x) => x.id !== p.id)); })}
                className="min-h-11 rounded-[12px] bg-card px-3 text-sm font-semibold text-danger">Delete</button>
            </li>
          ))}
        </ul>
      ))}
      {error && <Banner kind="error" role="alert">{error}</Banner>}
    </div>
  );
}

/** Every setting, grouped, over the chosen preset. `values` is the user's overrides; unset settings show the preset's value. */
export function AdvancedSheet({ spec, values, preset, process, open, group, hidden = [], marks = false, onlyBlocked = false, keeps = {}, onChange, onReset, onApplyPreset, onClose }: {
  spec: SettingsSpec; values: SettingValues; preset: SettingValues; process: string; open: boolean; group?: string;
  /** setting ids that would do nothing for this print */
  hidden?: string[];
  /** the plate has painted supports in use, so supports only where painted makes sense */
  marks?: boolean;
  /** the paint only says where NOT to support */
  onlyBlocked?: boolean;
  /** by setting id: how many parts have their own value and will not follow the plate's */
  keeps?: Record<string, number>;
  onChange: (id: string, value: unknown) => void; onReset: () => void; onApplyPreset: (p: Preset) => void; onClose: () => void;
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  useEffect(() => { if (open) setExpanded(new Set([group ?? spec.groups[0]?.[0] ?? "quality"])); }, [open, group]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  const eff = effective(values, preset);
  const critical = eff.support_coverage === "critical";
  if (critical) eff.support_style = "trees"; // what the slicer will do
  const change = (id: string, v: unknown) => {
    if (critical && id === "support_style" && v !== "trees") onChange("support_coverage", "auto");
    onChange(id, v);
  };
  const offered = (s: SettingSpec): SettingSpec => s.id !== "support_coverage" ? s
    : marks ? { ...s, choices: s.choices.map(([id, label]) => [id, PAINT_CHOICES[id] ?? label]) }
    : eff.support_coverage === "painted" ? s : { ...s, choices: s.choices.filter(([id]) => id !== "painted") };
  const n = countOverrides(values, preset);
  const toggle = (id: string) => setExpanded((s) => { const c = new Set(s); if (c.has(id)) c.delete(id); else c.add(id); return c; });

  return (
    <Sheet side label="Advanced settings" title="Advanced settings" sub={`Based on the ${process} preset`} onClose={onClose}
      pinned={(
        <div className="flex items-center justify-between gap-3">
          <p className="num text-xs font-medium text-muted">{changesText(n)}</p>
          <Button onClick={onReset} disabled={n === 0}>Reset</Button>
        </div>
      )}
      footer={<Button kind="primary" className="w-full" onClick={onClose}>Done</Button>}>
        <div className="space-y-3">
          <Presets process={process} overrides={values} preset={preset} onApply={onApplyPreset} />
          {spec.groups.map(([gid, glabel]) => {
            const items = spec.settings.filter((s) => s.group === gid && !hidden.includes(s.id));
            const changed = items.some((s) => s.id in values && values[s.id] !== preset[s.id]);
            const isOpen = expanded.has(gid);
            return (
              <section key={gid} aria-label={glabel} className="rounded-[16px] bg-raised">
                <button type="button" aria-expanded={isOpen} onClick={() => toggle(gid)} className="flex min-h-14 w-full items-center gap-3 px-4 text-left">
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2 text-sm font-semibold">{glabel}
                      {changed && <span data-testid="override-dot" aria-label="changed" className="h-2 w-2 rounded-full bg-accent" />}</span>
                    <span className="block truncate text-xs text-muted">{groupSummary(gid, eff)}</span>
                  </span>
                  {isOpen ? <ChevronDown {...ICON_SM} className="text-faint" /> : <ChevronRight {...ICON_SM} className="text-faint" />}
                </button>
                {isOpen && (
                  <div className="space-y-3 px-4 pb-4">
                    {items.map((s) => (
                      <div key={s.id}>
                        <div className="flex min-h-11 items-center justify-between gap-3">
                          <span className="min-w-0 text-sm">{s.label}
                            {s.help && <span className="block text-xs text-muted">{s.help}</span>}</span>
                          <Control s={offered(s)} value={eff[s.id]} onChange={(v) => change(s.id, v)} />
                        </div>
                        {keeps[s.id] > 0 && (
                          <p className="mt-1 text-xs text-muted">{`${keeps[s.id]} ${keeps[s.id] === 1 ? "part keeps its" : "parts keep their"} own ${s.label.toLowerCase()}`}</p>
                        )}
                        {s.id === "support_coverage" && marks && onlyBlocked && (
                          <p className="mt-1 text-xs text-warn">The designer only painted where supports must not go, so "Only where painted" gives you no supports.</p>
                        )}
                        {s.id === "brim_type" && eff[s.id] === "auto_brim" && (
                          <p className="mt-1 text-xs text-warn">Auto may add no brim at all: OrcaSlicer decides per part. Pick Outer only to be sure.</p>
                        )}
                        {(s.id === "reduce_infill_retraction" || s.id === "sparse_infill_pattern") && gridScrapes(eff) && (
                          <p className="mt-1 text-xs text-warn">Grid without retraction: the nozzle can scrape the infill. Pick Gyroid or Crosshatch.</p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
    </Sheet>
  );
}
