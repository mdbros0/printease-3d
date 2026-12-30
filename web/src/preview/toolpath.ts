/** Reader for the backend's binary toolpath v1 ("PHTP", src/printhub/library/toolpath.py). */

export interface ToolpathLayer { z: number; height: number; firstSeg: number; firstTravel: number }

export interface Toolpath {
  /** The file's own filament colour per tool, when the server knows them (printer files). */
  fileColours?: string[];
  types: string[];
  layers: ToolpathLayer[];
  segStart: Float32Array; // 3 per extrusion segment
  segEnd: Float32Array;
  travStart: Float32Array; // 3 per travel
  travEnd: Float32Array;
  type: Uint8Array; // index into `types`
  tool: Uint8Array;
  speed: Uint16Array; // mm/s
  width: Uint8Array; // 0.01 mm, 0 = unknown
}

export function parseToolpath(buf: ArrayBuffer): Toolpath {
  if (buf.byteLength < 8) throw new Error("Not a toolpath file");
  const dv = new DataView(buf);
  const bytes = new Uint8Array(buf);
  if (String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]) !== "PHTP") throw new Error("Not a toolpath file (bad magic)");
  const version = dv.getUint16(4, true);
  if (version !== 1) throw new Error(`Unsupported toolpath version ${version}`);
  const ntypes = dv.getUint16(6, true);
  let o = 8;
  const dec = new TextDecoder();
  const types: string[] = [];
  for (let i = 0; i < ntypes; i++) {
    const len = bytes[o++];
    types.push(dec.decode(bytes.subarray(o, o + len)));
    o += len;
  }
  const nlayers = dv.getUint32(o, true), nseg = dv.getUint32(o + 4, true), ntrav = dv.getUint32(o + 8, true);
  o += 12;
  o += -o & 3; // pad to 4
  const need = o + nlayers * 16 + 4 * 3 * 2 * (nseg + ntrav) + nseg * 5;
  if (buf.byteLength < need) throw new Error("Toolpath file is truncated");
  const layers: ToolpathLayer[] = [];
  for (let i = 0; i < nlayers; i++, o += 16) {
    layers.push({ z: dv.getFloat32(o, true), height: dv.getFloat32(o + 4, true), firstSeg: dv.getUint32(o + 8, true), firstTravel: dv.getUint32(o + 12, true) });
  }
  const f32 = (n: number) => { const a = new Float32Array(buf, o, n * 3); o += n * 12; return a; };
  const segStart = f32(nseg), segEnd = f32(nseg), travStart = f32(ntrav), travEnd = f32(ntrav);
  const u8 = (n: number) => { const a = new Uint8Array(buf, o, n); o += n; return a; };
  const type = u8(nseg), tool = u8(nseg);
  // The offset is even (4-aligned base + 2 * nseg), so a view is safe; copy only if a writer ever breaks that.
  const speed = o % 2 === 0 ? new Uint16Array(buf, o, nseg) : new Uint16Array(buf.slice(o, o + nseg * 2));
  o += nseg * 2;
  const width = u8(nseg);
  return { types, layers, segStart, segEnd, travStart, travEnd, type, tool, speed, width };
}

/** Fetch `url` (session cookie, same origin) and read it; the file is gzipped without a Content-Encoding header. */
/** A toolpath request the server refused; `detail` is its message when it sent one. */
export class ToolpathHttpError extends Error {
  constructor(public status: number, public detail: string | null) {
    super(`Toolpath request failed (${status})`);
    this.name = "ToolpathHttpError";
  }
}

export async function loadToolpath(url: string): Promise<Toolpath> {
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) {
    let detail: string | null = null;
    try { const body = await res.json(); if (typeof body?.detail === "string") detail = body.detail; } catch { /* not JSON */ }
    throw new ToolpathHttpError(res.status, detail);
  }
  const blob = await res.blob();
  const raw = await new Response(blob.stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  const tp = parseToolpath(raw);
  const cols = fileColours(res.headers.get("X-Filament-Colours"));
  if (cols.length) tp.fileColours = cols;
  return tp;
}

/** The server's X-Filament-Colours header (the slicer's colour per tool, `;`-separated, "" when unknown). */
export function fileColours(header: string | null): string[] {
  return header ? header.split(";") : [];
}
