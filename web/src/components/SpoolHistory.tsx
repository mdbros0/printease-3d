import { useEffect, useState } from "react";
import { api } from "../api";
import { cleanName, dateTime12 } from "../format";
import type { Spool } from "../spools";
import { ChevronRight } from "lucide-react";
import { Banner, ICON_SM, Sheet } from "./ui";

interface Use { id: number; name: string; started: string; result: string; grams: number }
const RESULT: Record<string, string> = { completed: "Done", cancelled: "Cancelled", printing: "Printing" };

/** The prints that drew filament from one spool, newest first. */
export function SpoolHistory({ spool, onClose }: { spool: Spool; onClose: () => void }) {
  const [rows, setRows] = useState<Use[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Use[]>(`/api/spools/${spool.id}/history`).then(setRows, (e: Error) => setError(e.message));
  }, [spool.id]);
  const total = (rows ?? []).reduce((n, r) => n + r.grams, 0);
  return (
    <Sheet label={`${spool.name} history`} title={spool.name} onClose={onClose}
      lead={<span className="h-8 w-8 shrink-0 rounded-full ring-1 ring-white/10" style={{ background: spool.colour }} />}
      sub={<span className="num">{`${Math.round(spool.remaining_g)} / ${Math.round(spool.start_g)} g left${rows?.length ? ` · ${Math.round(total)} g in ${rows.length} ${rows.length === 1 ? "print" : "prints"}` : ""}`}</span>}>
        {error && <div className="mt-3"><Banner kind="error" role="alert">{error}</Banner></div>}
        {rows === null && !error && <p className="py-6 text-center text-sm text-muted">Loading…</p>}
        {rows?.length === 0 && <p className="py-6 text-center text-sm text-muted">No prints have used this spool yet.</p>}
        <ul className="space-y-2">
          {rows?.map((r) => (
            <li key={r.id}>
              <a href={`#library/history/${r.id}`} onClick={onClose} aria-label={`Open print ${r.name}`}
                className="flex items-center gap-3 rounded-[12px] bg-raised px-3 py-2 active:bg-white/10">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{cleanName(r.name)}</p>
                <p className="num text-xs text-muted">{`${dateTime12(new Date(r.started))} · ${RESULT[r.result] ?? "Unknown"}`}</p>
              </div>
              <span className="num text-sm font-semibold">{`${Math.round(r.grams * 10) / 10} g`}</span>
              <ChevronRight {...ICON_SM} className="text-faint" />
              </a>
            </li>
          ))}
        </ul>
    </Sheet>
  );
}
