import { partName } from "../partName";
import { useEffect, useState } from "react";
import { api } from "../api";
import { Banner, Button } from "./ui";

export interface MapObject {
  id: number; name: string; center: [number, number] | null; polygon: [number, number][]; layers: [number, number][]; copy?: number; copies?: number;
}
export interface ObjectMapData {
  labelled: boolean; bed: [number, number]; total_layers: number; objects: MapObject[];
  layer: number | null; printing: number[];
}

const bbox = (o: MapObject) => {
  const xs = o.polygon.map((p) => p[0]), ys = o.polygon.map((p) => p[1]);
  return xs.length ? { w: Math.max(...xs) - Math.min(...xs), d: Math.max(...ys) - Math.min(...ys) } : null;
};
const round = (n: number) => String(Math.round(n * 10) / 10);

/** Top-down bed map of a plate: view only. Y=0 (the printer's front) is at the bottom. */
export function ObjectMapView({ data }: { data: ObjectMapData }) {
  const [sel, setSel] = useState<number | null>(null);
  const [bw, bd] = data.bed;
  const chosen = data.objects.find((o) => o.id === sel) ?? null;
  const size = chosen && bbox(chosen);
  const now = new Set(data.printing);
  const many = data.objects.length > 24;   // numbers would overlap into mush: draw shapes only
  const finished = (o: MapObject) =>
    data.layer != null && o.layers.length > 0 && o.layers[o.layers.length - 1][1] < data.layer;
  const doneCount = data.layer != null ? data.objects.filter((o) => !now.has(o.id) && finished(o)).length : 0;
  return (
    <div className="space-y-3">
      <svg viewBox={`0 0 ${bw} ${bd}`} role="img" aria-label="Bed map, front of the printer at the bottom"
           className="w-full rounded-[12px] bg-raised">
        <rect x="0.5" y="0.5" width={bw - 1} height={bd - 1} fill="none" stroke="currentColor" strokeOpacity="0.3" />
        {data.objects.map((o) => {
          const on = now.has(o.id), picked = o.id === sel, done = !on && finished(o);
          const colour = picked ? "#22d3ee" : on ? "#f59e0b" : done ? "#22c55e" : "#9ca3af";
          const stroke = colour, fill = colour;
          const pts = o.polygon.map(([x, y]) => `${x},${bd - y}`).join(" ");
          return (
            <g key={o.id} data-testid={`obj-${o.id}`} data-state={picked ? "selected" : on ? "printing" : done ? "done" : "idle"}
               onClick={() => setSel(picked ? null : o.id)} style={{ cursor: "pointer" }}>
              {pts && <polygon points={pts} fill={fill} fillOpacity={on || picked ? 0.35 : 0.18} stroke={stroke} strokeWidth="1.5" />}
              {o.center && !many && (
                <text x={o.center[0]} y={bd - o.center[1]} textAnchor="middle" dominantBaseline="central"
                      fontSize="12" fontWeight="700" fill={stroke}>{o.id}</text>
              )}
            </g>
          );
        })}
        <text x={bw / 2} y={bd - 3} textAnchor="middle" fontSize="7" fill="currentColor" fillOpacity="0.5">front</text>
      </svg>
      {chosen ? (
        <div className="rounded-[12px] bg-raised p-3 text-sm" data-testid="obj-detail">
          <p className="font-semibold">{chosen.id}. {partName(chosen.name)}{chosen.copy ? ` · copy ${chosen.copy} of ${chosen.copies}` : ""}</p>
          <p className="num text-xs text-muted">
            {chosen.center && <>Centre X {round(chosen.center[0])}, Y {round(chosen.center[1])} mm</>}
            {size && <> · {round(size.w)} × {round(size.d)} mm</>}
            {chosen.layers.length > 0 && <> · layers {chosen.layers[0][0]}–{chosen.layers[chosen.layers.length - 1][1]}</>}
            {now.has(chosen.id) && <> · printing now</>}
          </p>
        </div>
      ) : <p className="text-xs text-muted">{many ? `${data.objects.length} parts. ` : ""}Tap an object for details.</p>}
      <p className="text-xs text-muted">
        {data.layer != null
          ? `Layer ${data.layer}${data.total_layers ? ` of ${data.total_layers}` : ""}: amber is printing now${doneCount ? `, green is finished (${doneCount} of ${data.objects.length})` : ""}, grey is still to come. `
          : ""}
        Excluding a part mid-print needs custom firmware on this printer, so this map is view only.
      </p>
    </div>
  );
}

/** Loads the map from `url` when asked (a printer file is downloaded once), then keeps it current
 *  as `layer` changes. */
export function ObjectMap({ url, layer, autoLoad = false, onClose }: {
  url: string; layer?: number | null; autoLoad?: boolean; onClose?: () => void;
}) {
  const [open, setOpen] = useState(autoLoad);
  const [state, setState] = useState<{ kind: "loading" } | { kind: "error"; message: string } | { kind: "done"; data: ObjectMapData }>({ kind: "loading" });
  useEffect(() => {
    if (!open) return;
    let live = true;
    api<ObjectMapData>(url).then(
      (data) => { if (live) setState({ kind: "done", data }); },
      (e: Error) => { if (live) setState((s) => (s.kind === "done" ? s : { kind: "error", message: e.message })); });
    return () => { live = false; };
  }, [open, url, layer]);

  if (!open)
    return <Button onClick={() => setOpen(true)} className="w-full">Show object map</Button>;
  const body = state.kind === "loading" ? <p className="text-sm text-muted">Reading the file…</p>
    : state.kind === "error" ? <Banner kind="error" role="alert">{state.message}</Banner>
    : !state.data.objects.length
      ? <p className="text-sm text-muted">This file has no object labels, so there is no map. Slices made in PrintEase 3D carry them.</p>
      : <ObjectMapView data={state.data} />;
  return (
    <div className="space-y-3">
      {body}
      <Button onClick={() => { setOpen(false); onClose?.(); }} className="w-full">Hide object map</Button>
    </div>
  );
}
