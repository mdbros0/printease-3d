import { useEffect, useState } from "react";

/** Desktop layout from this width up; below it the phone layout. Matches the `desk:` breakpoint. */
export const DESK_QUERY = "(min-width: 1100px)";

const query = () => (typeof window.matchMedia === "function" ? window.matchMedia(DESK_QUERY) : null);

export function useDesktop(): boolean {
  const [on, setOn] = useState(() => query()?.matches ?? false);
  useEffect(() => {
    const mq = query();
    if (!mq) return;
    const change = (e: { matches: boolean }) => setOn(e.matches);
    setOn(mq.matches);
    mq.addEventListener("change", change);
    return () => mq.removeEventListener("change", change);
  }, []);
  return on;
}
