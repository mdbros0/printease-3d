import { useEffect, useMemo, useRef, useState } from "react";
import { MARK_COLOURS, OWN_COLOUR } from "./markColours";
import { isSupportHere, type Marks, type PartInfo, type PartsFile } from "./parts";

// three.js is imported dynamically so it stays out of the main bundle.
type Scene = import("./plateScene").PlateScene;
/** A part's edited state: include flag and its 4x4 row-major pose (translation in the last row), plate-relative. */
export type PartEdit = import("./plateScene").PlateEdit;

let generation = 0; // a fresh canvas per scene: a canvas whose WebGL context was released cannot get a new one

/** Read-only 3D plate: the bed, the no-print corner and each part at its edited pose; orbit and zoom with touch or mouse.
 *  `meshes` is the parsed parts file; `filamentColours` maps the file's colour numbers to hex. */
export function PlateView({ parts, meshes, filamentColours = {}, edits, selected, onPick, onDrag, flags, tinted, ghosts, marks, className = "" }: {
  parts: PartInfo[]; meshes: PartsFile; filamentColours?: Record<number, string>; edits: Record<string, PartEdit>;
  selected?: string; onPick?: (id: string, faceNormal?: [number, number, number]) => void; className?: string;
  /** Editor only: dragging a part moves it by (dx, dy) mm on the bed. */
  onDrag?: (id: string, dx: number, dy: number) => void;
  /** Parts drawn red (off the bed or in the no-print corner). */
  flags?: Record<string, "off" | "corner" | null>;
  /** Parts with settings of their own, tinted and named in the legend. */
  tinted?: string[];
  /** Draw skipped parts as faint ghosts. */
  ghosts?: boolean;
  /** The designer's painted supports, drawn over the parts with a legend. */
  marks?: Marks | null;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<Scene | null>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const drag = useRef(onDrag);
  drag.current = onDrag;
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const colourKey = JSON.stringify(filamentColours);
  const gen = useMemo(() => ++generation, [parts, meshes, colourKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let live = true;
    let made: Scene | null = null;
    setReady(false); setFailed(false);
    import("./plateScene").then((mod) => {
      if (!live || !canvas.current) return;
      made = new mod.PlateScene(canvas.current, parts, meshes, filamentColours, (id, n) => pick.current?.(id, n));
      made.onDrag = (id, dx, dy) => drag.current?.(id, dx, dy);
      made.draggable = !!drag.current;
      scene.current = made;
      setReady(true);
    }, (err) => { console.error("plate view failed", err); if (live) setFailed(true); });
    return () => { live = false; made?.dispose(); if (scene.current === made) scene.current = null; setReady(false); };
  }, [parts, meshes, colourKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (ready) scene.current?.setEdits(parts, edits); }, [ready, parts, edits]);
  useEffect(() => { if (ready) scene.current?.setSelected(selected); }, [ready, selected]);
  useEffect(() => { if (ready) scene.current?.setFlags(flags ?? {}); }, [ready, flags]);
  const tintKey = (tinted ?? []).join(",");
  useEffect(() => { if (ready) scene.current?.setTinted(tintKey ? tintKey.split(",") : []); }, [ready, tintKey]);
  useEffect(() => { if (ready) scene.current?.setGhosts(!!ghosts); }, [ready, ghosts]);
  useEffect(() => { if (ready) scene.current?.setMarks(marks ?? null); }, [ready, marks]);
  const legend = useMemo(() => {
    const files = marks ? [marks.base, ...Object.values(marks.added)].filter((f): f is PartsFile => !!f) : [];
    const has = (yes: boolean) => files.some((f) => f.colours.some((s) => isSupportHere(s) === yes));
    return [...(has(true) ? [["Support here", MARK_COLOURS.support]] : []), ...(has(false) ? [["No support here", MARK_COLOURS.none]] : []), ...(tintKey ? [["Own settings", OWN_COLOUR]] : [])];
  }, [marks, tintKey]);
  useEffect(() => {
    const el = canvas.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => scene.current?.resize());
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <div className={`relative overflow-hidden rounded-[16px] bg-[#0e0e10] ${className}`}>
      <canvas key={gen} ref={canvas} role="img" aria-label="3D plate view" className="block aspect-square max-h-[420px] w-full touch-none" />
      {legend.length > 0 && !failed && (
        <ul aria-label="Legend" className="pointer-events-none absolute bottom-3 left-3 flex flex-wrap gap-x-3 gap-y-1 rounded-full bg-black/60 px-3 py-1.5 text-xs font-medium">
          {legend.map(([text, colour]) => (
            <li key={text} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: colour }} />{text}</li>
          ))}
        </ul>
      )}
      {failed && <p className="absolute inset-0 grid place-items-center text-sm text-muted">3D view unavailable</p>}
    </div>
  );
}
