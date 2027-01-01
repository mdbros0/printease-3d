import { useState } from "react";
import { Control } from "../components/AdvancedSheet";
import { Banner, Button, Sheet, TickBox } from "../components/ui";
import type { PartEdits, PartOwn, SettingSpec, SettingsSpec, SettingValues } from "../library";
import { applyLook, areasOf, changePart, copyPart, differences, EDITABLE, lookOf, LOOKS, ownValue, partValues, resetParts, shared, showValue } from "../partSettings";

export interface PickedPart { id: string; name: string; count: number }

/** Walls, infill, layer height and brim of one part, or of several at once. */
export function PartSettingsSheet({ parts, spec, plate, own, edits, on, others = [], onChange, onClose }: {
  parts: PickedPart[]; spec: SettingsSpec; plate: SettingValues; own: Record<string, PartOwn>; edits: PartEdits;
  /** the plate's "Use per-part settings" switch */
  on: boolean;
  /** the plate's other parts, to copy these settings to */
  others?: PickedPart[]; onChange: (next: PartEdits) => void; onClose: () => void;
}) {
  const ids = parts.map((p) => p.id);
  const values = ids.map((id) => partValues(own[id], edits[id]));
  const change = (key: string, v: unknown) => onChange(changePart(edits, own, ids, key, v));
  const brim = ids.some((_, i) => (values[i].brim_type ?? plate.brim_type) !== "no_brim");
  const fields = EDITABLE.flatMap((id) => spec.settings.filter((s) => s.id === id)).filter((s) => s.id !== "brim_width" || brim);
  const one = parts.length === 1 ? parts[0] : null;
  const rest = one ? differences({ ...spec, settings: spec.settings.filter((s) => !EDITABLE.includes(s.id)) }, plate, values[0]) : [];
  const areas = one ? areasOf(spec, plate, own[one.id], edits[one.id]) : [];

  const look = lookOf(values);
  const [copying, setCopying] = useState<Set<string> | null>(null);   // the parts ticked to get this part's settings

  const row = (s: SettingSpec) => {
    const { value, mixed } = shared(values, s.id);
    const whose = new Set(ids.map((id) => ownValue(own[id], edits[id], s.id)));
    const same = !mixed && value === undefined;
    const plates = showValue(s, plate[s.id]);
    const equal = !mixed && !same && showValue(s, value) === plates;   // set for this part, but no different from the plate now
    const who = mixed ? "Mixed" : whose.size === 1 && whose.has("designer") ? "From the designer" : one ? "Set for this part" : "Set for these parts";
    const listed: SettingSpec = s.kind === "choice" && !same && !mixed && !s.choices.some(([id]) => id === value)
      ? { ...s, choices: [...s.choices, [String(value), showValue(s, value)]] } : s;
    if (same) return (
      <li key={s.id} className="flex min-h-15 items-center justify-between gap-3 rounded-[16px] bg-raised/50 px-3 py-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold">{s.label}</p>
          <p className="num mt-0.5 text-xs text-muted">{`Same as plate · ${plates}`}</p>
        </div>
        <Button label={`Change ${s.label}`} onClick={() => change(s.id, plate[s.id])}>Change</Button>
      </li>
    );
    return (
      <li key={s.id} className="rounded-[16px] bg-raised/50 px-3 py-2">
        <div className="flex min-h-11 items-center justify-between gap-3">
          <span className="min-w-0 text-sm font-semibold">{s.label}</span>
          {mixed
            ? <Button label={`Change ${s.label}`} onClick={() => change(s.id, plate[s.id])}>Change</Button>
            : <Control s={listed} value={value} onChange={(v) => change(s.id, v)} />}
        </div>
        <div className="num flex min-h-6 flex-wrap items-center justify-between gap-x-3 text-xs">
          <span className="text-muted">{equal ? `${who} · same as plate` : `${who} · plate uses ${plates}`}</span>
          {!equal && (
            <button type="button" aria-label={`${s.label} same as plate`} onClick={() => change(s.id, null)}
              className="min-h-9 font-semibold text-accent">{`Use ${plates}`}</button>
          )}
        </div>
      </li>
    );
  };

  if (copying && one) {
    const stop = () => setCopying(null);
    return (
      <Sheet side over label="Copy settings" title={`Copy from ${one.name}`} sub="Tick the parts that should print the same way" onClose={stop}
        pinned={(
          <div className="flex gap-2">
            <Button onClick={() => setCopying(new Set(others.map((p) => p.id)))}>All</Button>
            <Button onClick={() => setCopying(new Set())}>None</Button>
          </div>
        )}
        footer={(
          <div className="flex gap-2">
            <Button onClick={stop}>Back</Button>
            <Button kind="primary" className="flex-1" disabled={!copying.size} onClick={() => { onChange(copyPart(edits, own, one.id, [...copying])); stop(); }}>
              {copying.size ? `Copy to ${copying.size} ${copying.size === 1 ? "part" : "parts"}` : "Pick parts first"}</Button>
          </div>
        )}>
        <ul className="space-y-2">
          {others.map((p) => {
            const now = differences(spec, plate, partValues(own[p.id], edits[p.id])).join(" · ");
            return (
              <li key={p.id}>
                <label className="flex min-h-14 items-center gap-3 rounded-[16px] bg-raised/50 px-3 py-1">
                  <TickBox label={`Copy to ${p.name}`} checked={copying.has(p.id)}
                    onChange={(t) => setCopying(new Set(t ? [...copying, p.id] : [...copying].filter((x) => x !== p.id)))} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-semibold [overflow-wrap:anywhere]">{p.count > 1 ? `${p.name} ×${p.count}` : p.name}</span>
                    {now && <span className="num block text-xs text-accent">{now}</span>}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      </Sheet>
    );
  }

  return (
    <Sheet side over label="Part settings" title={one ? one.name : `${parts.length} parts`}
      sub={one ? (one.count > 1 ? `All ${one.count} copies get the same settings` : undefined) : parts.map((p) => p.name).join(", ")} onClose={onClose}
      footer={(
        <div className="flex gap-2">
          <Button onClick={() => onChange(resetParts(edits, ids))} disabled={!ids.some((id) => edits[id])}>Reset</Button>
          <Button kind="primary" className="flex-1" onClick={onClose}>Done</Button>
        </div>
      )}>
      <div className="space-y-3">
        {!on && <Banner kind="warn">Use per-part settings is off, so these are not used. Switch it on in Print setup.</Banner>}
        <div role="group" aria-label="Quick choices" className="grid grid-cols-3 gap-2">
          {LOOKS.map((l) => (
            <button key={l.id} type="button" aria-pressed={look === l.id} onClick={() => onChange(applyLook(edits, own, ids, l.id))}
              className={`flex min-h-14 flex-col justify-center rounded-[16px] px-3 py-2 text-left ${look === l.id ? "bg-accent/15 ring-2 ring-accent" : "bg-raised"}`}>
              <span className="block text-sm font-semibold">{l.label}</span>
              <span className="num block text-xs text-muted">{l.hint}</span>
            </button>
          ))}
        </div>
        <ul className="space-y-2">{fields.map(row)}</ul>
        {one && others.length > 0 && <Button className="w-full" onClick={() => setCopying(new Set())}>Copy to other parts</Button>}
        {rest.length > 0 && <p className="px-1 text-xs text-muted">{`Also set: ${rest.join(" · ")}`}</p>}
        {areas.map((a, i) => <p key={i} className="px-1 text-xs text-muted">{`Area in this part, ${a}`}</p>)}
      </div>
    </Sheet>
  );
}
