import { CircleUser, FolderOpen, Printer, type LucideIcon } from "lucide-react";
import type { PrinterState } from "../types";
import type { Tab } from "./TabBar";
import { ICON } from "./ui";

const ITEMS: [Tab, string, LucideIcon][] = [["printer", "Printer", Printer], ["library", "Library", FolderOpen], ["me", "Me", CircleUser]];

/** Desktop navigation (>= 1100 px): replaces the bottom tab bar. */
export function Sidebar({ tab, onChange, status }: { tab: Tab; onChange: (t: Tab) => void; status: PrinterState | null }) {
  const online = !!status?.online;
  return (
    <aside className="sticky top-0 flex h-screen w-[220px] shrink-0 flex-col border-r border-line bg-[#131315] px-3 py-5">
      <div className="mb-6 flex items-center gap-2.5 px-2">
        <img src="/favicon.svg" alt="" className="h-7 w-7 rounded-[8px]" />
        <span className="text-base font-bold">PrintEase 3D</span>
      </div>
      <nav aria-label="Main" className="flex flex-col gap-1">
        {ITEMS.map(([t, label, Icon]) => (
          <button key={t} onClick={() => onChange(t)} aria-current={t === tab ? "page" : undefined}
            className={`flex h-10 items-center gap-3 rounded-[12px] px-3 text-sm font-medium ${t === tab ? "bg-raised text-fg" : "text-muted hover:bg-raised/60 hover:text-fg"}`}>
            <Icon {...ICON} aria-hidden="true" />{label}
          </button>
        ))}
      </nav>
      <div className="mt-auto px-2">
        <p className="truncate text-sm font-semibold">Centauri Carbon 2</p>
        <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
          <span className={`h-2 w-2 rounded-full ${online ? "bg-accent" : "bg-zinc-600"}`} />
          {status ? (online ? "Online" : "Offline") : "Connecting"}
        </p>
      </div>
    </aside>
  );
}
