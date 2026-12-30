import type { SettingSpec, SettingsSpec, SettingValues } from "../library";
import { Toggle } from "./ui";

function show(s: SettingSpec, v: unknown): string {
  if (typeof v === "boolean") return v ? "On" : "Off";
  if (s.kind === "choice") return s.choices.find(([id]) => id === v)?.[1] ?? String(v);
  return `${v}${s.unit ? (s.unit === "%" || s.unit === "°" ? "" : " ") + s.unit : ""}`;
}

/** The 3MF designer's settings: a switch, and exactly what it changes compared with the chosen preset. */
export function DesignerSettings({ spec, preset, designer, mine, on, onToggle }: {
  spec: SettingsSpec; preset: SettingValues; designer: SettingValues; mine: SettingValues; on: boolean; onToggle: () => void;
}) {
  const changes = spec.settings.filter((s) => s.id in designer && designer[s.id] !== preset[s.id]);
  if (!changes.length) return null;
  return (
    <section aria-label="Designer's settings" className="rounded-[16px] bg-raised/50 px-3 py-2">
      <div className="flex min-h-11 items-center gap-3">
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">Use designer's settings</span>
          <span className="block text-xs text-muted">
            {on ? `${changes.length} from the model file · your printer settings stay` : "Off · printing with your preset only"}
          </span>
        </span>
        <Toggle label="Use designer's settings" on={on} onChange={onToggle} />
      </div>
      {on && (
        <ul className="space-y-1 pt-2 text-xs">
          {changes.map((s) => {
            const yours = s.id in mine && mine[s.id] !== designer[s.id];
            return (
              <li key={s.id} className="flex justify-between gap-3">
                <span className="text-muted">{s.label}</span>
                <span className="num text-right font-semibold">
                  {yours ? `${show(s, mine[s.id])} (yours)` : `${show(s, preset[s.id])} → ${show(s, designer[s.id])}`}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
