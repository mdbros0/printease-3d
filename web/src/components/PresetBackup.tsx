import { useRef, useState } from "react";
import { exportPresets, importPresets, type ImportResult } from "../library";
import { applyLocal, checkBackup, readLocal } from "../backup";
import { ConfirmSheet } from "./ConfirmSheet";
import { Banner, Button } from "./ui";

const readText = (f: File) => new Promise<string>((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = () => no(r.error); r.readAsText(f); });

/** Backup of your saved process presets and your own filament copies as one JSON file, and restoring it. */
export function PresetBackup() {
  const pick = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Record<string, unknown> | null>(null);

  const download = async () => {
    setError(""); setResult(null);
    try {
      const data = { ...(await exportPresets() as object), local: readLocal() };
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url; a.download = "printhub-presets.json"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setError((e as Error).message); }
  };
  const upload = async (file: File) => {
    setError(""); setResult(null); setBusy(true);
    try {
      let json: unknown;
      try { json = JSON.parse(await readText(file)); } catch { throw new Error("That is not a PrintEase 3D presets file"); }
      const { format } = checkBackup(json);
      if (format >= 2) setPending(json as Record<string, unknown>);   // overwrites spools and settings: ask first
      else setResult(await importPresets(json));
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); if (pick.current) pick.current.value = ""; }
  };
  const restore = async () => {
    const file = pending; setPending(null);
    if (!file) return;
    setBusy(true);
    try {
      const { local, ...server } = file;           // device settings stay on the device; the server never sees them
      const r = await importPresets(server);
      applyLocal(local);
      setResult(r);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3 rounded-[20px] bg-card p-4">
      <p className="text-sm font-semibold">Back up everything</p>
      <p className="text-xs text-muted">One file with your process presets, filament copies, spools and their history, favourites and app settings. Logins, tokens and the printer access code are never included. Older preset-only files still import.</p>
      <div className="flex gap-2">
        <Button className="flex-1" onClick={() => void download()}>Export backup</Button>
        <Button className="flex-1" onClick={() => pick.current?.click()} disabled={busy}>Import</Button>
        <input ref={pick} type="file" accept="application/json,.json" aria-label="Presets file" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
      </div>
      {pending && (
        <ConfirmSheet title="Restore this backup?" confirmLabel="Restore" danger onCancel={() => setPending(null)} onConfirm={() => void restore()}
          message="This replaces your spools and spool history, favourites and app settings with the ones in the file. Presets and filament copies are added next to what you have." />
      )}
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {result && (
        <Banner kind={result.skipped ? "warn" : "info"} role="status">
          {`${result.added} added, ${result.renamed} renamed, ${result.skipped} skipped${result.spools != null ? `, ${result.spools} spools, ${result.history ?? 0} history entries restored` : ""}${result.problems.length ? `: ${result.problems.join("; ")}` : ""}`}
        </Banner>
      )}
    </div>
  );
}
