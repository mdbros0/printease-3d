import { useEffect, useRef, useState } from "react";
import type { PrinterState } from "./types";

const MAX_DELAY_MS = 30_000;
const SHOW_RECONNECTING_MS = 5_000;
const REFUSED_BEFORE_OPEN = 3; // closes without ever opening: probably logged out

/** Live printer state over /ws; reconnects with backoff (1 s, 2 s, 4 s … 30 s). */
export function useStatus(onUnauthorized?: () => void) {
  const [status, setStatus] = useState<PrinterState | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const cb = useRef(onUnauthorized);
  cb.current = onUnauthorized;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let delay = 1000;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let banner: ReturnType<typeof setTimeout> | undefined;
    let everOpened = false;
    let refused = 0;
    let stopped = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${location.host}/ws`);
      ws.onopen = () => { everOpened = true; refused = 0; delay = 1000; };
      ws.onmessage = (e) => {
        clearTimeout(banner);
        banner = undefined;
        setReconnecting(false);
        setStatus(JSON.parse(e.data));
      };
      ws.onclose = () => {
        if (stopped) return;
        if (!everOpened && ++refused >= REFUSED_BEFORE_OPEN) cb.current?.();
        everOpened = false;
        if (banner === undefined) banner = setTimeout(() => setReconnecting(true), SHOW_RECONNECTING_MS);
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, MAX_DELAY_MS);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearTimeout(banner);
      ws?.close();
    };
  }, []);

  return { status, reconnecting };
}
