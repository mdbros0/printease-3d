import { ObjectMap } from "../components/ObjectMap";
import { useState } from "react";
import { useBackClose, useEscape } from "../backClose";
import { Box, Play, Trash2 } from "lucide-react";
import { api } from "../api";
import { BackButton, Banner, Button, ICON_SM, SectionTitle } from "../components/ui";
import { cleanName, colourName, duration } from "../format";
import { preselect, type ToolColour } from "../slotMatch";
import type { PrinterState } from "../types";
import { useDesktop } from "../useDesktop";
import type { FileEntry } from "./StartConfirm";

type Settings = Record<string, string>;
type Load = { kind: "idle" } | { kind: "loading" } | { kind: "done"; settings: Settings } | { kind: "error"; message: string };

const mb = (b: number) => (b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`);
const when = (t: number) => new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
const words = (v: string) => v.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

/** OrcaSlicer config values (see printhub/gcode_settings.py) as label/value rows, in reading order. */
function settingRows(s: Settings): [string, string][] {
  const rows: [string, string | undefined][] = [
    ["Process", s.print_settings_id],
    ["Layer height", s.layer_height && `${s.layer_height} mm`],
    ["Walls", s.wall_loops],
    ["Infill", s.sparse_infill_density && [s.sparse_infill_density, s.sparse_infill_pattern].filter(Boolean).join(" ")],
    ["Supports", s.enable_support && (s.enable_support === "1" ? `On${s.support_type ? ` · ${words(s.support_type)}` : ""}` : "Off")],
    ["Brim", s.brim_type && (s.brim_type === "no_brim" ? "None" : words(s.brim_type))],
    ["Nozzle", s.nozzle_temperature && `${s.nozzle_temperature} °C`],
    ["Bed", s.bed_temperature && [`${s.bed_temperature} °C`, s.curr_bed_type].filter(Boolean).join(" · ")],
    ["Filament", s.filament_settings_id],
  ];
  return rows.filter((r): r is [string, string] => !!r[1]);
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="shrink-0 text-xs font-medium text-muted">{label}</dt>
      <dd className="num min-w-0 truncate text-right text-sm font-semibold" title={value}>{value}</dd>
    </div>
  );
}

export function FileDetail({ file, status, onBack, onPrint, onDelete }: {
  file: FileEntry; status: PrinterState | null; onBack: () => void; onPrint: () => void; onDelete: () => void;
}) {
  useBackClose(onBack);
  useEscape(onBack);
  const desktop = useDesktop();
  const [load, setLoad] = useState<Load>({ kind: "idle" });
  const [broken, setBroken] = useState(false);
  const printing = status?.state === "printing" || status?.state === "paused";
  const tools: ToolColour[] = file.color_map ?? [];
  const slots = status ? preselect(tools, status.canvas) : {};

  async function showSettings() {
    setLoad({ kind: "loading" });
    try {
      // size + upload time version the server's cache, so a file replaced outside PrintEase 3D is re-read
      const q = new URLSearchParams();
      if (file.size != null) q.set("size", String(file.size));
      if (file.create_time != null) q.set("create_time", String(file.create_time));
      const r = await api<{ settings: Settings }>(
        `/api/files/${encodeURIComponent(file.filename)}/settings${q.size ? `?${q}` : ""}`);
      setLoad({ kind: "done", settings: r.settings ?? {} });
    } catch (e) {
      setLoad({ kind: "error", message: (e as Error).message });
    }
  }

  const facts: [string, string][] = [
    ["Print time", file.print_time != null ? duration(file.print_time) : ""],
    ["Filament", file.total_filament_used != null ? `${file.total_filament_used} g` : ""],
    ["Layers", file.layer ? `${file.layer} layers` : ""],
    ["Size", file.size ? mb(file.size) : ""],
    ["Uploaded", file.create_time ? when(file.create_time) : ""],
    ["History", file.total_print_times ? `Printed ${file.total_print_times} ${file.total_print_times === 1 ? "time" : "times"}` : "Never printed"],
    ["Last printed", file.last_print_time ? when(file.last_print_time) : ""],
  ];

  const body = (
    <div className="space-y-3">
      <BackButton onClick={onBack} />
      <div className="overflow-hidden rounded-[20px] bg-card">
        <div className="flex aspect-[4/3] items-center justify-center bg-raised">
          {file.thumbnail_url && !broken
            ? <img src={file.thumbnail_url} alt="" onError={() => setBroken(true)} className="h-full w-full object-contain" />
            : <Box size={40} strokeWidth={1.5} className="text-faint" />}
        </div>
        <div className="p-4">
          <h2 className="text-base leading-snug font-semibold [overflow-wrap:anywhere]">{cleanName(file.filename)}</h2>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <Button kind="primary" onClick={onPrint} disabled={!status}><Play {...ICON_SM} />Print</Button>
            <Button onClick={onDelete}><Trash2 {...ICON_SM} />Delete</Button>
          </div>
        </div>
      </div>

      <SectionTitle title="Details" />
      <dl className="divide-y divide-line rounded-[20px] bg-card px-4 py-1">
        <div className="flex items-baseline justify-between gap-4 py-2">
          <dt className="shrink-0 text-xs font-medium text-muted">File</dt>
          <dd className="min-w-0 text-right text-xs [overflow-wrap:anywhere]">{file.filename}</dd>
        </div>
        {facts.filter(([, v]) => v).map(([l, v]) => <Row key={l} label={l} value={v} />)}
      </dl>

      <SectionTitle title="Colours" />
      <div className="space-y-2 rounded-[20px] bg-card p-4">
        {tools.length === 0 && <p className="text-sm text-muted">This file doesn't list its colours.</p>}
        {tools.map((tool, i) => {
          const slot = slots[tool.t];
          return (
            <div key={tool.t} className="flex items-center gap-3">
              <span className="h-6 w-6 shrink-0 rounded-full ring-1 ring-white/15" style={{ background: tool.color || "#555" }} />
              <span className="min-w-0 flex-1 truncate text-sm">
                <span className="font-semibold">Colour {i + 1}</span>
                <span className="text-muted"> · {[tool.color && colourName(tool.color), tool.name].filter(Boolean).join(" ")}</span>
              </span>
              <span className="shrink-0 text-xs font-semibold text-muted">
                {slot != null ? `Slot ${slot + 1}` : status ? "No loaded slot" : ""}
              </span>
            </div>
          );
        })}
      </div>

      <SectionTitle title="Object map" />
      <div className="rounded-[20px] bg-card p-4">
        <ObjectMap url={`/api/files/${encodeURIComponent(file.filename)}/objects${file.size != null || file.create_time != null ? `?${new URLSearchParams({ ...(file.size != null ? { size: String(file.size) } : {}), ...(file.create_time != null ? { create_time: String(file.create_time) } : {}) })}` : ""}`}
          layer={printing && status?.filename === file.filename ? status.layer : null} />
      </div>

      <SectionTitle title="Print settings" />
      <div className="rounded-[20px] bg-card p-4">
        {load.kind === "done" ? (
          Object.keys(load.settings).length === 0
            ? <p className="text-sm text-muted">No settings found in this file</p>
            : <dl className="divide-y divide-line">{settingRows(load.settings).map(([l, v]) => <Row key={l} label={l} value={v} />)}</dl>
        ) : (
          <div className="space-y-3">
            {load.kind === "error" && <Banner kind="error" role="alert">{load.message}</Banner>}
            <Button onClick={showSettings} disabled={printing || load.kind === "loading"} className="w-full">
              {load.kind === "loading" ? "Reading the file…" : "Show settings"}
            </Button>
            <p className="text-center text-xs text-muted">
              {printing ? "Available when the printer isn't printing"
                        : "Reads the whole file from the printer once; later opens are instant."}
            </p>
          </div>
        )}
      </div>
    </div>
  );

  if (desktop)
    return (
      <aside aria-label="File details" className="sticky top-4 max-h-[calc(100vh-2rem)] w-[420px] shrink-0 overflow-y-auto pb-6">
        {body}
      </aside>
    );
  return (
    <div className="fixed inset-0 z-30 overflow-y-auto bg-bg px-4 pt-4 pb-[calc(24px+env(safe-area-inset-bottom))]">
      <div className="mx-auto max-w-xl">{body}</div>
    </div>
  );
}
