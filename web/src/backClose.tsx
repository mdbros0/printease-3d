import { useEffect, useRef } from "react";

let depth = 0; // how many overlays currently hold a history entry

/** While mounted, the browser/Android Back button calls `close` instead of leaving the screen.
 *  Each layer pushes one history entry (same URL) and removes it again if it closes another way. */
export function useBackClose(close: () => void) {
  const fn = useRef(close);
  fn.current = close;
  useEffect(() => {
    const mine = ++depth;
    history.pushState({ ...(history.state ?? {}), bc: mine }, "");
    let done = false;
    const onPop = () => {
      const cur = (history.state as { bc?: number } | null)?.bc ?? 0;
      if (cur < mine && !done) { done = true; fn.current(); }
    };
    window.addEventListener("popstate", onPop);
    return () => {
      window.removeEventListener("popstate", onPop);
      if (depth === mine) depth = mine - 1;
      if (!done) setTimeout(() => { if ((history.state as { bc?: number } | null)?.bc === mine) history.back(); }, 0);
    };
  }, []);
}

/** Render while a full-screen layer is open so Back closes it. */
export function BackLayer({ onClose }: { onClose: () => void }) {
  useBackClose(onClose);
  return null;
}

const escapes: (() => void)[] = [];

/** While mounted, Esc on a keyboard calls `close`; with several layers open only the top one closes. */
export function useEscape(close: () => void) {
  const fn = useRef(close);
  fn.current = close;
  useEffect(() => {
    const mine = () => fn.current();
    escapes.push(mine);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && escapes[escapes.length - 1] === mine) { e.preventDefault(); mine(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); escapes.splice(escapes.indexOf(mine), 1); };
  }, []);
}
