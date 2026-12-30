import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { ConfirmSheet } from "./ConfirmSheet";
import { Banner, Button, Chip } from "./ui";

interface Disk { total: number; used: number; free: number }
interface Candidate { filename: string; size: number | null; create_time: number }

const mb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);
const AGES = [30, 60, 90, 180];

/** Storage bar for the "On printer" list, with a dry-run clean-up: old files are listed first and only deleted on confirm. */
export function Storage({ reloadKey, onChanged, printing }: { reloadKey: number; onChanged: () => void; printing: boolean }) {
  const [disk, setDisk] = useState<Disk | null>(null);
  const [age, setAge] = useState(60);
  const [list, setList] = useState<Candidate[] | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const load = useCallback(() => { api<Disk>("/api/storage").then((d) => setDisk(typeof d?.total === "number" && d.total > 0 ? d : null), () => setDisk(null)); }, []);
  useEffect(load, [load, reloadKey]);

  async function preview(days: number) {
    setAge(days); setMsg("");
    try { setList(await api<Candidate[]>(`/api/files/cleanup?older_than_days=${days}`)); }
    catch (e) { setMsg((e as Error).message); }
  }

  async function run() {
    if (!list) return;
    setConfirm(false); setBusy(true);
    let gone = 0; const failed: string[] = [];
    for (const f of list) {  // one at a time: the printer answers each delete before the next
      try { await api(`/api/files/${encodeURIComponent(f.filename)}`, { method: "DELETE" }); gone++; }
      catch { failed.push(f.filename); }
    }
    // A reply alone is not proof: re-read the list and report anything the printer still shows.
    const left = await api<Candidate[]>(`/api/files/cleanup?older_than_days=${age}`).catch(() => []);
    const still = left.filter((l) => list.some((f) => f.filename === l.filename)).length;
    setMsg(`Deleted ${gone} of ${list.length}${failed.length || still ? `; ${Math.max(failed.length, still)} could not be removed` : ""}.`);
    setList(null); setBusy(false); load(); onChanged();
  }

  if (!disk) return null;
  const pct = Math.min(100, Math.round((disk.used / disk.total) * 100));
  return (
    <div className="rounded-[20px] bg-card p-4">
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-semibold">Printer storage</span>
        <span className="num text-muted">{mb(disk.free)} free of {mb(disk.total)}</span>
      </div>
      <div role="progressbar" aria-label="Storage used" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
        className="mt-2 h-2 overflow-hidden rounded-full bg-raised">
        <div className={`h-full ${pct >= 90 ? "bg-red-500" : pct >= 75 ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
      </div>
      {msg && <p className="mt-2 text-xs text-muted" role="status">{msg}</p>}
      {list === null ? (
        <Button onClick={() => void preview(age)} disabled={busy} className="mt-3">Free up space</Button>
      ) : (
        <div className="mt-3 space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted">Older than</span>
            {AGES.map((d) => (
              <Chip key={d} on={d === age} onClick={() => void preview(d)}>{`${d} days`}</Chip>
            ))}
          </div>
          {list.length === 0 ? <Banner kind="info">Nothing older than {age} days.</Banner> : (
            <ul className="max-h-40 space-y-1 overflow-auto text-xs text-muted">
              {list.map((f) => <li key={f.filename} className="flex justify-between gap-2"><span className="truncate">{f.filename}</span><span className="num shrink-0">{f.size ? mb(f.size) : ""}</span></li>)}
            </ul>
          )}
          <div className="flex gap-2">
            <Button onClick={() => setList(null)}>Cancel</Button>
            <Button kind="delete" onClick={() => setConfirm(true)} disabled={!list.length || printing}>{`Delete ${list.length} file${list.length === 1 ? "" : "s"}`}</Button>
          </div>
        </div>
      )}
      {confirm && list && (
        <ConfirmSheet title={`Delete ${list.length} old file${list.length === 1 ? "" : "s"}?`} danger confirmLabel="Delete"
          message={`Files created more than ${age} days ago are removed from the printer. This cannot be undone. The file being printed is never deleted.`}
          onConfirm={run} onCancel={() => setConfirm(false)} />
      )}
    </div>
  );
}
