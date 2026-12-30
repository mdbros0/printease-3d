import { useCallback, useEffect, useRef, useState } from "react";
import { listActiveSlices, listCombining, type ActiveSlice, type CombineJob } from "./library";

const POLL_MS = 3000;

/** The slicing queue and the combines, refreshed every few seconds while the app is on screen. A failed poll keeps the
 *  last list. `onCombined` is called when a combine has ended (its model may be new in the library). */
export function useSliceQueue(onCombined: () => void) {
  const [rows, setRows] = useState<ActiveSlice[] | null>(null);
  const [combining, setCombining] = useState<CombineJob[]>([]);
  const ended = useRef(onCombined); ended.current = onCombined;
  const known = useRef<string[]>([]);
  const refresh = useCallback(() => Promise.all([
    listActiveSlices().then(setRows, () => {}),
    listCombining().then((jobs) => {
      if (!Array.isArray(jobs)) return;
      setCombining(jobs);
      const ids = jobs.map((j) => j.id);
      const gone = known.current.some((id) => !ids.includes(id));
      known.current = ids;
      if (gone) ended.current();
    }, () => {}),
  ]), []);
  useEffect(() => {
    void refresh();
    const tick = () => { if (document.visibilityState === "visible") void refresh(); };
    const t = setInterval(tick, POLL_MS);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", tick); };
  }, [refresh]);
  return { rows, combining, refresh };
}
