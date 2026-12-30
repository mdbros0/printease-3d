import { CircleUser, FolderOpen, Printer, type LucideIcon } from "lucide-react";
import { ICON } from "./ui";

export const TABS = ["library", "printer", "me"] as const;
export type Tab = (typeof TABS)[number];
const ITEMS: Record<Tab, [string, LucideIcon]> = { library: ["Library", FolderOpen], printer: ["Printer", Printer], me: ["Me", CircleUser] };

export function TabBar({ tab, onChange }: { tab: Tab; onChange: (t: Tab) => void }) {
  return (
    <nav className="pointer-events-none fixed inset-x-0 bottom-0 z-20 px-4 pb-[calc(10px+env(safe-area-inset-bottom))]">
      <div className="pointer-events-auto mx-auto flex max-w-sm gap-1 rounded-full bg-[#1a1a1d]/80 p-1.5 shadow-[0_10px_30px_-10px_rgb(0_0_0/0.8)] ring-1 ring-white/10 backdrop-blur-xl">
        {TABS.map((t) => {
          const [label, Icon] = ITEMS[t];
          return (
            <button key={t} onClick={() => onChange(t)} aria-current={t === tab ? "page" : undefined}
              className={`flex h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-full text-[11px] font-medium transition-colors ${t === tab ? "bg-white/10 text-accent" : "text-faint active:bg-white/5"}`}>
              <Icon {...ICON} aria-hidden="true" />{label}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
