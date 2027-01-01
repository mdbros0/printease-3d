/** Settings of single parts (backend library/part_settings.py). A part is an object of the plate, so copies share its settings. */
import { partName } from "./partName";
import type { PartEdits, PartOwn, SettingSpec, SettingsSpec, SettingValues } from "./library";

const SUPPORT = ["supports", "support_style", "support_coverage", "support_threshold_angle"];
/** What the app offers per part; the designer and Claude may set a few more. */
export const EDITABLE = ["wall_loops", "sparse_infill_density", "layer_height", "brim_type", "brim_width"];

/** A setting's value in words: "3", "15%", "0.16 mm", "Outer only". */
export function showValue(s: SettingSpec, v: unknown): string {
  if (typeof v === "boolean") return v ? "On" : "Off";
  if (s.kind === "choice") return s.choices.find(([id]) => id === v)?.[1] ?? String(v).replace(/_/g, " ");
  return `${v}${s.unit ? (s.unit === "%" || s.unit === "°" ? "" : " ") + s.unit : ""}`;
}

/** What a part sets itself: the designer's values with the user's edits on top (null: same as the plate). */
export function partValues(own: PartOwn | undefined, edit: SettingValues | undefined): SettingValues {
  return Object.fromEntries(Object.entries({ ...own?.values, ...edit }).filter(([, v]) => v !== null && v !== undefined));
}

/** Whose value a part prints with. */
export function ownValue(own: PartOwn | undefined, edit: SettingValues | undefined, id: string): "plate" | "yours" | "designer" {
  if (edit && id in edit) return edit[id] === null ? "plate" : "yours";
  return own && id in own.values ? "designer" : "plate";
}

/** The settings in which `values` really differs from the plate. */
export function differing(spec: SettingsSpec, plate: SettingValues, values: SettingValues): SettingSpec[] {
  return spec.settings.filter((s) => s.id in values && values[s.id] !== plate[s.id]
    && (plate.supports || !SUPPORT.includes(s.id))
    && (s.id !== "brim_width" || (values.brim_type ?? plate.brim_type) !== "no_brim"));
}

/** The same in words: "Walls 4", "Brim Outer only". */
export function differences(spec: SettingsSpec, plate: SettingValues, values: SettingValues): string[] {
  return differing(spec, plate, values).map((s) => `${s.id === "layer_height" ? "Layer" : s.label} ${showValue(s, values[s.id])}`);
}

/** Areas inside a part with settings of their own; a mesh follows the user's edit of its part, a modifier does not. */
export function areasOf(spec: SettingsSpec, plate: SettingValues, own: PartOwn | undefined, edit: SettingValues | undefined): string[] {
  const part = { ...plate, ...partValues(own, edit) };
  return (own?.areas ?? []).flatMap((a) => {
    const values = a.kind === "mesh" ? Object.fromEntries(Object.entries(a.values).filter(([k]) => !edit || !(k in edit))) : a.values;
    const diff = differences(spec, part, values);
    return diff.length ? [`${partName(a.name)}: ${diff.join(" · ")}`] : [];
  });
}

export const hasSupportValues = (values: SettingValues) => SUPPORT.some((k) => k in values);

/** `edits` with one setting of the given parts changed; null: same as the plate. */
export function changePart(edits: PartEdits, own: Record<string, PartOwn>, ids: string[], key: string, value: unknown): PartEdits {
  const out = { ...edits };
  for (const id of ids) {
    const { [key]: _old, ...rest } = out[id] ?? {};
    const theirs = own[id]?.values[key];
    const inMesh = (own[id]?.areas ?? []).some((a) => a.kind === "mesh" && key in a.values);
    const needed = value === null ? theirs !== undefined || inMesh : value !== theirs || inMesh;
    if (needed) rest[key] = value;
    if (Object.keys(rest).length) out[id] = rest; else delete out[id];
  }
  return out;
}

/** Quick choices: walls, infill and layer height together; null keeps the plate's. */
export const LOOKS = [
  { id: "strong", label: "Strong", hint: "5 walls, 40%", values: { wall_loops: 5, sparse_infill_density: 40, layer_height: null } },
  { id: "fine", label: "Fine detail", hint: "0.12 mm, 15%", values: { wall_loops: 3, sparse_infill_density: 15, layer_height: 0.12 } },
  { id: "fast", label: "Fast", hint: "0.28 mm, 10%", values: { wall_loops: 2, sparse_infill_density: 10, layer_height: 0.28 } },
] as const;
export type Look = (typeof LOOKS)[number]["id"];

export const applyLook = (edits: PartEdits, own: Record<string, PartOwn>, ids: string[], look: Look): PartEdits =>
  Object.entries(LOOKS.find((l) => l.id === look)!.values).reduce((e, [k, v]) => changePart(e, own, ids, k, v), edits);

/** The quick choice all of these parts are set to (`values`: what each sets itself), if any. */
export const lookOf = (values: SettingValues[]): Look | null =>
  LOOKS.find((l) => values.length > 0 && values.every((v) => Object.entries(l.values).every(([k, want]) => (v[k] ?? null) === want)))?.id ?? null;

/** `edits` with the parts `to` printing with the same settings as `from`; areas inside a part are not copied. */
export function copyPart(edits: PartEdits, own: Record<string, PartOwn>, from: string, to: string[]): PartEdits {
  const values = partValues(own[from], edits[from]);
  let out = edits;
  for (const id of to) {
    for (const key of new Set([...Object.keys(values), ...Object.keys(partValues(own[id], edits[id]))])) out = changePart(out, own, [id], key, values[key] ?? null);
  }
  return out;
}

/** A part of a finished slice whose settings differed from the plate's (the slice's `stats.parts`). */
export interface PrintedPart { name: string; values: SettingValues; areas: { name: string; values: SettingValues }[] }

export function printedLines(spec: SettingsSpec, parts: PrintedPart[] | undefined): { name: string; text: string[] }[] {
  const say = (v: SettingValues) => differences(spec, { supports: true }, v);   // the server kept only what differs
  return (parts ?? []).map((p) => ({ name: partName(p.name), text: [...say(p.values), ...p.areas.map((a) => `${partName(a.name)}: ${say(a.values).join(" · ")}`)] }));
}

export const resetParts = (edits: PartEdits, ids: string[]): PartEdits =>
  Object.fromEntries(Object.entries(edits).filter(([id]) => !ids.includes(id)));

/** The value the given parts share, or that they are mixed. */
export function shared(values: SettingValues[], key: string): { value: unknown; mixed: boolean } {
  const mixed = values.some((v) => v[key] !== values[0]?.[key]);
  return { value: mixed ? undefined : values[0]?.[key], mixed };
}

export const editsFor = (edits: PartEdits, ids: string[]): PartEdits =>
  Object.fromEntries(Object.entries(edits).filter(([id]) => ids.includes(id)));
