import { useSyncExternalStore } from "react";

/** Shared state for the floating camera mini-player. `fullCount` is how many full camera views are
 *  mounted: while one is, the mini-player stays hidden so the page never holds two streams. */
let isOpen = false;
let fullCount = 0;
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());
const snap = () => `${isOpen}:${fullCount}`;

export const miniCamera = {
  open() { isOpen = true; emit(); },
  close() { isOpen = false; emit(); },
  /** a full camera view mounted; returns the unmount callback */
  fullShown() { fullCount++; emit(); return () => { fullCount--; emit(); }; },
};

export function useMiniCamera(): { open: boolean; fullShown: boolean } {
  const s = useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, snap);
  const [o, n] = s.split(":");
  return { open: o === "true", fullShown: Number(n) > 0 };
}
