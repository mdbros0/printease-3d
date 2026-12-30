import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import { Banner, Button, FIELD, Sheet } from "../components/ui";
import { listModels, type Model } from "../library";

/** Tick library models to put on this plate. Files from the same design page are listed first.
 *  Multicolour ones are refused by the server when added. */
export function AddModelSheet({ open, busy, error, current, onPlate = [], onAdd, onClose }: {
  open: boolean; busy?: boolean; error?: string; current?: { id: string; source_url: string | null }; onPlate?: string[];
  onAdd: (models: Model[]) => void; onClose: () => void;
}) {
  const [models, setModels] = useState<Model[] | null>(null);
  const [q, setQ] = useState("");
  const [failed, setFailed] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => {
    if (!open) { setPicked([]); return; }
    let live = true;
    listModels().then((m) => live && setModels(m.filter((x) => x.status === "ready")), (e: Error) => live && setFailed(e.message));
    return () => { live = false; };
  }, [open]);
  if (!open) return null;
  const shown = (models ?? []).filter((m) => !onPlate.includes(m.id) && m.name.toLowerCase().includes(q.trim().toLowerCase()));
  const sameDesign = current?.source_url ? shown.filter((m) => m.source_url === current.source_url && m.id !== current.id) : [];
  const others = shown.filter((m) => !sameDesign.includes(m));
  const chosen = (models ?? []).filter((m) => picked.includes(m.id) && !onPlate.includes(m.id));
  const tick = (id: string) => setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  const row = (m: Model) => {
    const on = picked.includes(m.id);
    return (
      <li key={m.id}>
        <button type="button" disabled={busy} aria-pressed={on} onClick={() => tick(m.id)}
          className={`flex min-h-14 w-full items-center gap-3 rounded-[16px] bg-raised/50 px-3 text-left disabled:opacity-40 ${on ? "ring-1 ring-accent" : ""}`}>
          <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full border ${on ? "border-accent bg-accent text-black" : "border-white/30"}`}>
            {on && <Check size={14} aria-hidden="true" />}
          </span>
          <span className="min-w-0 flex-1 truncate text-sm font-semibold">{m.name}</span>
        </button>
      </li>
    );
  };
  return (
    <Sheet side over label="Add model to this plate" title="Add model to this plate" onClose={onClose}
      pinned={(<>
        <p className="text-sm text-muted">One-colour models only. Each joins this plate as one piece and the plate is arranged again.</p>
        <input aria-label="Search models" placeholder="Search your library" value={q} onChange={(e) => setQ(e.target.value)} className={FIELD} />
        {(error || failed) && <Banner kind="error" role="alert">{error || failed}</Banner>}
      </>)}
      footer={(
        <Button kind="primary" className="w-full" disabled={busy || chosen.length === 0} onClick={() => onAdd(chosen)}>
          {busy ? "Adding…" : chosen.length ? `Add ${chosen.length}` : "Add"}
        </Button>
      )}>
        <ul className="space-y-2">
          {models === null && !failed && <li className="text-sm text-muted">Loading…</li>}
          {models !== null && shown.length === 0 && <li className="text-sm text-muted">No models match.</li>}
          {sameDesign.length > 0 && (
            <li className="flex items-center justify-between gap-3">
              <span className="text-xs font-semibold text-muted">From the same design</span>
              <Button onClick={() => setPicked((cur) => [...new Set([...cur, ...sameDesign.map((m) => m.id)])])} disabled={busy}>Select all</Button>
            </li>
          )}
          {sameDesign.map(row)}
          {sameDesign.length > 0 && others.length > 0 && <li className="pt-2 text-xs font-semibold text-muted">Your library</li>}
          {others.map(row)}
        </ul>
    </Sheet>
  );
}
