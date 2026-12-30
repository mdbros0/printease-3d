import { useEffect, useRef, useState, type ReactNode } from "react";

/** Fires only after being held for `ms` (default 1.5 s): for actions that cannot be undone. */
export function HoldButton({ onHold, children, ms = 1500, disabled, className = "" }: {
  onHold: () => void; children: ReactNode; ms?: number; disabled?: boolean; className?: string;
}) {
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const [holding, setHolding] = useState(false);
  useEffect(() => () => clearTimeout(timer.current), []);

  const start = () => {
    if (disabled || timer.current) return;
    setHolding(true);
    timer.current = setTimeout(() => {
      timer.current = undefined;
      setHolding(false);
      onHold();
    }, ms);
  };
  const stop = () => {
    clearTimeout(timer.current);
    timer.current = undefined;
    setHolding(false);
  };

  return (
    <button type="button" disabled={disabled}
      onPointerDown={start} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop}
      onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } }}
      onKeyUp={stop} onContextMenu={(e) => e.preventDefault()}
      className={`relative flex min-h-11 w-full select-none items-center justify-center overflow-hidden rounded-[12px] bg-red-500/15 text-sm font-semibold text-danger disabled:opacity-40 ${className}`}>
      <span aria-hidden="true" className="absolute inset-y-0 left-0 bg-red-500/30"
        style={{ width: holding ? "100%" : "0%", transition: holding ? `width ${ms}ms linear` : "none" }} />
      <span className="relative flex items-center gap-2">{children}</span>
    </button>
  );
}
