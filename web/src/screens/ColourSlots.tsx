import { seenAt } from "../format";
import { useMemo } from "react";
import { fileTools, mergedBySlot } from "../colourPlan";
import { colourName } from "../format";
import type { ModelInfo, Plate } from "../library";
import { preselect, type ToolColour } from "../slotMatch";
import { singleColourSlots } from "../settings";
import type { PrinterState } from "../types";
import { CARD, FIELD, HELP, LABEL, SectionHeading, Segmented } from "../components/ui";

const join = (ts: number[]) => (ts.length < 3 ? ts.join(" and ") : `${ts.slice(0, -1).join(", ")} and ${ts[ts.length - 1]}`);
const dotCls = "h-6 w-6 shrink-0 rounded-full border border-white/20";

interface Option { tray: number; label: string; color: string | null; material?: string }

/** The slots a colour can be sent to: the printer's CANVAS, or four plain slots while it is offline. */
export function slotOptions(status: PrinterState | null): { offline: boolean; options: Option[] } {
  // with the printer off the server sends the slots as last read (canvas_seen); none known means plain slots
  const offline = !status || status.canvas.length === 0;
  if (offline) return { offline, options: [0, 1, 2, 3].map((n) => ({ tray: n, label: `Slot ${n + 1}`, color: null })) };
  return {
    offline,
    options: status!.canvas.map((s) => ({
      tray: s.tray_id, color: s.status === 0 ? null : s.color, material: s.status === 0 ? undefined : s.material,
      label: s.status === 0 ? `Slot ${s.tray_id + 1} (empty)` : `Slot ${s.tray_id + 1} · ${colourName(s.color) || (s.name !== s.material ? s.name : "")} ${s.material}`.replace(/\s+/g, " ").trim(),
    })),
  };
}

/** Colour -> slot: the printer's match, or (offline) slots 1, 2, 3, 4 in order; the user's picks win. Single colour sends everything to one slot. */
export function useSlotPlan(info: ModelInfo, plate: Plate, status: PrinterState | null, chosen: Record<number, number>,
  mode: "multi" | "single", singleSlot: number | null) {
  const tools = useMemo(() => fileTools(info, plate), [info, plate]);
  const { offline, options } = useMemo(() => slotOptions(status), [status]);
  const auto = useMemo(() => {
    const m: Record<number, number> = {};
    const matched = offline ? {} : preselect(tools as ToolColour[], status!.canvas);
    tools.forEach((t, i) => { m[t.t] = matched[t.t] ?? Math.min(i, 3); });
    return m;
  }, [tools, offline, status]);
  const map = { ...auto, ...chosen };
  const single = singleSlot ?? auto[tools[0].t];
  const slots = mode === "single" ? singleColourSlots(tools.map((t) => t.t), single) : map;
  const seen = status && !status.online && !offline ? status.canvas_seen ?? null : null;  // slots as last read
  return { tools, offline, options, map, single, slots, seen };
}

export function ColourSlots({ plan, mode, onMode, onPick, onSingle }: {
  plan: ReturnType<typeof useSlotPlan>; mode: "multi" | "single";
  onMode: (m: "multi" | "single") => void; onPick: (tool: number, tray: number) => void; onSingle: (tray: number) => void;
}) {
  const { tools, offline, options, map, single, seen } = plan;
  const merged = mergedBySlot(map);
  const colourOf = (tray: number) => options.find((o) => o.tray === tray)?.color;
  /** the file wants one filament type and the slot holds another (PETG file, PLA spool) */
  const mismatch = (t: { name: string }, tray: number) => {
    const have = options.find((o) => o.tray === tray)?.material;
    return have && t.name && have.toLowerCase() !== t.name.toLowerCase() ? `Slot ${tray + 1} has ${have}; the file wants ${t.name}` : "";
  };
  return (
    <section className={CARD}>
      <SectionHeading>Colour mode</SectionHeading>
      <Segmented label="Colour mode" value={mode} onChange={onMode} options={[["multi", "Multi-colour"], ["single", "Single colour"]]} />
      {mode === "single" ? (
        <div className="grid grid-cols-[auto_minmax(0,1fr)_24px] items-center gap-3">
          <span className="flex shrink-0 -space-x-2">
            {tools.map((t) => <span key={t.t} className={dotCls} style={{ backgroundColor: t.color }} />)}
          </span>
          <select aria-label="Single colour slot" value={String(single)} className={FIELD} onChange={(e) => onSingle(Number(e.target.value))}>
            {options.map((o) => <option key={o.tray} value={o.tray}>{o.label}</option>)}
          </select>
          {colourOf(single) ? <span data-testid="slot-colour" className={dotCls} style={{ backgroundColor: colourOf(single)! }} /> : <span />}
        </div>
      ) : (
        <>
          <p className={LABEL}>Colours to slots</p>
          {tools.map((t) => (
            <div key={t.t} className="grid grid-cols-[24px_16px_minmax(0,1fr)_24px] items-center gap-3">
              <span className={dotCls} title={`Colour ${t.t}`} style={{ backgroundColor: t.color }} />
              <span className="num text-center text-sm text-muted">{t.t}</span>
              <select aria-label={`Colour ${t.t} slot`} value={String(map[t.t])} className={FIELD} onChange={(e) => onPick(t.t, Number(e.target.value))}>
                {options.map((o) => <option key={o.tray} value={o.tray}>{o.label}</option>)}
              </select>
              {colourOf(map[t.t]) ? <span data-testid="slot-colour" className={dotCls} style={{ backgroundColor: colourOf(map[t.t])! }} /> : <span />}
            </div>
          ))}
          {tools.map((t) => mismatch(t, map[t.t])).filter(Boolean).map((m) => <p key={m} className="text-xs font-medium text-warn">{m}</p>)}
          {Object.entries(merged).map(([tray, ts]) => (
            <p key={tray} className={HELP}>{`Slot ${Number(tray) + 1} prints colours ${join(ts)}`}</p>
          ))}
        </>
      )}
      {offline && <p className={HELP}>Printer offline: slots shown without colours</p>}
      {seen && <p className={HELP}>{`Printer off: slots as last seen ${seenAt(seen)}`}</p>}
    </section>
  );
}
