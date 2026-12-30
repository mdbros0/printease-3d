import { useEffect, useRef, useState } from "react";
import { Check, ExternalLink, Upload } from "lucide-react";
import { api } from "../api";
import { Button, ICON_SM } from "../components/ui";

interface Pickup { here: boolean; watching: boolean; added: string[]; skipped: string[] }
const PATH = "/api/library/pickup";

/** The way that works for every site without an account here: download in your own browser. On the PC that runs the app
 *  the file is picked up from Downloads by itself; elsewhere it is chosen by hand (or shared to the app). */
export function DownloadByHand({ site, url, source, id, busy, onPick, onAdded }: {
  site: string; url: string; source: string; id: string; busy: boolean; onPick: (files: FileList | null) => void; onAdded: (ids: string[]) => void;
}) {
  const [p, setP] = useState<Pickup | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const started = useRef(false);
  useEffect(() => {
    api<Pickup>(PATH).then((r) => setP({ ...r, watching: false, added: [], skipped: [] }), () => {});
    return () => { if (started.current) void api(PATH, { method: "DELETE" }).catch(() => {}); };
  }, []);
  useEffect(() => {
    if (!p?.watching) return;
    const t = setTimeout(() => void api<Pickup>(PATH).then(setP, () => setP((c) => c && { ...c })), 1500);
    return () => clearTimeout(t);
  }, [p]);

  const here = !!p?.here;
  function open() {
    if (!here) return;
    started.current = true;
    api<Pickup>(PATH, { method: "POST", json: { source, model_id: id } }).then(setP, () => setP(null));
  }
  const n = p?.added.length ?? 0;
  return (
    <section aria-label="Download by hand" className="space-y-3 rounded-[20px] bg-card p-4 text-sm">
      <p className="font-semibold">Download it in your browser</p>
      <p className="text-muted">{here
        ? `Open ${site} and download the file. It is added to your library by itself.`
        : `Open ${site} and download the file, then choose it here. On a phone you can also tap Share and pick PrintEase 3D.`}</p>
      <div className="flex flex-col gap-2">
        <a href={url} target="_blank" rel="noreferrer" onClick={open} className={`flex min-h-11 items-center justify-center gap-2 rounded-[12px] px-4 font-semibold ${here ? "bg-accent text-black" : "bg-raised"}`}><ExternalLink {...ICON_SM} />Open {site}</a>
        <Button className="w-full" kind={here ? undefined : "primary"} disabled={busy} onClick={() => input.current?.click()}>
          <Upload {...ICON_SM} />{busy ? "Adding…" : "Choose files"}
        </Button>
      </div>
      {p?.watching && n === 0 && <p role="status" className="text-xs text-muted">Waiting for your download…</p>}
      {n > 0 && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2">
          <span className="flex items-center gap-2 text-accent"><Check {...ICON_SM} />Added {n} {n === 1 ? "file" : "files"}</span>
          <Button onClick={() => onAdded(p!.added)}>Show in library</Button>
        </div>
      )}
      {!!p?.skipped.length && <p role="alert" className="text-xs text-danger">Could not add {p.skipped.join(", ")}.</p>}
      <input ref={input} type="file" multiple accept=".stl,.3mf,.zip" aria-label="Choose downloaded files" className="sr-only"
        onChange={(e) => { onPick(e.target.files); }} />
    </section>
  );
}
