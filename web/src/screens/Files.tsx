import { useCallback, useEffect, useState } from "react";
import { Box, Clock, FileText, ListPlus, Trash2, Weight } from "lucide-react";
import { EmptyState, SkeletonList } from "../components/feedback";
import { api } from "../api";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { Storage } from "../components/Storage";
import { Banner, Button, ICON, ICON_SM, Meta } from "../components/ui";
import { cleanName, duration } from "../format";
import type { PrinterState } from "../types";
import { useDesktop } from "../useDesktop";
import { FileDetail } from "./FileDetail";
import { StartConfirm, type FileEntry } from "./StartConfirm";
import { queueJob } from "../queue";
import { useToast } from "../toast";

function FileThumb({ src }: { src?: string }) {
  const [broken, setBroken] = useState(false);
  if (!src || broken)
    return <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-[12px] bg-raised text-faint"><Box {...ICON} /></div>;
  return <img src={src} alt="" loading="lazy" onError={() => setBroken(true)} className="h-14 w-14 shrink-0 rounded-[12px] bg-raised object-contain" />;
}

/** The "On printer" section of the Library: files stored on the printer. Upload lives in the Library header. */
export function Files({ status, reloadKey = 0 }: { status: PrinterState | null; reloadKey?: number }) {
  const [files, setFiles] = useState<FileEntry[] | null>(null);
  const [error, setError] = useState("");
  const [toDelete, setToDelete] = useState<string | null>(null);
  const [toStart, setToStart] = useState<FileEntry | null>(null);
  const [openName, setOpenName] = useState<string | null>(null);
  const desktop = useDesktop();
  const toast = useToast();
  async function queueFile(filename: string) {
    try { await queueJob({ filename }); toast(`Added ${cleanName(filename)} to Up next`); } catch (e) { toast((e as Error).message); }
  }
  const opened = files?.find((f) => f.filename === openName) ?? null;

  const load = useCallback(() => {
    api<FileEntry[]>("/api/files").then(setFiles, (e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load, reloadKey]);

  async function remove(name: string) {
    setToDelete(null);
    if (name === openName) setOpenName(null);
    try {
      await api(`/api/files/${encodeURIComponent(name)}`, { method: "DELETE" });
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const detail = (f: FileEntry) => (
    <FileDetail key={`${f.filename}:${f.size}:${f.create_time}`} file={f} status={status} onBack={() => setOpenName(null)}
      onPrint={() => setToStart(f)} onDelete={() => setToDelete(f.filename)} />
  );

  return (
    <div>
      <div className="flex items-start gap-6">
      <div className="min-w-0 flex-1 space-y-3">
        {error && <Banner kind="error" role="alert">{error}</Banner>}
        <Storage reloadKey={reloadKey} onChanged={load} printing={status?.state === "printing" || status?.state === "paused"} />
        {files === null && !error && <SkeletonList rows={4} />}
        {files?.length === 0 && <EmptyState icon={<FileText {...ICON} size={32} />} title="No files on the printer" hint="Upload a G-code file, or slice a model and send it." />}
        <ul className={desktop ? "grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-3" : "space-y-3"}>
          {files?.map((f) => (
            <li key={f.filename}
              className={`rounded-[20px] bg-card p-3 ${f.filename === openName && desktop ? "ring-1 ring-accent" : ""}`}>
              <button aria-label={`Open ${f.filename}`} onClick={() => setOpenName(f.filename)}
                className="flex w-full min-w-0 items-center gap-3 text-left">
                <FileThumb src={f.thumbnail_url} />
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 text-sm leading-snug font-semibold [overflow-wrap:anywhere]" title={f.filename}>{cleanName(f.filename)}</span>
                  <span className="num mt-0.5 flex flex-wrap items-center gap-x-3 text-xs text-muted">
                    {f.print_time != null && <Meta icon={Clock} label="Print time">{duration(f.print_time)}</Meta>}
                    {f.total_filament_used != null && <Meta icon={Weight} label="Filament">{`${f.total_filament_used} g`}</Meta>}
                  </span>
                </span>
              </button>
              <div className="mt-3 flex gap-2">
                <Button label={`Print ${f.filename}`} onClick={() => setToStart(f)} disabled={!status} className="flex-1 !text-accent">Print</Button>
                <Button label={`Queue ${f.filename}`} onClick={() => void queueFile(f.filename)} className="flex-1"><ListPlus {...ICON_SM} />Queue</Button>
                <Button label={`Delete ${f.filename}`} onClick={() => setToDelete(f.filename)} className="text-muted"><Trash2 {...ICON_SM} /></Button>
              </div>
            </li>
          ))}
        </ul>
      </div>
      {opened && desktop && detail(opened)}
      </div>
      {opened && !desktop && detail(opened)}
      {toDelete && (
        <ConfirmSheet title={`Delete ${cleanName(toDelete)}?`} message={`${toDelete} is removed from the printer.`} confirmLabel="Yes, delete"
          danger onCancel={() => setToDelete(null)} onConfirm={() => remove(toDelete)} />
      )}
      {toStart && status && <StartConfirm file={toStart} status={status} onClose={() => setToStart(null)} />}
    </div>
  );
}
