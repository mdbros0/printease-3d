import { seenAt } from "../format";
import { useEffect, useState } from "react";
import { ChevronRight, Fan, Flame, Gauge, Lightbulb, Move3d, Settings, Thermometer, Box, Power } from "lucide-react";
import { api, control } from "../api";
import { Camera } from "../components/Camera";
import { CameraShare } from "../components/CameraShare";
import { ControlSheet } from "../components/ControlSheet";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { Controls, type SheetTab } from "../components/Controls";
import { JobCard } from "../components/JobCard";
import { Telemetry } from "../components/Telemetry";
import { Spools } from "../components/Spools";
import { SpoolSheet } from "../components/SpoolSheet";
import { Banner, Button, ICON, ICON_SM, SectionTitle, Tile, Toggle, Value } from "../components/ui";
import { MaintenanceBanner } from "../components/Maintenance";
import { UpNext } from "../components/UpNext";
import { ScheduledCard } from "../components/Scheduled";
import { activity, colourName, temp } from "../format";
import type { Slot } from "../types";
import { useSpools } from "../spools";
import { SPEED_MODES, type Caps, type PrinterState } from "../types";
import { useDesktop } from "../useDesktop";

interface Past { task_name: string | null; end_time: number | null }

const DOT: Record<string, string> = { printing: "bg-warn", paused: "bg-warn", idle: "bg-accent", offline: "bg-zinc-500" };

function stateLine(s: PrinterState): string {
  if (!s.online) return "Offline";
  const speed = s.speed_mode != null ? SPEED_MODES[s.speed_mode] : null;
  const a = activity(s);
  if (s.state === "printing" || s.state === "paused") return [a, speed].filter(Boolean).join(" · ");
  if (s.state === "idle") return a === "Idle" ? "Idle · ready" : a;
  return a;
}

function ago(t: number): string {
  const d = Math.max(0, Date.now() / 1000 - t);
  if (d < 3600) return `${Math.max(1, Math.round(d / 60))} min ago`;
  if (d < 86400) return `${Math.round(d / 3600)} h ago`;
  const days = Math.round(d / 86400);
  return days === 1 ? "Yesterday" : `${days} days ago`;
}

export function Printer({ status, reconnecting, caps, onOpenFiles }: {
  status: PrinterState | null; reconnecting: boolean; caps: Caps | null; onOpenFiles: () => void;
}) {
  const [sheet, setSheet] = useState<SheetTab | null>(null);
  const [error, setError] = useState("");
  const [power, setPower] = useState<"ask-off" | "on" | "off" | null>(null);   // "on"/"off": asked, waiting for the printer
  const [recent, setRecent] = useState<Past | null>(null);
  const idle = !!status?.online && status.state === "idle";
  const { data: spoolData, reload: reloadSpools } = useSpools();
  const [pickTray, setPickTray] = useState<number | null>(null);
  // a slot whose spool changed (colour or material no longer matches), or that holds filament nobody told us about
  const [dismissed, setDismissed] = useState<string[]>(() => {
    try { return JSON.parse(sessionStorage.getItem("spoolPromptDismissed") ?? "[]"); } catch { return []; }
  });
  const dismissKey = (kind: "m" | "n", s: Slot) => `${kind}|${s.tray_id}|${s.material}|${s.color}`;
  const dismiss = (key: string) => setDismissed((d) => {
    const next = [...d, key];
    try { sessionStorage.setItem("spoolPromptDismissed", JSON.stringify(next)); } catch { /* private mode */ }
    return next;
  });
  const anySpool = !!spoolData?.spools.some((x) => !x.archived);
  const askKind = (s: Slot): "m" | "n" | null => {
    if (!spoolData || s.status === 0) return null;
    const info = spoolData.slots.find((x) => x.tray_id === s.tray_id);
    if (info?.spool && info.mismatch) return "m";
    if ((!info || !info.spool) && anySpool) return "n";
    return null;
  };
  const ask = status?.canvas.find((s) => { const k = askKind(s); return k && !dismissed.includes(dismissKey(k, s)); });
  const askK = ask ? askKind(ask) : null;

  useEffect(() => {
    if (!idle) return;
    api<Past[]>("/api/timelapses").then((list) => {
      if (!Array.isArray(list) || !list.length) return;
      setRecent([...list].sort((a, b) => (b.end_time ?? 0) - (a.end_time ?? 0))[0]);
    }, () => {});
  }, [idle]);

  const online = !!status?.online;
  // the answer to a power request is the printer appearing or going away; after 3 minutes it may be asked again
  useEffect(() => {
    if (power !== "on" && power !== "off") return;
    if (online === (power === "on")) { setPower(null); return; }
    const t = setTimeout(() => setPower(null), 180_000);
    return () => clearTimeout(t);
  }, [power, online]);
  const switchPower = (on: boolean) => {
    setError(""); setPower(on ? "on" : "off");
    api("/api/power", { method: "POST", json: { on } }).catch((e: Error) => { setPower(null); setError(e.message); });
  };
  const open = online && caps ? (t: SheetTab) => () => setSheet(t) : () => undefined;
  const light = () => status && control("light", { on: !status.light_on }).catch((e: Error) => setError(e.message));
  const fans = status?.fans ?? {};
  const desktop = useDesktop();

  const spoolsAndRecent = status && (
    <>
      <SectionTitle title="Filament · CANVAS" />
      {status.auto_refill != null && (
        <div className="mb-3 flex items-center gap-3 rounded-[16px] bg-card px-4 py-3">
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold">Auto refill</span>
            <span className="block text-xs text-muted">When a spool runs out, switch to another slot with the same filament and colour</span>
          </span>
          <Toggle label="Auto refill" on={status.auto_refill} disabled={!status.online}
            onChange={() => { control("auto_refill", { on: !status.auto_refill }).catch((e: Error) => setError(e.message)); }} />
        </div>
      )}
      {ask && (
        <div className="mb-3 flex items-center gap-2 rounded-[12px] bg-warn/10 px-4 py-3 text-sm text-warn">
          <button type="button" onClick={() => setPickTray(ask.tray_id)} className="min-w-0 flex-1 text-left">
            {`Slot ${ask.tray_id + 1} now has ${ask.material} ${colourName(ask.color) || ask.name}. Which spool is it?`}
          </button>
          <button type="button" aria-label={`Not now for slot ${ask.tray_id + 1}`} onClick={() => dismiss(dismissKey(askK!, ask))}
            className="shrink-0 text-xs font-semibold">Not now</button>
        </div>
      )}
      {status.canvas.length === 0 ? (
        <div className="rounded-[20px] bg-card p-4">
          <div className="grid grid-cols-4 gap-2" aria-hidden>
            {[1, 2, 3, 4].map((n) => (
              <div key={n} className="flex flex-col items-center gap-2 rounded-[16px] bg-raised/60 py-3">
                <span className="h-8 w-8 rounded-full border-2 border-dashed border-white/15" />
                <span className="text-[11px] font-semibold text-faint">{`Slot ${n}`}</span>
              </div>
            ))}
          </div>
          <p className="mt-3 text-center text-xs text-muted">{status.online ? "No CANVAS slots reported" : "Slots show when the printer is back online"}</p>
        </div>
      ) : <>
        {!status.online && status.canvas_seen && <p className="mb-2 px-1 text-xs text-muted">{`Printer off: slots as last seen ${seenAt(status.canvas_seen)}, may have changed`}</p>}
        <Spools status={status} spools={spoolData} onSpoolsChanged={reloadSpools} onNoSpool={(s) => dismiss(dismissKey("n", s))} onError={setError} />
      </>}
      {pickTray !== null && spoolData && (() => {
        const s = status.canvas.find((c) => c.tray_id === pickTray);
        if (!s) return null;
        return <SpoolSheet onNoSpool={() => dismiss(dismissKey("n", s))} slot={{ tray_id: s.tray_id, material: s.material, colour: s.color }} spools={spoolData.spools}
          onClose={(changed) => { setPickTray(null); if (changed) reloadSpools(); }} />;
      })()}

      {idle && recent?.task_name && (
        <>
          <SectionTitle title="Recent" action={<button onClick={onOpenFiles} className="flex items-center">All files<ChevronRight {...ICON_SM} /></button>} />
          <div className="flex items-center gap-3 rounded-[20px] bg-card p-4">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[12px] bg-raised text-faint"><Box {...ICON} /></div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">{recent.task_name}</p>
              {recent.end_time ? <p className="text-xs text-muted">Finished {ago(recent.end_time).toLowerCase()}</p> : null}
            </div>
          </div>
        </>
      )}
    </>
  );

  const header = (
    <header className="mb-4 flex items-center justify-between">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Centauri Carbon 2</h1>
        <p className="mt-0.5 flex items-center gap-1.5 text-xs font-medium text-muted">
          <span className={`h-2 w-2 rounded-full ${status ? DOT[status.online ? status.state : "offline"] ?? "bg-sky-400" : "bg-zinc-600"}`} />
          {status ? stateLine(status) : "Connecting"}
        </p>
      </div>
      <div className="flex gap-2">
        {caps?.power && idle && (
          <button type="button" aria-label="Turn printer off" title="Turn printer off" disabled={power === "off"} onClick={() => setPower("ask-off")}
            className="flex h-10 w-10 items-center justify-center rounded-[12px] bg-card text-muted disabled:opacity-40">
            <Power {...ICON} />
          </button>
        )}
        <a href="#settings" aria-label="Settings" className="flex h-10 w-10 items-center justify-center rounded-[12px] bg-card text-muted">
          <Settings {...ICON} />
        </a>
      </div>
      {power === "ask-off" && (
        <ConfirmSheet title="Turn the printer off?" message="Cuts the power at the plug. It only goes off if the printer is idle, nothing is heating, the nozzle is under 50 °C and no print is due within the hour."
          confirmLabel="Turn off" danger onConfirm={() => switchPower(false)} onCancel={() => setPower(null)} />
      )}
    </header>
  );

  const cameraAndJob = (
    <div className="space-y-3">
      {reconnecting && <Banner kind="info" role="status">Reconnecting…</Banner>}
      {status && !status.online && <Banner kind="error" role="alert">The printer is offline. Values below are the last ones seen.</Banner>}
      {status && !online && caps?.power && (
        <Button kind="primary" className="w-full" disabled={power === "on"} onClick={() => switchPower(true)}>
          <Power {...ICON_SM} />{power === "on" ? "Turning on… about a minute" : "Turn printer on"}
        </Button>
      )}
      {power === "off" && <Banner kind="info" role="status">Turning the printer off…</Banner>}
      {error && <Banner kind="error">{error}</Banner>}
      <MaintenanceBanner idle={idle} />
      <ScheduledCard printerState={status?.state} />
      <UpNext status={status} />

      <Camera lightOn={status?.light_on} onLight={status ? light : undefined} lightDisabled={!online} />
      <CameraShare printing={!!online && (status?.state === "printing" || status?.state === "paused")} />

      {!status ? (
        <p className="py-6 text-center text-sm text-muted">Connecting to the printer…</p>
      ) : (
        <JobCard status={status} onOpenFiles={onOpenFiles} onError={setError} />
      )}
    </div>
  );

  // Desktop: camera + job on the left (min 420 px; 560 cannot fit at 1100 px), a permanent controls card, spools and the
  // recent print on the right (360-420 px). The tiles only open the controls, so they are not shown.
  if (desktop)
    return (
      <div className="px-4 pt-6 pb-6">
        {header}
        <div className="grid grid-cols-[minmax(420px,1fr)_minmax(360px,420px)] items-start gap-6">
          <div className="min-w-0">{cameraAndJob}</div>
          <div className="min-w-0">
            {status && caps && (
              <section aria-label="Printer controls" className="rounded-[20px] bg-card p-4">
                <Controls status={status} caps={caps} initialTab="motion" disabled={!online} />
              </section>
            )}
            {spoolsAndRecent}
          </div>
        </div>
        <SectionTitle title="Telemetry" />
        <Telemetry />
      </div>
    );

  return (
    <div className="px-4 pt-4">
      {header}
      {cameraAndJob}

      {status && (
        <>
          <SectionTitle title="Device Control" />
          <div className="grid grid-cols-2 gap-3">
            <Tile label="Nozzle" icon={Flame} onClick={online ? open("motion") : undefined} testId="tile-nozzle">
              <Value value={temp(status.nozzle_c)} unit={status.nozzle_target ? `/ ${temp(status.nozzle_target)} °C` : "°C · off"} />
            </Tile>
            <Tile label="Bed" icon={Thermometer} onClick={online ? open("motion") : undefined} testId="tile-bed">
              <Value value={temp(status.bed_c)} unit={status.bed_target ? `/ ${temp(status.bed_target)} °C` : "°C · off"} />
            </Tile>
            {status.state === "printing" || status.state === "paused" ? (
              <Tile label="Speed" icon={Gauge} onClick={online ? open("speed") : undefined}>
                <span className="text-base font-semibold">{status.speed_mode != null ? SPEED_MODES[status.speed_mode] : "–"}</span>
              </Tile>
            ) : (
              <Tile label="Motion" icon={Move3d} onClick={online ? open("motion") : undefined}>
                <span className="text-base font-semibold">XYZ · Home</span>
              </Tile>
            )}
            <Tile label="Light" icon={Lightbulb}>
              <span className="flex w-full items-center justify-between">
                <span className="text-base font-semibold">{status.light_on ? "On" : "Off"}</span>
                <Toggle label="Light" on={!!status.light_on} onChange={light} disabled={!online} />
              </span>
            </Tile>
            <Tile label="Chamber" icon={Box} testId="tile-chamber">
              <Value value={temp(status.chamber_c)} unit="°C" />
            </Tile>
            <Tile label="Fans" icon={Fan} onClick={online ? open("fans") : undefined} testId="tile-fans">
              <span className="num text-base font-semibold">Part {fans.fan ?? 0}%</span>
            </Tile>
          </div>

          {spoolsAndRecent}
          <SectionTitle title="Telemetry" />
          <Telemetry />
          <div className="h-6" />
        </>
      )}

      {sheet && status && caps && (
        <ControlSheet status={status} caps={caps} initialTab={sheet} onClose={() => setSheet(null)} />
      )}
    </div>
  );
}
