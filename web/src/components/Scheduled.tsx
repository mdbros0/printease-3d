import type { ScheduledJob } from "../scheduled";
import { useCallback, useEffect, useState } from "react";
import { AlarmClock, CircleAlert } from "lucide-react";
import { Banner, Button, ICON_SM } from "./ui";
import { cleanName, clock12 } from "../format";
import { cancelScheduled, getScheduled, HEAT_UP_MS, type ScheduledData } from "../scheduled";

export const SCHEDULED_CHANGED = "printhub:scheduled";
// a Print later job names its model until it is sent; a file already on the printer goes by its file name
const name = (p: ScheduledJob["payload"]) => p.name ?? (cleanName(p.filename) || "The print");

/** Printer tab: the print scheduled to start later, with Cancel; or why the last one didn't start. */
export function ScheduledCard({ printSeconds, printerState }: { printSeconds?: number | null; printerState?: string }) {
  const [data, setData] = useState<ScheduledData | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { setError(""); getScheduled().then((d) => setData(d && "recent" in d ? d : null), () => {}); }, []);
  useEffect(() => {
    window.addEventListener(SCHEDULED_CHANGED, load);
    return () => window.removeEventListener(SCHEDULED_CHANGED, load);
  }, [load]);
  // once per printer-state change: a job that started or failed leaves the card
  useEffect(load, [load, printerState]);
  if (!data) return null;
  const w = data.waiting;
  if (w) {
    const start = new Date(w.start_at);
    const finish = w.finish_at ? new Date(w.finish_at) : printSeconds ? new Date(start.getTime() + printSeconds * 1000 + HEAT_UP_MS) : null;
    return (
      <section aria-label="Scheduled print" className="flex items-center gap-3 rounded-[20px] bg-card p-4">
        <AlarmClock {...ICON_SM} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">{`${name(w.payload)} starts at ${clock12(start)}`}</p>
          {finish && <p className="text-xs text-muted">{`finishes ~${clock12(finish)} · keep the bed clear`}</p>}
          {error && <Banner kind="error" role="alert">{error}</Banner>}
        </div>
        <Button kind="danger" label="Cancel scheduled print"
          onClick={() => void cancelScheduled(w.id).then(load, (e: Error) => setError(e.message))}>Cancel</Button>
      </section>
    );
  }
  const last = data.recent[0];
  if (last?.state === "failed" && Date.now() - new Date(last.start_at).getTime() < 12 * 3600 * 1000) {
    return (
      <Banner kind="warn"><CircleAlert {...ICON_SM} className="mr-1 inline" />{`Scheduled ${name(last.payload)} didn't start: ${last.reason}`}</Banner>
    );
  }
  return null;
}
