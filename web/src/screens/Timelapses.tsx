import { useCallback, useEffect, useState } from "react";
import { Clapperboard, Download, Play, Share2 } from "lucide-react";
import { api } from "../api";
import { cleanName, dateTime12 } from "../format";
import { Banner, Button, ICON_SM } from "../components/ui";

interface Timelapse {
  name: string; task_name: string | null; begin_time: number | null; end_time: number | null;
  size: number | null; duration: number | null; ready: boolean; status?: number | null;
}

export function Timelapses() {
  const [items, setItems] = useState<Timelapse[] | null>(null);
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState<string | null>(null);
  const [building, setBuilding] = useState<string | null>(null);

  const load = useCallback(() => api<Timelapse[]>("/api/timelapses").then(
    (t) => { const sorted = [...t].sort((a, b) => (b.begin_time ?? 0) - (a.begin_time ?? 0)); setItems(sorted); return sorted; },
    (e: Error) => { setError(e.message); return null; }), []);
  useEffect(() => { void load(); }, [load]);

  /** Ask the printer to build the video from its recorded frames (no Export press on the printer), then wait for it to appear. */
  async function make(t: Timelapse) {
    setBuilding(t.name); setError("");
    try {
      await api(`/api/timelapses/${encodeURIComponent(t.name)}/render`, { method: "POST" });
      for (let i = 0; i < 24; i++) {
        await new Promise((r) => setTimeout(r, 5000));
        const list = await load();
        if (list?.find((x) => x.name === t.name)?.ready) return;
      }
      setError("The printer is still building it. Check again in a minute.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBuilding(null);
    }
  }

  async function share(t: Timelapse) {
    try {
      const blob = await (await fetch(url(t))).blob();
      const file = new File([blob], t.name, { type: "video/mp4" });
      if (navigator.canShare?.({ files: [file] })) await navigator.share({ files: [file], title: t.task_name ?? t.name });
    } catch (e) {
      if ((e as Error).name !== "AbortError") setError((e as Error).message);
    }
  }

  const btn = "grid h-11 w-11 place-items-center rounded-[12px] bg-raised text-fg";
  return (
    <div className="space-y-3">
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {items === null && !error && <p className="py-4 text-center text-sm text-muted">Loading…</p>}
      {items?.length === 0 && <p className="rounded-[20px] bg-card p-4 text-sm text-muted">No timelapses yet. Turn on Timelapse when starting a print.</p>}
      <ul className="space-y-3">
        {items?.map((t) => {
          const label = t.task_name ?? t.name;
          return (
            <li key={t.name} className="rounded-[20px] bg-card p-3 pl-4">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold">{cleanName(label)}</p>
                  <p className="num mt-0.5 text-xs text-muted">
                    {t.begin_time ? dateTime12(new Date(t.begin_time * 1000)) : ""}
                    {t.size ? ` · ${(t.size / 1e6).toFixed(1)} MB` : ""}
                  </p>
                </div>
                {t.ready ? (
                  <div className="flex shrink-0 gap-2">
                    <button aria-label={`Play ${label}`} onClick={() => setPlaying(playing === t.name ? null : t.name)} className={btn}><Play {...ICON_SM} /></button>
                    <a aria-label={`Download ${label}`} href={url(t)} download={t.name} className={btn}><Download {...ICON_SM} /></a>
                    {"share" in navigator && (
                      <button aria-label={`Share ${label}`} onClick={() => share(t)} className={btn}><Share2 {...ICON_SM} /></button>
                    )}
                  </div>
                ) : (
                  <Button kind="primary" onClick={() => void make(t)} disabled={building !== null} label={`Make the video of ${label}`} className="shrink-0">
                    <Clapperboard {...ICON_SM} />{building === t.name ? "Building…" : "Make video"}
                  </Button>
                )}
              </div>
              {playing === t.name && <video src={url(t)} controls autoPlay playsInline className="mt-3 w-full rounded-[12px]" />}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const url = (t: Timelapse) => `/api/timelapses/${encodeURIComponent(t.name)}`;
