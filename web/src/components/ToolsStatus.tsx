import { toolsReady, type Tools } from "../setup";
import { Button } from "./ui";

/** OrcaSlicer and the printer profiles: ready, downloading, or one button to get them. */
export function ToolsStatus({ tools, onStart }: { tools: Tools; onStart: () => void }) {
  if (toolsReady(tools)) return <p role="status" className="text-sm text-accent">Slicer ready</p>;
  if (tools.running) {
    const pct = Math.round(tools.progress * 100);
    return (
      <div role="status" className="space-y-2">
        <p className="text-sm">{tools.step === "orca" ? "Downloading OrcaSlicer" : "Getting the CC2 profiles"} · <span className="num">{pct}%</span></p>
        <div className="h-2 overflow-hidden rounded-full bg-raised"><div className="h-full bg-accent transition-[width]" style={{ width: `${pct}%` }} /></div>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <p className="text-sm">{tools.orca ? "The CC2's print profiles are missing." : "OrcaSlicer does the slicing. It is free and downloads from its own site (about 200 MB)."}</p>
      {tools.error && <p role="alert" className="text-xs text-danger">{tools.error}</p>}
      <Button className="w-full" kind="primary" onClick={onStart}>{tools.error ? "Try again" : "Download"}</Button>
    </div>
  );
}
