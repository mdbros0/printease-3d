import type { SliceRow } from "../library";
import { printTime } from "../format";
import { SectionHeading, Sheet } from "./ui";

export interface SettingDiff { key: string; label: string; a: string; b: string }

/** Nested settings as dotted keys ("overrides.wall_loops") with printable values. */
function flatten(o: unknown, prefix = "", out: Record<string, string> = {}): Record<string, string> {
  if (o && typeof o === "object" && !Array.isArray(o)) {
    for (const [k, v] of Object.entries(o as Record<string, unknown>)) flatten(v, prefix ? `${prefix}.${k}` : k, out);
  } else if (prefix) {
    out[prefix] = Array.isArray(o) ? o.join(", ") : String(o ?? "—");
  }
  return out;
}

const label = (key: string) => {
  const last = key.split(".").pop() ?? key;
  return last.charAt(0).toUpperCase() + last.slice(1).replace(/_/g, " ");
};

/** The two slices oldest first, the settings that differ, and the change in filament. */
export function compareSlices(x: SliceRow, y: SliceRow) {
  const [first, second] = x.created <= y.created ? [x, y] : [y, x];
  const fa = flatten(first.settings ?? {}), fb = flatten(second.settings ?? {});
  const settings: SettingDiff[] = [...new Set([...Object.keys(fa), ...Object.keys(fb)])].sort()
    .filter((k) => fa[k] !== fb[k])
    .map((k) => ({ key: k, label: label(k), a: fa[k] ?? "—", b: fb[k] ?? "—" }));
  const g = (s: SliceRow) => Number(s.stats?.filament_g);
  const gramsDelta = Number.isFinite(g(first)) && Number.isFinite(g(second)) ? g(second) - g(first) : null;
  return { first, second, settings, gramsDelta };
}

const when = (s: SliceRow) => new Date(s.created).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const grams = (v: unknown) => (v == null || !Number.isFinite(Number(v)) ? "—" : `${Math.round(Number(v) * 10) / 10} g`);

/** Two slices side by side: time, filament, layers, colour changes and the settings that changed. */
export function SliceCompare({ a, b, onClose }: { a: SliceRow; b: SliceRow; onClose: () => void }) {
  const { first, second, settings, gramsDelta } = compareSlices(a, b);
  const rows: [string, string, string][] = [
    ["Print time", first.stats?.estimated_time ? printTime(first.stats.estimated_time as string) : "—", second.stats?.estimated_time ? printTime(second.stats.estimated_time as string) : "—"],
    ["Filament", grams(first.stats?.filament_g), grams(second.stats?.filament_g)],
    ["Layers", String(first.stats?.layers ?? "—"), String(second.stats?.layers ?? "—")],
    ["Colour changes", String(first.stats?.tool_changes ?? 0), String(second.stats?.tool_changes ?? 0)],
  ];
  const cell = "num px-2 py-2 text-sm";
  return (
    <Sheet label="Compare slices" title="Compare slices" onClose={onClose}>
          <table className="w-full">
            <thead>
              <tr className="text-left text-xs text-muted">
                <th className="px-2 py-1 font-medium" />
                <th className="px-2 py-1 font-medium">{`Plate ${first.plate} · ${when(first)}`}</th>
                <th className="px-2 py-1 font-medium">{`Plate ${second.plate} · ${when(second)}`}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {rows.map(([name, x, y]) => (
                <tr key={name}>
                  <th scope="row" className="px-2 py-2 text-left text-sm font-medium">{name}</th>
                  <td className={cell}>{x}</td>
                  <td className={cell}>
                    {y}
                    {name === "Filament" && gramsDelta !== null && Math.abs(gramsDelta) >= 0.05 && (
                      <span className={`ml-2 text-xs ${gramsDelta > 0 ? "text-warn" : "text-accent"}`}>{`${gramsDelta > 0 ? "+" : "−"}${Math.abs(gramsDelta).toFixed(1)} g`}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <SectionHeading className="mt-4 mb-1">Settings that changed</SectionHeading>
          {settings.length === 0 ? <p className="text-sm text-muted">Same settings.</p> : (
            <table className="w-full">
              <tbody className="divide-y divide-white/5">
                {settings.map((d) => (
                  <tr key={d.key}>
                    <th scope="row" className="px-2 py-2 text-left text-sm font-medium [overflow-wrap:anywhere]">{d.label}</th>
                    <td className={`${cell} text-muted [overflow-wrap:anywhere]`}>{d.a}</td>
                    <td className={`${cell} [overflow-wrap:anywhere]`}>{d.b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
    </Sheet>
  );
}
