/** Copies of a plate's parts: extra build items of the same object, named `oid#k` (the backend clones them). */
import type { PartEdit } from "../library";
import type { PartInfo, PartsFile } from "./parts";

export const MAX_COPIES = 50;
export const objectOf = (id: string) => id.split("#")[0];
/** Library id of the model an added part comes from (`+<model>#k`), else null. */
export const modelOf = (id: string) => (id.startsWith("+") ? objectOf(id).slice(1) : null);
const kOf = (id: string) => Number(id.split("#")[1]);
type Edits = Record<string, { include: boolean; transform: number[] }>;

const merged = new WeakMap<PartsFile, Map<string, PartsFile>>();

/** `base` with the meshes of the added models appended (a part of theirs points into the shared buffer). Cached per
 *  set of models, so dragging a part does not copy megabytes again. */
function withModels(base: PartsFile, added: Record<string, PartsFile>, mids: string[]): { file: PartsFile; at: Record<string, { offset: number; count: number }> } {
  const at: Record<string, { offset: number; count: number }> = {};
  const key = mids.join("|");
  let tris = base.positions.length / 9;
  for (const m of mids) { at[m] = { offset: tris, count: added[m].positions.length / 9 }; tris += at[m].count; }
  let hit = merged.get(base)?.get(key);
  if (!hit) {
    const positions = new Float32Array(tris * 9), colours = new Uint8Array(tris);
    positions.set(base.positions); colours.set(base.colours);
    for (const m of mids) { positions.set(added[m].positions, at[m].offset * 9); colours.set(added[m].colours, at[m].offset); }
    hit = { ...base, positions, colours };
    if (!merged.has(base)) merged.set(base, new Map());
    merged.get(base)!.set(key, hit);
  }
  return { file: hit, at };
}

/** The plate's own parts plus a part for each saved copy id (same mesh as the object's first part) and each instance of
 *  an added model (`added[model]` is its one-part display file). The very same file comes back when there is nothing
 *  of the kind, so plates that do not use copies or added models are untouched. */
export function withCopies(base: PartsFile, saved?: PartEdit[] | null, added: Record<string, PartsFile> = {}): PartsFile {
  const have = new Set(base.parts.map((p) => p.id));
  const mids: string[] = [];
  for (const e of saved ?? []) { const m = modelOf(e.id); if (m && added[m]?.parts[0] && !mids.includes(m)) mids.push(m); }
  const { file, at } = mids.length ? withModels(base, added, mids) : { file: base, at: {} };
  const extra: PartInfo[] = [];
  for (const e of saved ?? []) {
    if (have.has(e.id)) continue;
    const m = modelOf(e.id);
    if (m) {
      const a = added[m]?.parts[0];
      if (!a) continue;
      have.add(e.id);
      extra.push({ ...a, id: e.id, object_id: objectOf(e.id), ...at[m] });
      continue;
    }
    const src = base.parts.find((p) => objectOf(p.id) === objectOf(e.id));
    if (!src) continue;
    have.add(e.id);
    extra.push({ ...src, id: e.id });
  }
  return extra.length ? { ...file, parts: [...file.parts, ...extra] } : file;
}

/** Parts grouped by object, in plate order. */
export function copyGroups(file: PartsFile): { oid: string; name: string; parts: PartInfo[] }[] {
  const out: { oid: string; name: string; parts: PartInfo[] }[] = [];
  for (const p of file.parts) {
    const g = out.find((x) => x.oid === objectOf(p.id));
    if (g) g.parts.push(p); else out.push({ oid: objectOf(p.id), name: p.name, parts: [p] });
  }
  return out;
}

const entry = (id: string, e: { include: boolean; transform: number[] }): PartEdit => ({ id, include: e.include, transform: e.transform });

/** The whole plate's edit list with object `oid` set to `n` parts: new copies are stacked on the object's first part
 *  (Auto-arrange then spreads them) and copies the last arrange left off come back; fewer drops the last copies.
 *  Never fewer than the plate itself has, never more than MAX_COPIES. */
export function setCopyCount(file: PartsFile, base: PartsFile, edits: Edits, oid: string, n: number): PartEdit[] {
  const baseIds = new Set(base.parts.map((p) => p.id));
  const own = base.parts.filter((p) => objectOf(p.id) === oid);
  const want = Math.min(MAX_COPIES, Math.max(own.length || 1, Math.floor(n))) - own.length;   // an added model keeps at least one
  const extras = file.parts.filter((p) => objectOf(p.id) === oid && !baseIds.has(p.id)).sort((a, b) => kOf(a.id) - kOf(b.id));
  const mine = extras.slice(0, want).map((p) => ({ id: p.id, include: true, transform: edits[p.id].transform }));
  let k = Math.max(-1, ...file.parts.filter((p) => objectOf(p.id) === oid).map((p) => kOf(p.id))) + 1;
  const pose = edits[(own[0] ?? file.parts.find((p) => objectOf(p.id) === oid)!).id].transform;
  while (mine.length < want) mine.push({ id: `${oid}#${k++}`, include: true, transform: pose });
  return [
    ...base.parts.map((p) => entry(p.id, edits[p.id])),
    ...file.parts.filter((p) => !baseIds.has(p.id) && objectOf(p.id) !== oid).map((p) => entry(p.id, edits[p.id])),
    ...mine,
  ];
}

/** Copies removed and the objects that had copies back at their designer pose (other parts keep their edits).
 *  Added models stay, each down to one instance. */
export function resetCopies(file: PartsFile, base: PartsFile, edits: Edits): PartEdit[] {
  const inBase = new Set(base.parts.map((p) => objectOf(p.id)));
  const copied = new Set(file.parts.filter((p) => inBase.has(objectOf(p.id)) && !base.parts.some((b) => b.id === p.id)).map((p) => objectOf(p.id)));
  const seen = new Set<string>();
  const kept = file.parts.filter((p) => {
    if (inBase.has(objectOf(p.id))) return false;
    if (seen.has(objectOf(p.id))) return false;
    seen.add(objectOf(p.id));
    return true;
  });
  return [
    ...base.parts.map((p) => copied.has(objectOf(p.id)) ? { id: p.id, include: true, transform: p.transform } : entry(p.id, edits[p.id])),
    ...kept.map((p) => entry(p.id, edits[p.id])),
  ];
}

/** An added model taken off the plate again, copies and all. */
export function removeModel(file: PartsFile, edits: Edits, oid: string): PartEdit[] {
  return file.parts.filter((p) => objectOf(p.id) !== oid).map((p) => entry(p.id, edits[p.id]));
}

/** A new instance of an added model at the pose its display file gives it (the bed centre); `colour` is its filament number. */
export function addModelEntry(model: string, flat: PartsFile, colour?: number): PartEdit {
  return { id: `+${model}#0`, include: true, transform: flat.parts[0].transform, ...(colour ? { colour } : {}) };
}
