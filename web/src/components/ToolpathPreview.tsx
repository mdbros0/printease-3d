import { useEffect, useMemo, useRef, useState } from "react";
import { Clock, Layers, Maximize2, Minimize2, Minus, Pause, Play, Plus, ArrowUpToLine, Route, Ruler, Spline, Weight } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { speedRange, TYPE_COLOURS, UNKNOWN_COLOUR, type Mode } from "../preview/palette";
import { liveToToolpathLayer } from "../preview/live";
import { loadToolpath, ToolpathHttpError, type Toolpath } from "../preview/toolpath";
import { ICON_SM, IconStat, Meta } from "./ui";

// The three.js scene is imported dynamically so three stays out of the main bundle.
type Scene = import("../preview/scene").ToolpathScene;

const MODES: { id: Mode; label: string }[] = [{ id: "filament", label: "Filament" }, { id: "type", label: "Type" }, { id: "speed", label: "Speed" }];
const PLAY_MS = 2000; // time to draw one layer's moves

export interface ToolpathStats { estimated_time?: string | null; filament_g?: string | number | null; length_m?: number | null }

const chip = (on: boolean) =>
  `flex min-h-11 shrink-0 items-center gap-2 rounded-full border px-3 text-sm font-semibold ${on ? "border-accent/60 bg-raised text-fg" : "border-transparent bg-raised/50 text-muted line-through"}`;
const toggle = (on: boolean) =>
  `flex min-h-9 shrink-0 items-center gap-2 rounded-full px-3.5 text-sm font-semibold backdrop-blur-xl shadow-[0_8px_24px_-8px_rgb(0_0_0/0.8)] ${on ? "bg-sky-400/25 text-sky-200 ring-1 ring-sky-300/50" : "bg-white/[0.08] text-fg/80 ring-1 ring-white/10"}`;
// thin pills for the live legend toggles, so they read apart from the filament/type chips
const slim = (on: boolean) =>
  `flex h-7 shrink-0 items-center gap-1.5 rounded-full border px-2.5 font-medium ${on ? "border-white/25 text-fg" : "border-white/10 text-muted line-through"}`;
const round = "grid h-11 w-11 shrink-0 place-items-center rounded-full border border-white/15 text-fg disabled:opacity-35";

/** The printer's current layer and its total, for the live view (either may be null). */
export interface LiveLayer { layer: number | null; total: number | null }

export function ToolpathPreview({ url, colours, stats, onFullscreen, hideStats, live, initialMode = "filament" }: {
  url: string; colours: string[]; stats?: ToolpathStats | null; onFullscreen?: (on: boolean) => void; hideStats?: boolean;
  live?: LiveLayer; initialMode?: Mode;
}) {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<Scene | null>(null);
  const [tp, setTp] = useState<Toolpath | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const [failText, setFailText] = useState("Preview unavailable");
  const [mode, setMode] = useState<Mode>(initialMode);
  const [hiddenTypes, setHiddenTypes] = useState<Set<number>>(new Set());
  const [hiddenTools, setHiddenTools] = useState<Set<number>>(new Set());
  const [travel, setTravel] = useState(false);
  const [one, setOne] = useState(false);
  const [layer, setLayer] = useState(1);
  const [showPath, setShowPath] = useState(false);
  const [path, setPath] = useState(1); // fraction of the current layer's moves
  const [playing, setPlaying] = useState(false);
  const [fs, setFs] = useState(false);
  const [following, setFollowing] = useState(true);
  const [showPrinted, setShowPrinted] = useState(true);
  const [showGhosts, setShowGhosts] = useState(true);
  const layerRef = useRef(1);
  const pathRef = useRef(1);
  // the page's colours (slot colours), else the file's own filament colours (live view of a printer file)
  const cols = colours.length ? colours : (tp?.fileColours ?? []).map((c) => c || UNKNOWN_COLOUR);
  const colourKey = cols.join(",");
  const n = tp?.layers.length ?? 0;
  const isLive = live !== undefined;
  const liveLayer = isLive && n ? liveToToolpathLayer(live.layer, live.total, n) : null;

  useEffect(() => {
    let live = true;
    let made: Scene | null = null;
    setState("loading"); setTp(null); setFailText("Preview unavailable");
    (async () => {
      try {
        const [data, mod] = await Promise.all([loadToolpath(url), import("../preview/scene")]);
        if (!live || !canvas.current) return;
        made = new mod.ToolpathScene(canvas.current, data);
        scene.current = made;
        const count = data.layers.length;
        layerRef.current = count; pathRef.current = 1;
        setLayer(Math.max(1, count)); setPath(1); setHiddenTypes(new Set()); setHiddenTools(new Set());
        setTp(data); setState("ready");
      } catch (err) {
        console.error("toolpath preview failed", err);
        if (!live) return;
        // a 409 explains itself (e.g. the printer is busy and the file isn't known locally): show the server's words
        if (err instanceof ToolpathHttpError && err.status === 409 && err.detail) setFailText(err.detail);
        setState("failed");
      }
    })();
    return () => { live = false; setPlaying(false); made?.dispose(); if (scene.current === made) scene.current = null; };
  }, [url]);

  const ready = state === "ready";
  useEffect(() => { scene.current?.setMode(mode, cols); }, [ready, mode, colourKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { scene.current?.setHidden(hiddenTypes, hiddenTools); }, [ready, hiddenTypes, hiddenTools]);
  useEffect(() => { scene.current?.setTravel(travel); }, [ready, travel]);
  useEffect(() => { scene.current?.setOneLayer(one); }, [ready, one]);
  useEffect(() => { layerRef.current = layer; scene.current?.setLayer(layer); }, [ready, layer]);
  useEffect(() => { pathRef.current = path; scene.current?.setPath(path); }, [ready, path]);
  useEffect(() => { if (isLive) scene.current?.setLive(true); }, [ready, isLive]);
  useEffect(() => { if (isLive) scene.current?.setLiveParts(showPrinted, showGhosts); }, [ready, isLive, showPrinted, showGhosts]);
  // Live: follow the printer's layer (unknown layer: the whole model) until the user picks a layer themselves.
  useEffect(() => {
    if (!ready || !isLive || !following || !n) return;
    setPlaying(false); setPath(1); setLayer(liveLayer ?? n);
  }, [ready, isLive, following, liveLayer, n]);

  useEffect(() => {
    const wrap = canvas.current?.parentElement;
    if (!ready || !wrap || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => scene.current?.resize());
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [ready]);

  useEffect(() => {
    const onChange = () => {
      const on = document.fullscreenElement === root.current;
      setFs(on); onFullscreen?.(on);
      requestAnimationFrame(() => scene.current?.resize());
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, [onFullscreen]);

  // Path playback: draw the current layer's moves over ~2 s, then continue into the next layer; stop at the last.
  useEffect(() => {
    if (!playing) return;
    let l = layerRef.current, f = pathRef.current;
    if (f >= 1) { if (l >= n) l = 1; else l += 1; f = 0; setLayer(l); }
    let last = performance.now();
    let id = 0;
    const tick = (t: number) => {
      f += (t - last) / PLAY_MS;
      last = t;
      if (f >= 1) {
        if (l >= n) { setPath(1); setPlaying(false); return; }
        l += 1; f = 0; setLayer(l);
      }
      setPath(f);
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing, n]);

  const present = useMemo(() => {
    const types = new Set<number>(), tools = new Set<number>();
    if (tp) for (let i = 0; i < tp.type.length; i++) { types.add(tp.type[i]); tools.add(tp.tool[i]); }
    return { types: [...types].sort((a, b) => a - b), tools: [...tools].sort((a, b) => a - b) };
  }, [tp]);
  const range = useMemo(() => (tp ? speedRange(tp) : [0, 0]), [tp]);
  const supportTypes = useMemo(() => present.types.filter((t) => tp!.types[t].startsWith("Support")), [present, tp]);

  if (state === "failed") return <p className="rounded-[12px] bg-raised p-3 text-sm text-muted" role="status">{failText}</p>;

  const flip = (set: Set<number>, v: number) => { const s = new Set(set); if (s.has(v)) s.delete(v); else s.add(v); return s; };
  const supportsHidden = supportTypes.length > 0 && supportTypes.every((t) => hiddenTypes.has(t));
  const setSupports = () => setHiddenTypes((h) => { const s = new Set(h); for (const t of supportTypes) { if (supportsHidden) s.delete(t); else s.add(t); } return s; });
  const go = (v: number) => { setPlaying(false); setFollowing(false); setLayer(Math.min(Math.max(1, v), n)); };
  const z = tp && tp.layers[layer - 1] ? tp.layers[layer - 1].z.toFixed(2) : "0.00";
  const tile = (icon: LucideIcon, value: string, label: string) => <IconStat icon={icon} label={label} value={value} />;
  const fullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen?.();
    else void root.current?.requestFullscreen?.();
  };
  const g = stats?.filament_g;

  return (
    <div ref={root} className={fs ? "flex h-full flex-col bg-[#0e0e10] desk:flex-row" : "space-y-3"}>
      <div className={`relative w-full overflow-hidden ${fs ? "min-h-[40vh] flex-1" : "aspect-square rounded-[12px]"}`}>
        <canvas key={url} ref={canvas} className="h-full w-full touch-none" aria-label="3D toolpath preview" />
        {state === "loading" && <p className="absolute inset-0 grid place-items-center text-sm text-muted" role="status">Loading preview…</p>}
        <button type="button" className={`${round} absolute right-3 top-3 bg-black/50 backdrop-blur`} onClick={fullscreen} aria-label={fs ? "Exit fullscreen" : "Fullscreen"}>
          {fs ? <Minimize2 {...ICON_SM} /> : <Maximize2 {...ICON_SM} />}
        </button>
        {isLive && ready && !following && (
          <button type="button" className="absolute left-3 top-3 flex min-h-11 items-center gap-2 rounded-full bg-accent px-4 text-sm font-semibold text-black shadow-[0_8px_24px_-8px_rgb(0_0_0/0.8)]"
            onClick={() => setFollowing(true)}>Follow live</button>
        )}
        {ready && tp && (
          <div className="no-scrollbar absolute inset-x-0 bottom-3 flex items-center gap-2 overflow-x-auto px-3 py-2 [mask-image:linear-gradient(to_right,transparent,black_12px,black_calc(100%-12px),transparent)]">
            <div className="flex shrink-0 rounded-full bg-white/[0.08] p-1 ring-1 ring-white/10 backdrop-blur-xl shadow-[0_8px_24px_-8px_rgb(0_0_0/0.8)]" role="group" aria-label="Colour by">
              {MODES.map((m) => (
                <button key={m.id} type="button" aria-pressed={mode === m.id} onClick={() => setMode(m.id)}
                  className={`min-h-9 rounded-full px-3.5 text-sm font-semibold ${mode === m.id ? "bg-accent text-black shadow-[0_4px_14px_-4px_rgb(34_197_94/0.7)]" : "text-fg/70"}`}>{m.label}</button>
              ))}
            </div>
            <button type="button" className={toggle(travel)} aria-pressed={travel} onClick={() => setTravel(!travel)}><Spline {...ICON_SM} />Travel</button>
            <button type="button" className={toggle(one)} aria-pressed={one} onClick={() => setOne(!one)}><Layers {...ICON_SM} />1 layer</button>
          </div>
        )}
      </div>
      {ready && tp && (
        <div className={fs
          ? "no-scrollbar space-y-4 overflow-y-auto bg-[#141416] px-5 pt-4 pb-[calc(20px+env(safe-area-inset-bottom))] pl-[calc(20px+env(safe-area-inset-left))] pr-[calc(20px+env(safe-area-inset-right))] max-h-[55vh] desk:max-h-none desk:w-[400px] desk:shrink-0 desk:border-l desk:border-white/10 desk:pt-[calc(20px+env(safe-area-inset-top))]"
          : "space-y-3 px-1"}>
          {mode !== "speed" && (
            <div className="no-scrollbar flex gap-2 overflow-x-auto" role="group" aria-label="Show">
              {mode === "type" ? present.types.map((t) => {
                const name = tp.types[t];
                return (
                  <button key={t} type="button" className={chip(!hiddenTypes.has(t))} aria-pressed={!hiddenTypes.has(t)} aria-label={name}
                    onClick={() => setHiddenTypes((h) => flip(h, t))}>
                    <span className="h-3 w-3 rounded-full" style={{ background: TYPE_COLOURS[name] ?? UNKNOWN_COLOUR }} />{name}
                  </button>
                );
              }) : (
                <>
                  {present.tools.map((t) => (
                    <button key={t} type="button" className={chip(!hiddenTools.has(t))} aria-pressed={!hiddenTools.has(t)} aria-label={`Tool ${t + 1}`}
                      onClick={() => setHiddenTools((h) => flip(h, t))}>
                      <span className="h-3 w-3 rounded-full" style={{ background: cols[t] ?? UNKNOWN_COLOUR }} />Tool {t + 1}
                    </button>
                  ))}
                  {supportTypes.length > 0 && (
                    <button type="button" className={chip(!supportsHidden)} aria-pressed={!supportsHidden} aria-label="Supports" onClick={setSupports}>
                      <span className="h-3 w-3 rounded-full" style={{ background: TYPE_COLOURS.Support }} />Supports
                    </button>
                  )}
                </>
              )}
            </div>
          )}
          {mode === "speed" && range[1] > 0 && (
            <div className="space-y-1">
              <div className="h-2 rounded-full" style={{ background: "linear-gradient(90deg,#0000ff,#00ffff,#00ff00,#ffff00,#ff0000)" }} />
              <div className="num flex justify-between text-xs text-muted"><span>{range[0]} mm/s</span><span>{range[1]} mm/s</span></div>
            </div>
          )}
          {isLive && (
            <div className="no-scrollbar flex items-center gap-1.5 overflow-x-auto whitespace-nowrap text-xs" role="group" aria-label="Live layers">
              <span className="flex h-7 shrink-0 items-center gap-1.5 rounded-full border border-white/25 bg-white/[0.08] px-2.5 font-medium text-fg"><span className="h-2 w-2 rounded-full bg-white" />Printing now</span>
              <button type="button" className={slim(showGhosts)} aria-pressed={showGhosts} onClick={() => setShowGhosts(!showGhosts)}>
                <span className="h-2 w-2 rounded-full bg-sky-400/60" />Still to print
              </button>
              <button type="button" className={slim(showPrinted)} aria-pressed={showPrinted} onClick={() => setShowPrinted(!showPrinted)}>
                <span className="h-2 w-2 rounded-full bg-[conic-gradient(#22c55e,#38bdf8,#f97316,#22c55e)]" />Printed
              </button>
            </div>
          )}
          {!hideStats && (
          <div className="grid grid-cols-2 gap-3 rounded-[12px] bg-card p-3 desk:grid-cols-4">
            {tile(Clock, stats?.estimated_time || "–", "Time")}
            {tile(Weight, g != null && g !== "" ? `${g} g` : "–", "Filament")}
            {tile(Ruler, stats?.length_m != null ? `${stats.length_m} m` : "–", "Length")}
            {tile(Layers, String(n), "Layers")}
          </div>
          )}
          <div className="flex items-center justify-between gap-2">
            <p className="num flex min-w-0 items-center gap-3 text-sm font-semibold whitespace-nowrap">
              <Meta icon={Layers} label="Layer">{`${layer} / ${n}`}</Meta>
              <Meta icon={ArrowUpToLine} label="Height">{`${z} mm`}</Meta>
            </p>
            <button type="button" aria-pressed={showPath} className={`flex min-h-11 shrink-0 items-center gap-2 rounded-full px-4 text-sm font-semibold ${showPath ? "bg-red-900/60 text-fg" : "bg-raised text-muted"}`}
              onClick={() => { setShowPath(!showPath); if (showPath) { setPlaying(false); setPath(1); } }}>
              <Route {...ICON_SM} />Path
            </button>
          </div>
          <div className="flex items-center gap-3">
            <button type="button" className={round} aria-label="Previous layer" disabled={layer <= 1} onClick={() => go(layer - 1)}><Minus {...ICON_SM} /></button>
            <input type="range" aria-label="Layer" className="h-11 flex-1 accent-accent" min={1} max={n} value={layer} onChange={(e) => go(Number(e.target.value))} />
            <button type="button" className={round} aria-label="Next layer" disabled={layer >= n} onClick={() => go(layer + 1)}><Plus {...ICON_SM} /></button>
          </div>
          {showPath && (
            <div className="flex items-center gap-3">
              <button type="button" className={round} aria-label={playing ? "Pause" : "Play"} onClick={() => { if (!playing) setFollowing(false); setPlaying(!playing); }}>
                {playing ? <Pause {...ICON_SM} /> : <Play {...ICON_SM} />}
              </button>
              <input type="range" aria-label="Path" className="h-11 flex-1 accent-accent" min={0} max={100} value={Math.round(path * 100)}
                onChange={(e) => { setPlaying(false); setPath(Number(e.target.value) / 100); }} />
              <span className="num w-12 text-right text-sm text-muted">{Math.round(path * 100)}%</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
