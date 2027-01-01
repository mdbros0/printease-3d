import { useEffect, useState } from "react";
import { getSettingsSpec, type SettingsSpec, type SliceRow } from "../library";
import { printedLines, type PrintedPart } from "../partSettings";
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

/** Not shown as settings: notes the app keeps for itself, and the parts' own settings, which are listed by part name instead. */
const HIDDEN = /^(marks_v|tower_v|part_settings(\..*)?)$/;

/** The settings list, once a slice has parts with settings of their own to name. */
export function useSpec(wanted: boolean): SettingsSpec | null {
  const [spec, setSpec] = useState<SettingsSpec | null>(null);
  useEffect(() => {
    if (!wanted) return;
    let live = true;
    getSettingsSpec().then((s) => { if (live) setSpec(s); }, (e) => console.error("settings list failed", e));
    return () => { live = false; };
  }, [wanted]);
  return spec;
}

export const partsOf = (s: SliceRow) => s.stats?.parts as PrintedPart[] | undefined;

const label = (key: string) => {
  if (key === "use_part_settings") return "Per-part settings";
  const last = key.split(".").pop() ?? key;
  return last.charAt(0).toUpperCase() + last.slice(1).replace(/_/g, " ");
};

/** The two slices oldest first, the settings that differ, and the change in filament. */
export function compareSlices(x: SliceRow, y: SliceRow) {
  const [first, second] = x.created <= y.created ? [x, y] : [y, x];
  const fa = flatten(first.settings ?? {}), fb = flatten(second.settings ?? {});
  const settings: SettingDiff[] = [...new Set([...Object.keys(fa), ...Object.keys(fb)])].sort()
    .filter((k) => fa[k] !== fb[k] && !HIDDEN.test(k))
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
  const spec = useSpec(!!(partsOf(first) || partsOf(second)));
  const [pa, pb] = [first, second].map((s) => (spec ? printedLines(spec, partsOf(s)) : []));
  const said = (list: typeof pa, name: string) => list.filter((p) => p.name === name).map((p) => p.text.join(" · ")).join(" / ") || "Same as plate";
  const parts = [...new Set([...pa, ...pb].map((p) => p.name))].filter((n) => said(pa, n) !== said(pb, n));
  const shown = parts.length > 0 ? settings.filter((d) => d.key !== "use_part_settings") : settings;   // the parts say it already
  const tower = (s: SliceRow) => (s.stats?.prime_tower ? (s.stats.prime_tower === "on" ? "Yes" : "No") : "—");
  const rows: [string, string, string][] = [
    ["Print time", first.stats?.estimated_time ? printTime(first.stats.estimated_time as string) : "—", second.stats?.estimated_time ? printTime(second.stats.estimated_time as string) : "—"],
    ["Filament", grams(first.stats?.filament_g), grams(second.stats?.filament_g)],
    ["Layers", String(first.stats?.layers ?? "—"), String(second.stats?.layers ?? "—")],
    ["Colour changes", String(first.stats?.tool_changes ?? 0), String(second.stats?.tool_changes ?? 0)],
    ...([first, second].some((s) => s.stats?.prime_tower === "on") ? [["Prime tower", tower(first), tower(second)] as [string, string, string]] : []),
  ];
  const cell = "num px-2 py-2 text-sm";
  return (
    <Sheet label="Compare slices" title="Compare slices" onClose={onClose}>
          <table className="w-full table-fixed">
            <thead>
              <tr className="text-left text-xs text-muted">
                <th className="w-[36%] px-2 py-1 font-medium" />
                <th className="px-2 py-1 font-medium">{`Plate ${first.plate} · ${when(first)}`}</th>
                <th className="px-2 py-1 font-medium">{`Plate ${second.plate} · ${when(second)}`}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {rows.map(([name, x, y]) => (
                <tr key={name}>
                  <th scope="row" className="w-[36%] px-2 py-2 text-left text-sm font-medium">{name}</th>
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
          {(shown.length > 0 || parts.length === 0) && <SectionHeading className="mt-4 mb-1">Settings that changed</SectionHeading>}
          {shown.length === 0 && parts.length > 0 ? null : shown.length === 0 ? <p className="text-sm text-muted">Same settings.</p> : (
            <table className="w-full table-fixed">
              <tbody className="divide-y divide-white/5">
                {shown.map((d) => (
                  <tr key={d.key}>
                    <th scope="row" className="w-[36%] px-2 py-2 text-left text-sm font-medium [overflow-wrap:anywhere]">{d.label}</th>
                    <td className={`${cell} text-muted [overflow-wrap:anywhere]`}>{d.a}</td>
                    <td className={`${cell} [overflow-wrap:anywhere]`}>{d.b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {parts.length > 0 && (<>
            <SectionHeading className="mt-4 mb-1">Parts that changed</SectionHeading>
            <table className="w-full table-fixed">
              <tbody className="divide-y divide-white/5">
                {parts.map((n) => (
                  <tr key={n}>
                    <th scope="row" className="w-[36%] px-2 py-2 text-left text-sm font-medium [overflow-wrap:anywhere]">{n}</th>
                    <td className={`${cell} text-muted [overflow-wrap:anywhere]`}>{said(pa, n)}</td>
                    <td className={`${cell} [overflow-wrap:anywhere]`}>{said(pb, n)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>)}
    </Sheet>
  );
}
