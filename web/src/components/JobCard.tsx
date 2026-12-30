import { useEffect, useState } from "react";
import { CalendarClock, ChevronRight, Box, CircleCheck, Clock, Layers, Pause, Play, Square, Weight, WifiOff } from "lucide-react";
import { api, control } from "../api";
import { visibleInterval } from "../visibleInterval";
import { activity, cleanName, colourName, duration, finishClock, titleCase } from "../format";
import type { PrinterState } from "../types";
import { ConfirmSheet } from "./ConfirmSheet";
import { HoldButton } from "./HoldButton";
import { ObjectMap } from "./ObjectMap";
import { ToolpathPreview } from "./ToolpathPreview";
import { Button, ICON, ICON_SM, Meta } from "./ui";

function Thumb({ src }: { src: string | null }) {
  const [broken, setBroken] = useState(false);
  if (!src || broken)
    return <div data-testid="thumb-placeholder" className="flex h-16 w-16 shrink-0 items-center justify-center rounded-[12px] bg-raised text-faint"><Box {...ICON} /></div>;
  return <img src={src} alt="Thumbnail" onError={() => setBroken(true)} className="h-16 w-16 shrink-0 rounded-[12px] bg-raised object-contain" />;
}

export function JobCard({ status, onOpenFiles, onError }: {
  status: PrinterState; onOpenFiles: () => void; onError?: (m: string) => void;
}) {
  const [confirm, setConfirm] = useState<"pause" | "resume" | null>(null);
  const [usedG, setUsedG] = useState(0);
  const [panel, setPanel] = useState<"map" | "layers" | null>(null);
  const printing = status.online && (status.state === "printing" || status.state === "paused");
  useEffect(() => {
    if (!printing) { setUsedG(0); return; }
    let live = true;
    const poll = () => api<{ used_g?: number } | null>("/api/history/current").then(
      (c) => { if (live) setUsedG(c && Number.isFinite(c.used_g) ? c.used_g! : 0); }, () => {});
    poll();
    const stop = visibleInterval(poll, 10_000);
    return () => { live = false; stop(); };
  }, [printing]);
  const run = (a: string) => control(a).catch((e: Error) => onError?.(e.message));
  const card = "rounded-[20px] bg-card p-4";

  if (!status.online)
    return (
      <div className={`${card} flex items-center gap-3`}>
        <div className="flex h-16 w-16 items-center justify-center rounded-[12px] bg-raised text-faint"><WifiOff {...ICON} /></div>
        <div><p className="text-base font-semibold">Printer offline</p><p className="text-xs text-muted">Check that it is on and on Wi-Fi.</p></div>
      </div>
    );

  if (status.state === "printing" || status.state === "paused") {
    const slot = status.active_tray && status.canvas.find((s) => s.canvas_id === status.active_tray![0] && s.tray_id === status.active_tray![1]);
    const layer = status.layer != null ? `${status.layer}${status.total_layers ? ` / ${status.total_layers}` : ""}` : "";
    const act = activity(status);
    const pct = status.progress ?? 0;
    const used = usedG >= 0.5 ? `≈ ${Math.round(usedG)} g` : "";
    return (
      <div className={card}>
        <div className="flex gap-3">
          <Thumb src={status.thumbnail_url} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-base font-semibold" title={status.filename ?? undefined}>{cleanName(status.filename) || "Printing"}</p>
            {act !== "Printing" && <p className="mt-0.5 truncate text-xs text-muted">{act}</p>}
            <p className="num mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">
              {layer && <Meta icon={Layers} label="Layer">{layer}</Meta>}
              {used && <Meta icon={Weight} label="Filament used">{used}</Meta>}
              {slot && (
                <span className="inline-flex items-center gap-1 whitespace-nowrap" title={`Slot ${slot.tray_id + 1} ${colourName(slot.color)}`}>
                  <span data-testid="slot-swatch" aria-hidden="true" className="h-3 w-3 rounded-full border border-white/20" style={slot.color ? { backgroundColor: slot.color } : undefined} />
                  <span className="sr-only">Slot </span>{slot.tray_id + 1}<span className="sr-only"> {colourName(slot.color)}</span>
                </span>
              )}
            </p>
            <div className="mt-1 flex items-end justify-between gap-2">
              <span className="num text-[36px] leading-none font-bold tracking-tight">{pct}%</span>
              <span className="num flex flex-col items-end gap-0.5 text-xs leading-tight text-muted">
                {status.remaining_s != null && <Meta icon={Clock} label="Time left">{duration(status.remaining_s)}</Meta>}
                {status.finish_at && <Meta icon={CalendarClock} label="Done at">{finishClock(status.finish_at)}</Meta>}
              </span>
            </div>
          </div>
        </div>
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-line">
          <div className={`h-full rounded-full ${status.state === "paused" ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3">
          {status.state === "printing"
            ? <Button onClick={() => setConfirm("pause")}><Pause {...ICON_SM} />Pause</Button>
            : <Button onClick={() => setConfirm("resume")} kind="primary"><Play {...ICON_SM} />Resume</Button>}
          <HoldButton onHold={() => run("cancel")}><Square {...ICON_SM} />Hold to stop</HoldButton>
        </div>
        {status.filename && (
          <div className="mt-3">
            {panel !== "map" && (
              <div className="mb-2 flex gap-4">
                <button type="button" onClick={() => setPanel("map")} className="text-xs font-medium text-accent">Object map</button>
                {panel !== "layers" && <button type="button" onClick={() => setPanel("layers")} className="text-xs font-medium text-accent">Layers</button>}
              </div>
            )}
            {panel === "map" && <ObjectMap autoLoad url={`/api/files/${encodeURIComponent(status.filename)}/objects`} layer={status.layer} onClose={() => setPanel(null)} />}
            {panel === "layers" && (
              <div className="space-y-2">
                <div className="flex justify-end">
                  <button type="button" onClick={() => setPanel(null)} aria-label="Close layers" className="text-xs font-medium text-accent">Close</button>
                </div>
                <ToolpathPreview url={`/api/files/${encodeURIComponent(status.filename)}/toolpath`} colours={[]} initialMode="type"
                  live={{ layer: status.layer, total: status.total_layers }} hideStats />
              </div>
            )}

          </div>
        )}
        {confirm && (
          <ConfirmSheet title={confirm === "pause" ? "Pause the print?" : "Resume the print?"}
            confirmLabel={confirm === "pause" ? "Yes, pause" : "Yes, resume"}
            onCancel={() => setConfirm(null)} onConfirm={() => { const a = confirm; setConfirm(null); run(a); }} />
        )}
      </div>
    );
  }

  const idle = status.state === "idle";
  return (
    <div className={`${card} flex items-center gap-3`}>
      <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-[12px] bg-accent/10 text-accent"><CircleCheck {...ICON} /></div>
      <div className="min-w-0 flex-1">
        <p className="text-base font-semibold">{idle ? "Ready to print" : titleCase(status.state)}</p>
        <p className="truncate text-xs text-muted">{idle ? "Pick a file to start." : cleanName(status.filename)}</p>
      </div>
      {idle && (
        <Button kind="primary" onClick={onOpenFiles} label="Print" className="shrink-0 pr-3">Print<ChevronRight {...ICON_SM} /></Button>
      )}
    </div>
  );
}
