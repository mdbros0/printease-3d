/** Shared building blocks so every screen uses the same spacing, radius and type sizes.
 *  Corners: 20 px cards, 16 px rows and tiles inside them, 12 px buttons and fields, 24 px sheets, full round for
 *  chips and floating bars. Colours: accent = good or picked, warn = amber, danger = red. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useBackClose, useEscape } from "../backClose";
import { Check, ArrowLeft, ChevronRight, X, type LucideIcon } from "lucide-react";

export const ICON = { size: 20, strokeWidth: 1.75 } as const;
export const ICON_SM = { size: 16, strokeWidth: 1.75 } as const;

/** Shared look of a settings card, its title, its small labels and its 44 px form controls. */
export const CARD = "space-y-3 rounded-[20px] bg-card p-4";
export const CARD_TITLE = "text-sm font-semibold";
export const LABEL = "text-xs font-medium text-muted";
export const HELP = "text-xs text-muted";
export const FIELD = "h-11 w-full rounded-[12px] bg-raised px-3 text-sm text-fg";

/** A full-width segmented control (radio group) with 44 px segments. */
export function Segmented<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-[12px] bg-raised p-1">
      {options.map(([id, text]) => (
        <button key={id} type="button" role="radio" aria-checked={value === id} onClick={() => onChange(id)}
          className={`min-h-11 flex-1 rounded-[9px] px-2 text-sm font-semibold ${value === id ? "bg-card text-fg" : "text-muted"}`}>{text}</button>
      ))}
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-[20px] bg-card p-5 ${className}`}>{children}</section>;
}

export function SectionTitle({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="mt-8 mb-3 flex items-baseline justify-between px-1">
      <h2 className="text-base font-semibold">{title}</h2>
      {action && <span className="text-xs font-medium text-faint">{action}</span>}
    </div>
  );
}

/** A Device Control tile. With onClick it is a button and shows a chevron. */
export function Tile({ label, icon: Icon, onClick, children, testId }: {
  label: string; icon: LucideIcon; onClick?: () => void; children: ReactNode; testId?: string;
}) {
  const body = (
    <>
      <span className="flex h-4 items-center justify-between text-xs font-medium text-muted">
        <span className="flex items-center gap-2"><Icon {...ICON_SM} />{label}</span>
        {onClick && <ChevronRight {...ICON_SM} className="text-faint" />}
      </span>
      <span className="mt-3 flex h-8 items-center">{children}</span>
    </>
  );
  const cls = "relative block min-h-[88px] w-full rounded-[20px] bg-card p-4 text-left";
  return onClick
    ? <button type="button" onClick={onClick} aria-label={label} data-testid={testId} className={`${cls} active:bg-raised`}>{body}</button>
    : <div className={cls} data-testid={testId}>{body}</div>;
}

/** Big value + small unit, e.g. 215 / 215 °C. */
export function Value({ value, unit }: { value: string; unit?: string }) {
  return (
    <span className="num">
      <span className="text-[28px] leading-none font-bold tracking-tight">{value}</span>
      {unit && <span className="ml-1 text-xs font-medium text-faint">{unit}</span>}
    </span>
  );
}

export function Toggle({ on, label, onChange, disabled }: {
  on: boolean; label: string; onChange: () => void; disabled?: boolean;
}) {
  return (
    <button type="button" role="switch" aria-label={label} aria-checked={on} disabled={disabled}
      onClick={(e) => { e.stopPropagation(); onChange(); }}
      className={`relative h-7 w-12 shrink-0 rounded-full transition-colors disabled:opacity-40 ${on ? "bg-accent" : "bg-zinc-700"}`}>
      <span className={`absolute top-1 left-1 h-5 w-5 rounded-full bg-white transition-transform ${on ? "translate-x-5" : ""}`} />
    </button>
  );
}

/** A fan card with a fill-bar slider (value 0-100). A transparent native range input covers the
 *  track so touch, mouse, keyboard and screen readers all work. */
export function FillSlider({ label, value, onChange, onCommit, onDragStart, icon: Icon, disabled }: {
  label: string; value: number; onChange: (v: number) => void; onCommit: () => void;
  onDragStart?: () => void; icon?: LucideIcon; disabled?: boolean;
}) {
  return (
    <div className="rounded-[16px] bg-raised p-3">
      <div className="flex items-center gap-3">
        {Icon && (
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/5 text-muted">
            <Icon {...ICON_SM} />
          </span>
        )}
        <div className="min-w-0">
          <div className="text-sm font-medium">{label}</div>
          <div className="num text-xs text-muted">{value === 0 ? "Off" : `${value}%`}</div>
        </div>
      </div>
      <div className={`relative mt-3 h-11 overflow-hidden rounded-[12px] bg-white/5 ${disabled ? "opacity-50" : ""}`}>
        <div data-testid="fill-bar" className="absolute inset-y-0 left-0 bg-accent" style={{ width: `${value}%` }}>
          {value > 0 && (
            <span data-testid="fill-handle" className="absolute top-2 right-1.5 bottom-2 w-[3px] rounded-full bg-white" />
          )}
        </div>
        <input type="range" min={0} max={100} step={1} aria-label={label} value={value} disabled={disabled}
          onChange={(e) => onChange(Number(e.target.value))}
          onPointerDown={onDragStart} onKeyUp={onCommit}
          className="absolute inset-0 m-0 h-full w-full cursor-pointer opacity-0" />
      </div>
    </div>
  );
}

/** A small icon followed by its value, in place of a text label ("Layer 12", "1h left"). The words stay for screen readers and as a hover title. */
export function Meta({ icon: Icon, label, children, className = "" }: { icon: LucideIcon; label: string; children: ReactNode; className?: string }) {
  return (
    <span title={label} className={`inline-flex items-center gap-1 whitespace-nowrap ${className}`}>
      <Icon size={14} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-faint" />
      <span className="sr-only">{label}: </span>{children}
    </span>
  );
}

/** A stat tile: the icon above the value, the label only for screen readers. */
export function IconStat({ icon: Icon, label, value }: { icon: LucideIcon; label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col items-center gap-1.5 px-1 text-center" title={label}>
      <Icon {...ICON_SM} aria-hidden="true" className="text-faint" />
      <span className="sr-only">{label}: </span>
      <span className="num whitespace-nowrap text-base font-semibold">{value}</span>
    </div>
  );
}

export function Banner({ kind, children, role }: { kind: "error" | "warn" | "info"; children: ReactNode; role?: string }) {
  const cls = kind === "error" ? "bg-red-500/10 text-danger" : kind === "warn" ? "bg-warn/10 text-warn" : "bg-raised text-muted";
  return <p role={role} className={`rounded-[12px] px-4 py-3 text-sm ${cls}`}>{children}</p>;
}

export function Button({ children, onClick, kind = "secondary", disabled, className = "", label }: {
  children: ReactNode; onClick?: () => void; kind?: "primary" | "secondary" | "danger" | "delete"; disabled?: boolean;
  className?: string; label?: string;
}) {
  const k = kind === "primary" ? "bg-accent text-black" : kind === "danger" ? "bg-red-500/15 text-danger" : kind === "delete" ? "bg-red-500 text-white" : "bg-raised text-fg";
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-label={label}
      className={`flex min-h-11 items-center justify-center gap-2 rounded-[12px] px-4 text-sm font-semibold disabled:opacity-40 ${k} ${className}`}>
      {children}
    </button>
  );
}

/** The little bar at the top of a bottom sheet: drag it down to close, and Back closes the sheet too.
 *  Closing is done by clicking the sheet's backdrop, so each sheet keeps its own close logic. */
export function Grabber({ className = "" }: { className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const overlay = () => ref.current?.closest<HTMLElement>(".fixed") ?? null;
  useBackClose(() => overlay()?.click());
  useEscape(() => overlay()?.click());
  const drag = useRef<{ y: number; panel: HTMLElement } | null>(null);
  const down = (e: React.PointerEvent) => {
    const panel = overlay()?.firstElementChild as HTMLElement | null;
    if (!panel) return;
    drag.current = { y: e.clientY, panel };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    panel.style.transition = "none";
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (d) d.panel.style.transform = `translateY(${Math.max(0, e.clientY - d.y)}px)`;
  };
  const up = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    const dy = e.clientY - d.y;
    d.panel.style.transition = "transform .2s";
    if (dy > 90) overlay()?.click();
    else d.panel.style.transform = "";
  };
  return (
    <div ref={ref} data-testid="grabber" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      className={`-mt-3 mb-1 flex h-9 touch-none justify-center pt-4 desk:hidden ${className}`}>
      <div className="h-1 w-10 rounded-full bg-zinc-700" />
    </div>
  );
}

/** The small round X that closes a sheet. */
export function CloseButton({ onClick }: { onClick: () => void }) {
  return <button type="button" aria-label="Close" onClick={onClick} className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-raised text-muted active:bg-white/15"><X {...ICON_SM} /></button>;
}

/** The arrow at the top left of a screen that goes back one step. */
export function BackButton({ onClick, className = "" }: { onClick: () => void; className?: string }) {
  return <button type="button" aria-label="Back" onClick={onClick} className={`-ml-2 grid h-11 w-11 place-items-center rounded-full text-fg active:bg-raised ${className}`}><ArrowLeft {...ICON} /></button>;
}

/** A bottom sheet on the phone. On the desktop it is a centred window, or with `side` a panel on the right (for editing
 *  while the page stays in view). Title and X stay put while the content scrolls; a tap outside, Back, Esc and dragging
 *  the bar down all close it. */
export function Sheet({ label, title, sub, lead, pinned, footer, side = false, over = false, onClose, children }: {
  label: string; title: ReactNode; sub?: ReactNode; lead?: ReactNode;
  /** stays under the title while the rest scrolls */
  pinned?: ReactNode;
  /** stays at the bottom: the sheet's main buttons */
  footer?: ReactNode;
  side?: boolean;
  /** opened from another sheet, so it must sit above it */
  over?: boolean;
  onClose: () => void; children?: ReactNode;
}) {
  const safe = "pb-[calc(16px+env(safe-area-inset-bottom))]";
  return (
    <div className={`fixed inset-0 flex items-end justify-center bg-black/60 ${over ? "z-[55]" : "z-40"} ${side ? "desk:items-stretch desk:justify-end" : "desk:items-center desk:p-6"}`} onClick={onClose}>
      <div role="dialog" aria-label={label} onClick={(e) => e.stopPropagation()}
        className={`flex max-h-[90dvh] w-full max-w-xl flex-col rounded-t-[24px] bg-card pt-3 desk:pt-5 ${side ? "desk:max-h-none desk:w-[440px] desk:rounded-none" : "desk:max-w-[560px] desk:rounded-[24px]"}`}>
        <Grabber />
        <div className="flex items-start justify-between gap-3 px-4">
          <div className="flex min-h-11 min-w-0 items-center gap-3">
            {lead}
            <div className="min-w-0">
              <h2 className="text-xl font-semibold [overflow-wrap:break-word]">{title}</h2>
              {sub && <div className="mt-0.5 text-sm text-muted [overflow-wrap:anywhere]">{sub}</div>}
            </div>
          </div>
          <CloseButton onClick={onClose} />
        </div>
        {pinned && <div className="space-y-3 px-4 pt-2">{pinned}</div>}
        <div className={`min-h-0 flex-1 overflow-y-auto px-4 pt-3 ${footer ? "pb-1" : safe}`}>{children}</div>
        {footer && <div className={`px-4 pt-3 ${safe} ${side ? "border-t border-line" : ""}`}>{footer}</div>}
      </div>
    </div>
  );
}

/** A round choice chip: ranges, sorts and filters. */
export function Chip({ on, onClick, children, label, title }: { on: boolean; onClick: () => void; children: ReactNode; label?: string; title?: string }) {
  return (
    <button type="button" aria-pressed={on} aria-label={label} title={title} onClick={onClick}
      className={`flex min-h-9 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-sm font-semibold ${on ? "bg-accent text-black" : "bg-raised text-muted"}`}>{children}</button>
  );
}

/** The heading inside a card or above a list. (`SectionTitle` is the bigger one that divides a screen.) */
export function SectionHeading({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <h3 className={`${CARD_TITLE} ${className}`}>{children}</h3>;
}

/** The boxed tabs that switch a whole screen (Library, Me). When they don't all fit they scroll, and the cut-off
 *  side fades out to show there is more. */
export function Tabs<T extends string>({ label, value, options, onChange }: {
  label: string; value: T | null; options: readonly (readonly [T, string])[]; onChange: (v: T) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState({ left: false, right: false });
  const measure = () => {
    const el = box.current;
    if (!el) return;
    const left = el.scrollLeft > 4, right = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  };
  useEffect(() => {
    const el = box.current, tab = el?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (el && tab) el.scrollLeft = tab.offsetLeft - (el.clientWidth - tab.offsetWidth) / 2;   // the open tab in the middle
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [value]);
  const mask = more.left || more.right
    ? `linear-gradient(90deg, ${more.left ? "transparent, #000 40px" : "#000"}, ${more.right ? "#000 calc(100% - 40px), transparent" : "#000"})` : undefined;
  return (
    <div className="rounded-[12px] bg-card p-1">
      <div ref={box} role="tablist" aria-label={label} onScroll={measure} style={{ maskImage: mask, WebkitMaskImage: mask }}
        className="no-scrollbar relative flex gap-1 overflow-x-auto">
        {options.map(([id, text]) => (
          <button key={id} type="button" role="tab" aria-selected={id === value} onClick={() => onChange(id)}
            className={`h-9 shrink-0 grow whitespace-nowrap rounded-[9px] px-3 text-sm font-semibold ${id === value ? "bg-raised text-fg" : "text-muted"}`}>{text}</button>
        ))}
      </div>
    </div>
  );
}

/** Empty room at the end of a page, so the floating bar covers none of it. */
export const BarRoom = () => <div aria-hidden data-testid="bar-room" className="h-20 desk:hidden" />;

/** The floating action pill at the bottom of a screen; content fades out underneath it. Fixed on the phone, just above
 *  the tab bar: a sticky one slipped under the tab bar while its own section was still low on the page.
 *  `room={false}`: more of the page follows, and the page puts `BarRoom` at its own end. */
export function ActionBar({ children, room = true }: { children: ReactNode; room?: boolean }) {
  return (
    <>
    {room && <BarRoom />}
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(80px+env(safe-area-inset-bottom))] z-10 mx-auto max-w-xl bg-gradient-to-t from-bg via-bg/80 to-transparent px-4 pb-3 pt-8 desk:sticky desk:bottom-0 desk:-mx-4 desk:max-w-none">
      <div className="pointer-events-auto mx-auto flex max-w-md items-center gap-1.5 rounded-full bg-white/[0.08] p-1.5 shadow-[0_10px_30px_-10px_rgb(0_0_0/0.8)] ring-1 ring-white/10 backdrop-blur-xl">
        {children}
      </div>
    </div>
    </>
  );
}

export const pillPrimary = "!min-h-12 flex-1 !rounded-full shadow-[0_6px_20px_-6px_rgb(34_197_94/0.65)]";

/** A status as a coloured dot and a word ("● Done"): quieter than a filled pill. */
export function StatusDot({ tone, children }: { tone: "good" | "bad" | "warn" | "live" | "muted"; children: ReactNode }) {
  const c = { good: "bg-accent text-accent", bad: "bg-danger text-danger", warn: "bg-warn text-warn",
    live: "bg-accent text-accent", muted: "bg-white/30 text-muted" }[tone].split(" ");
  return (
    <span className={`inline-flex items-center gap-1.5 text-xs font-semibold ${c[1]}`}>
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${c[0]}`} />{children}
    </span>
  );
}

/** Small facts on one muted line, separated by middle dots; empty items are skipped. */
export function MetaLine({ items, className = "" }: { items: (ReactNode | null | undefined | false | "")[]; className?: string }) {
  const shown = items.filter((x) => x !== null && x !== undefined && x !== false && x !== "");
  return (
    <span className={`num flex flex-wrap items-center gap-x-1.5 text-xs text-muted ${className}`}>
      {shown.map((x, i) => <span key={i} className="inline-flex items-center gap-1.5">{i > 0 && <span aria-hidden className="text-faint">·</span>}{x}</span>)}
    </span>
  );
}

/** Filament colours as overlapping swatches; past `max` the rest become "+N". */
export function Swatches({ colours, max = 5 }: { colours: string[]; max?: number }) {
  if (!colours.length) return null;
  const shown = colours.slice(0, max);
  return (
    <span className="inline-flex items-center" aria-label={`${colours.length} ${colours.length === 1 ? "colour" : "colours"}`}>
      {shown.map((c, i) => (
        <span key={i} data-testid="colour-dot" className={`h-3 w-3 rounded-full shadow-[inset_0_0_0_1px_rgba(255,255,255,0.28)] ${i ? "ml-1" : ""}`} style={{ backgroundColor: c }} />
      ))}
      {colours.length > max && <span className="num ml-1 text-[11px] text-muted">{`+${colours.length - max}`}</span>}
    </span>
  );
}

/** The app's round tick, as a real checkbox (label it with a <label> around it or `label`). */
export function TickBox({ checked, onChange, label, className = "" }: {
  checked: boolean; onChange: (checked: boolean) => void; label?: string; className?: string;
}) {
  return (
    <span className={`relative grid h-6 w-6 shrink-0 place-items-center ${className}`}>
      <input type="checkbox" aria-label={label} checked={checked} onChange={(e) => onChange(e.target.checked)}
        className="peer m-0 h-6 w-6 cursor-pointer appearance-none rounded-full border border-white/30 checked:border-accent checked:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent" />
      <Check size={14} strokeWidth={3} aria-hidden className="pointer-events-none absolute text-black opacity-0 peer-checked:opacity-100" />
    </span>
  );
}
