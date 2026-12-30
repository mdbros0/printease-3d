/** setInterval that only ticks while the page is visible, and ticks once when it becomes visible
 *  again (so a screen left in the background does not poll the laptop and the printer). */
export function visibleInterval(fn: () => void, ms: number): () => void {
  const tick = () => { if (document.visibilityState !== "hidden") fn(); };
  const t = setInterval(tick, ms);
  const onVis = () => { if (document.visibilityState !== "hidden") fn(); };
  document.addEventListener("visibilitychange", onVis);
  return () => { clearInterval(t); document.removeEventListener("visibilitychange", onVis); };
}
