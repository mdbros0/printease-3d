/** Reader for the backend's plate parts file (src/printhub/library/parts.py, `write_parts_file`). */
import type { PartInfo as BasePart } from "../library";
import { worldBounds } from "./transform";

export interface PartInfo extends BasePart { offset: number; count: number }
export interface PartsFile { origin: [number, number]; parts: PartInfo[]; positions: Float32Array; colours: Uint8Array; support_marks?: boolean }

/** `u32 jsonLen | json | pad to 4 | f32[9 * tris] | u8[tris]` (already gunzipped). */
export function parseParts(buf: ArrayBuffer): PartsFile {
  if (buf.byteLength < 4) throw new Error("Not a parts file");
  const jsonLen = new DataView(buf).getUint32(0, true);
  if (4 + jsonLen > buf.byteLength) throw new Error("Parts file is truncated");
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, jsonLen)));
  if (head.version !== 1) throw new Error(`Unsupported parts version ${head.version}`);
  const parts: PartInfo[] = head.parts ?? [];
  const tris = parts.reduce((n, p) => Math.max(n, p.offset + p.count), 0);
  const base = 4 + jsonLen + ((-(4 + jsonLen)) & 3);
  if (buf.byteLength < base + tris * 37) throw new Error("Parts file is truncated");
  return {
    origin: [head.origin?.[0] ?? 0, head.origin?.[1] ?? 0],
    parts,
    positions: new Float32Array(buf, base, tris * 9),
    colours: new Uint8Array(buf, base + tris * 36, tris),
    ...(head.support_marks === true ? { support_marks: true } : {}),
  };
}

/** Each part's bounding rectangle in bed coordinates, as a closed 4-point outline. */
export function footprints(parts: { bbox: number[] }[]): [number, number][][] {
  return parts.map(({ bbox: [x0, y0, , x1, y1] }) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]);
}

async function readParts(res: Response): Promise<PartsFile> {
  const blob = await res.blob();
  const raw = await new Response(blob.stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  return parseParts(raw);
}

/** Fetch and read a plate's parts file (gzipped without a Content-Encoding header). */
export async function loadParts(url: string): Promise<PartsFile> {
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`Parts request failed (${res.status})`);
  return readParts(res);
}

/** A whole model as one rigid part (to add it to a plate). The server's reason comes back as the error, e.g. why a
 *  multicolour model is refused. */
export async function loadFlat(modelId: string): Promise<PartsFile> {
  const res = await fetch(`/api/library/models/${encodeURIComponent(modelId)}/flat`, { credentials: "same-origin" });
  if (!res.ok) {
    const detail = await res.json().then((j: { detail?: unknown }) => (typeof j.detail === "string" ? j.detail : ""), () => "");
    throw new Error(detail || `Could not read this model (${res.status})`);
  }
  return readParts(res);
}

/** The designer's support marks of a plate (`base`) and of the models added to it (`added`, by model id): files like a parts
 *  file with only the marked faces, whose colours are the states below. */
export interface Marks { base?: PartsFile; added: Record<string, PartsFile> }
export const isSupportHere = (state: number) => state === 1 || state === 3;
/** An enforcer or blocker box around an area, not paint on the model. */
export const isMarkBox = (state: number) => state >= 3;
export const loadMarks = loadParts;

/** Where the marks of part `id` are: a copy has those of its object, an added model its own. */
export function marksOf(marks: Marks, id: string): { file: PartsFile; part: PartInfo } | null {
  const [oid] = id.split("#");
  const file = id.startsWith("+") ? marks.added[oid.slice(1)] : marks.base;
  const part = id.startsWith("+") ? file?.parts[0]
    : file?.parts.find((p) => p.id === id) ?? file?.parts.find((p) => p.id.split("#")[0] === oid);
  return file && part ? { file, part } : null;
}

/** A part's own (untransformed) triangles inside the plate's shared position buffer. */
export const meshOf = (file: PartsFile, p: PartInfo) => file.positions.subarray(p.offset * 9, (p.offset + p.count) * 9);

/** Footprints of a slice's parts: the edited pose where the slice sent one, skipped parts left out. */
export function editedFootprints(file: PartsFile, sent: { id: string; include: boolean; transform: number[] }[] | undefined) {
  if (!sent) return footprints(file.parts);
  const byId = new Map(sent.map((s) => [s.id, s]));
  const out: [number, number][][] = [];
  for (const p of file.parts) {
    const s = byId.get(p.id);
    if (s && !s.include) continue;
    if (!s) { out.push(...footprints([p])); continue; }
    const { min: [x0, y0], max: [x1, y1] } = worldBounds(meshOf(file, p), s.transform);
    out.push([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]);
  }
  return out;
}

/** STL files are stored as source.stl, so their one part arrives as "source": call it by the model's name. */
export function namedParts(file: PartsFile, model: string): PartsFile {
  return { ...file, parts: file.parts.map((p) => (p.name === "source" ? { ...p, name: model } : p)) };
}
