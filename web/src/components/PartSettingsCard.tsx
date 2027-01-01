import { PartLines, type PartLine } from "./PartLines";
import { Toggle } from "./ui";

/** The switch for settings of single parts, and which parts print differently from the plate. */
export function PartSettingsCard({ on, lines, supportsOff, lost, onToggle }: {
  on: boolean; lines: PartLine[]; supportsOff: boolean; lost: { name: string; names: string[] }[]; onToggle: () => void;
}) {
  const n = lines.length;
  return (
    <section aria-label="Per-part settings" className="rounded-[16px] bg-raised/50 px-3 py-2">
      <div className="flex min-h-11 items-center gap-3">
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">Use per-part settings</span>
          <span className="block text-xs text-muted">
            {!on ? "Off · every part prints with the plate's settings" : n ? `${n} ${n === 1 ? "part differs" : "parts differ"} from the plate` : "No part differs from the plate"}
          </span>
        </span>
        <Toggle label="Use per-part settings" on={on} onChange={onToggle} />
      </div>
      {on && n > 0 && <PartLines lines={lines} />}
      {on && supportsOff && <p className="pt-2 text-xs text-muted">Supports are off for the plate, so they stay off for every part.</p>}
      {on && lost.map((l) => <p key={l.name} className="pt-2 text-xs text-warn">{`Not kept for ${l.name}: ${l.names.join(", ")}`}</p>)}
    </section>
  );
}
