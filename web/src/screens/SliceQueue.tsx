import { useState } from "react";
import { Box, LoaderCircle, Scissors, X } from "lucide-react";
import { EmptyState, SkeletonList } from "../components/feedback";
import { stageText } from "../components/Slicing";
import { BackButton, Banner, Button, ICON, ICON_SM } from "../components/ui";
import { cancelSlice, type ActiveSlice, type CombineJob } from "../library";
import { useToast } from "../toast";

const asRow = (s: ActiveSlice) => ({ status: s.status, live: s.live }) as Parameters<typeof stageText>[0];

function Thumb({ s }: { s: { model_id: string; plate: number } }) {
  const [broken, setBroken] = useState(false);
  if (broken) return <div className="grid h-14 w-14 shrink-0 place-items-center rounded-[12px] bg-raised text-faint"><Box {...ICON} /></div>;
  return <img src={`/api/library/models/${s.model_id}/plates/${s.plate}/thumbnail`} alt="" loading="lazy" onError={() => setBroken(true)}
    className="h-14 w-14 shrink-0 rounded-[12px] bg-raised object-contain" />;
}

/** What is slicing and what waits, with a way to drop any of it. Opened from the banner on the Library tab (#library/queue). */
export function SliceQueue({ rows, combining = [], onChanged, onBack, onOpenModel }: {
  rows: ActiveSlice[] | null; combining?: CombineJob[]; onChanged: () => void; onBack: () => void; onOpenModel: (id: string) => void;
}) {
  const toast = useToast();
  const count = (rows?.length ?? 0) + combining.length;
  const [busy, setBusy] = useState<string[]>([]);
  const [error, setError] = useState("");

  async function cancel(ids: string[]) {
    setError(""); setBusy((b) => [...b, ...ids]);
    try {
      // the waiting ones first, so the next job cannot start while we are dropping the rest
      for (const id of [...ids].reverse()) await cancelSlice(id);
      toast(ids.length > 1 ? "Slicing cancelled" : "Slice cancelled");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy((b) => b.filter((x) => !ids.includes(x)));
      onChanged();
    }
  }

  return (
    <section aria-label="Slicing queue" className="space-y-4 pb-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1">
          <BackButton onClick={onBack} />
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Slicing queue</h1>
            <p className="num mt-0.5 text-xs font-medium text-muted">{rows ? (count ? `${count} in the queue` : "Queue is empty") : "Loading…"}</p>
          </div>
        </div>
        {rows && rows.length > 1 && <Button kind="danger" onClick={() => void cancel(rows.map((r) => r.id))} disabled={busy.length > 0}>Cancel all</Button>}
      </div>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {rows === null && <SkeletonList rows={2} />}
      {rows && count === 0 && <EmptyState icon={<Scissors {...ICON} size={32} />} title="Nothing slicing" hint="Slices and combines you start show up here while they run." />}
      <ul className="space-y-3">
        {combining.map((j) => (
          <li key={j.id} className="flex items-center gap-3 rounded-[20px] bg-card p-3">
            <Thumb s={j} />
            <div className="min-w-0 flex-1">
              <span className="line-clamp-2 text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{j.name}</span>
              <span className="num mt-0.5 block text-xs text-muted">{`${j.plates} plates · ${j.running ? "Combining…" : "Waiting"}`}</span>
            </div>
            {j.running && <LoaderCircle {...ICON_SM} aria-hidden className="mr-3 shrink-0 animate-spin text-accent" />}
          </li>
        ))}
        {rows?.map((s) => {
          const running = s.live.queue_pos == null;
          const pct = Math.round(s.live.progress * 100);
          return (
            <li key={s.id} className="rounded-[20px] bg-card p-3">
              <div className="flex items-center gap-3">
                <Thumb s={s} />
                <button type="button" aria-label={`Open ${s.model_name}`} onClick={() => onOpenModel(s.model_id)} className="min-w-0 flex-1 text-left">
                  <span className="line-clamp-2 text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{s.model_name}</span>
                  <span className="num mt-0.5 block text-xs text-muted">Plate {s.plate} · {stageText(asRow(s))}{running && s.live.stage === "slicing" ? ` · ${pct}%` : ""}</span>
                </button>
                <button type="button" aria-label={`Cancel slicing ${s.model_name}`} disabled={busy.includes(s.id)} onClick={() => void cancel([s.id])}
                  className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised text-muted active:bg-white/10 disabled:opacity-40"><X {...ICON_SM} /></button>
              </div>
              {running && (
                <div role="progressbar" aria-label={`Progress of ${s.model_name}`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}
                  className="mt-3 h-1.5 overflow-hidden rounded-full bg-white/10">
                  <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${Math.max(pct, 3)}%` }} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
