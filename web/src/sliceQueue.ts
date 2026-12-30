import { useCallback, useEffect, useState } from "react";
import { listActiveSlices, type ActiveSlice } from "./library";

const POLL_MS = 3000;

/** The slicing queue, refreshed every few seconds while the app is on screen. A failed poll keeps the last list. */
export function useSliceQueue() {
  const [rows, setRows] = useState<ActiveSlice[] | null>(null);
  const refresh = useCallback(() => listActiveSlices().then(setRows, () => {}), []);
  useEffect(() => {
    void refresh();
    const tick = () => { if (document.visibilityState === "visible") void refresh(); };
    const t = setInterval(tick, POLL_MS);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", tick); };
  }, [refresh]);
  return { rows, refresh };
}
