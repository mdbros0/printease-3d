import { useEffect, useRef, useState } from "react";
import { Button } from "./ui";
import type { SliceRow } from "../library";

const ORDER = ["queued", "preparing", "slicing", "checking", "preview"];
const SHORT: Record<string, string> = { preparing: "Prepare", slicing: "Slice", checking: "Check", preview: "Preview" };
const STAGES: Record<string, string> = {
  preparing: "Preparing the model", slicing: "Slicing", checking: "Checking the result", preview: "Building the preview",
};

export function stageText(row: SliceRow): string {
  const live = row.live;
  const stage = live?.stage ?? (row.status === "queued" ? "queued" : "slicing");
  if (stage === "queued") return live?.queue_pos != null ? `Waiting (${live.queue_pos} ahead)` : "Waiting";
  return STAGES[stage] ?? "Slicing";
}

const clock = (s: number) => (s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);

/** Seconds since this screen appeared, and how long the progress bar has stood still. */
function useTimers(progress: number, stage: string) {
  const [now, setNow] = useState(() => Date.now());
  const t0 = useRef(Date.now());
  const moved = useRef({ at: Date.now(), key: "" });
  const key = `${stage}:${progress}`;
  if (moved.current.key !== key) moved.current = { at: Date.now(), key };
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  return { elapsed: (now - t0.current) / 1000, still: (now - moved.current.at) / 1000 };
}

export function Slicing({ row, onCancel }: { row: SliceRow; onCancel: () => void }) {
  const progress = Math.min(1, Math.max(0, row.live?.progress ?? 0));
  const eta = row.live?.eta_s ?? null;
  const stage = row.live?.stage ?? (row.status === "queued" ? "queued" : "slicing");
  const at = Math.max(0, ORDER.indexOf(stage));
  const { elapsed, still } = useTimers(progress, stage);
  const working = stage !== "queued" && still > 4;
  return (
    <div className="space-y-4 rounded-[16px] bg-card p-4" role="status" aria-live="polite">
      <div className="space-y-2">
        <p className="text-sm font-semibold">{stageText(row)}</p>
        <ol className="flex gap-2 text-xs" aria-label="Steps">
          {ORDER.slice(1).map((st, i) => (
            <li key={st} className={`flex-1 rounded-full px-2 py-1 text-center ${i + 1 < at ? "bg-accent/20 text-accent" : i + 1 === at ? "bg-accent text-black font-semibold" : "bg-raised text-faint"}`}>{SHORT[st]}</li>
          ))}
        </ol>
        <div role="progressbar" aria-label="Slicing progress" aria-valuemin={0} aria-valuemax={1} aria-valuenow={progress}
          aria-valuetext={`${Math.round(progress * 100)}%`} className="h-2 overflow-hidden rounded-full bg-raised">
          <div className={`h-full bg-accent transition-[width] duration-500 ${working ? "animate-pulse" : ""}`} style={{ width: `${Math.max(progress, stage === "queued" ? 0 : 0.03) * 100}%` }} />
        </div>
        <p className="num flex justify-between text-xs text-muted">
          <span>{stage === "queued" ? "Waiting for the slicer" : `${Math.round(progress * 100)}% · ${clock(elapsed)} so far`}</span>
          {eta != null && <span>{eta >= 1 ? `about ${clock(eta)} left` : "almost done"}</span>}
        </p>
        {working && <p className="text-xs text-faint">Still working. Big or detailed models can take a few minutes.</p>}
      </div>
      <Button onClick={onCancel} className="w-full">Cancel</Button>
    </div>
  );
}
