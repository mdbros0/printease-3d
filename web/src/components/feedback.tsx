import { useEffect, useRef, useState, type ReactNode } from "react";
import { Printer } from "lucide-react";
import { cleanName, duration } from "../format";
import { visibleInterval } from "../visibleInterval";
import type { PrinterState } from "../types";
import { ICON, ICON_SM } from "./ui";

/** Grey shimmering bars standing in for a list while it loads. */
export function SkeletonList({ rows = 3, tall = false }: { rows?: number; tall?: boolean }) {
  return (
    <div aria-busy="true" aria-label="Loading" role="status" className="space-y-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className={`skeleton rounded-[20px] ${tall ? "h-28" : "h-20"}`} />
      ))}
      <span className="sr-only">Loading…</span>
    </div>
  );
}

/** A friendly blank state with one clear next step. */
export function EmptyState({ icon, title, hint, action }: { icon: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <span className="grid h-20 w-20 place-items-center rounded-full bg-raised text-faint ring-8 ring-raised/40">{icon}</span>
      <p className="text-base font-semibold">{title}</p>
      {hint && <p className="max-w-xs text-sm text-muted">{hint}</p>}
      {action}
    </div>
  );
}

const SMALL_AFTER = 40;   // px scrolled before the bar shrinks

/** A floating pill at the top of every screen except the printer's own while a print runs. */
export function MiniStatus({ status, onOpen }: { status: PrinterState | null; onOpen: () => void }) {
  const [small, setSmall] = useState(false);
  useEffect(() => {
    const look = () => setSmall(window.scrollY > SMALL_AFTER);
    look();
    window.addEventListener("scroll", look, { passive: true });
    return () => window.removeEventListener("scroll", look);
  }, []);
  if (!status || !status.online || (status.state !== "printing" && status.state !== "paused")) return null;
  const pct = Math.round(status.progress ?? 0);
  const paused = status.state === "paused";
  const time = `${pct}%${status.remaining_s != null ? ` · ${duration(status.remaining_s)} left` : ""}`;
  return (
    // always the same room, so the page does not jump while the bar shrinks
    <div data-testid="mini-status" className="pointer-events-none sticky top-2 z-20 mx-4 my-2 h-14">
      <button type="button" onClick={onOpen} aria-label="Open printer"
        className={`pointer-events-auto relative mx-auto flex items-center overflow-hidden rounded-full bg-[#1c1c1f]/95 text-left shadow-lg shadow-black/40 ring-1 ring-white/10 backdrop-blur ${small ? "min-h-9 w-fit gap-2 px-4" : "h-14 w-full max-w-xl gap-3 px-4"}`}>
        <Printer {...(small ? ICON_SM : ICON)} className={paused ? "text-warn" : "text-accent"} aria-hidden="true" />
        {small
          ? <span className="num text-xs font-semibold">{paused ? `Paused · ${time}` : time}</span>
          : <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-semibold">{[paused ? "Paused" : "Printing", cleanName(status.filename)].filter(Boolean).join(" · ")}</span>
            <span className="num block text-xs text-muted">{time}</span>
          </span>}
        <span className="absolute inset-x-0 bottom-0 h-0.5 bg-white/10">
          <span className={`block h-full ${paused ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
        </span>
      </button>
    </div>
  );
}

/** Pull down from the top of the page to run `onRefresh` (touch screens). */
export function PullToRefresh({ onRefresh, children }: { onRefresh: () => Promise<unknown> | void; children: ReactNode }) {
  const [pull, setPull] = useState(0);
  const [busy, setBusy] = useState(false);
  const start = useRef<number | null>(null);
  const LIMIT = 70;
  return (
    <div
      onTouchStart={(e) => {
        // only at the very top: the window and every scrolling box the finger is in must be scrolled to 0
        let el = e.target as HTMLElement | null, atTop = window.scrollY <= 0 && document.documentElement.scrollTop <= 0;
        for (; el && atTop; el = el.parentElement) if (el.scrollTop > 0) atTop = false;
        start.current = atTop && !busy ? e.touches[0].clientY : null;
      }}
      onTouchMove={(e) => {
        if (start.current == null) return;
        const dy = e.touches[0].clientY - start.current;
        setPull(dy > 0 ? Math.min(dy * 0.5, LIMIT + 20) : 0);
      }}
      onTouchEnd={async () => {
        const go = pull >= LIMIT;
        start.current = null;
        setPull(0);
        if (!go) return;
        setBusy(true);
        try { await onRefresh(); } finally { setBusy(false); }
      }}>
      <div aria-hidden="true" className="flex items-end justify-center overflow-hidden text-xs font-medium text-muted transition-[height] duration-150"
        style={{ height: busy ? 36 : pull }}>
        <span className="pb-2">{busy ? "Refreshing…" : pull >= LIMIT ? "Release to refresh" : pull > 12 ? "Pull to refresh" : ""}</span>
      </div>
      {children}
    </div>
  );
}

/** Calls `fn` now and then every `ms` (used to keep a list fresh while the page is open). */
export function usePoll(fn: () => void, ms: number) {
  const f = useRef(fn); f.current = fn;
  useEffect(() => visibleInterval(() => f.current(), ms), [ms]);
}
