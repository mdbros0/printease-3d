/** A new app version waiting in the service worker: who wants to know, and how to switch to it. */
type Apply = () => void;
let waiting: Apply | null = null;
const subs = new Set<(apply: Apply | null) => void>();

export const updates = {
  ready(apply: Apply) { waiting = apply; subs.forEach((f) => f(apply)); },
  current: () => waiting,
  subscribe(f: (apply: Apply | null) => void) { subs.add(f); return () => { subs.delete(f); }; },
};
