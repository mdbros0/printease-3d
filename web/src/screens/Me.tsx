import { useEffect, useState } from "react";
import { autoSliceOn, setAutoSlice } from "../autoslice";
import { PresetBackup } from "../components/PresetBackup";
import { ChevronDown } from "lucide-react";
import { ICON_SM, Tabs, Toggle } from "../components/ui";
import { PhoneCard } from "../components/PhoneCard";
import { PrinterConnection } from "../components/PrinterConnection";
import { BambuAccount } from "./BambuAccount";
import { PrintablesAccount } from "./PrintablesAccount";
import { ThingiverseAccount } from "./ThingiverseAccount";
import { SpoolsScreen } from "./SpoolsScreen";
import { Stats } from "../components/Stats";
import { Maintenance } from "../components/Maintenance";
import { LogoutButton, Version, Settings } from "./Settings";
import { AssistantCard } from "../components/AssistantCard";
import { UpdateCard } from "../components/UpdateCard";
import { Timelapses } from "./Timelapses";

type Group = "printing" | "settings";
const KEY = "printhub.me.group";
/** #settings opens Settings; #maintenance / #timelapses open Printing; plain #me keeps the last group. */
function groupFromHash(): Group | null {
  const h = location.hash.slice(1).split("/")[0];
  return h === "settings" || h === "phone" || h === "assistant" ? "settings" : h === "maintenance" || h === "timelapses" ? "printing" : null;
}

/** A Me section whose body folds away; open/closed is remembered per section. A link to it (#maintenance) opens it. */
function Fold({ id, title, open: dflt, children }: { id: string; title: string; open?: boolean; children: React.ReactNode }) {
  const key = `printhub.me.open.${id}`;
  const linked = () => location.hash.slice(1).split("/")[0] === id;
  const [open, setOpenState] = useState(() => linked() || (localStorage.getItem(key) ?? (dflt ? "1" : "0")) === "1");
  const setOpen = (v: boolean) => { setOpenState(v); localStorage.setItem(key, v ? "1" : "0"); };
  useEffect(() => {
    const on = () => { if (linked()) setOpenState(true); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return (
    <section id={id} className="min-w-0 scroll-mt-4">
      <h2 className="mt-6 mb-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
          className="flex min-h-11 w-full items-center justify-between rounded-[12px] px-1 text-left text-base font-semibold">
          {title}
          <ChevronDown {...ICON_SM} aria-hidden className={`text-muted transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      </h2>
      {open && children}
    </section>
  );
}

export function Me({ onLoggedOut }: { onLoggedOut?: () => void }) {
  const [auto, setAuto] = useState(autoSliceOn);
  const [group, setGroupState] = useState<Group>(() => groupFromHash() ?? (localStorage.getItem(KEY) === "settings" ? "settings" : "printing"));
  const setGroup = (g: Group) => { setGroupState(g); localStorage.setItem(KEY, g); };
  useEffect(() => {
    const on = () => { const g = groupFromHash(); if (g) setGroupState(g); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return (
    <div className="px-4 pt-4">
      <header className="mb-4">
        <h1 className="text-2xl font-bold tracking-tight">Me</h1>
        <p className="mt-0.5 text-xs font-medium text-muted">{group === "printing" ? "Spools, stats, maintenance and timelapses" : "Notifications, slicing, backup and accounts"}</p>
      </header>
      <Tabs label="Me" value={group} options={[["printing", "Printing"], ["settings", "Settings"]] as const} onChange={setGroup} />
      {group === "printing" ? (
        <div key="printing" className="desk:grid desk:grid-cols-2 desk:items-start desk:gap-6">
          <Fold id="spools" title="Spools" open><SpoolsScreen /></Fold>
          <Fold id="stats" title="Stats" open><Stats /></Fold>
          <Fold id="maintenance" title="Maintenance"><Maintenance /></Fold>
          <Fold id="timelapses" title="Timelapses"><Timelapses /></Fold>
        </div>
      ) : (
        <div key="settings" className="desk:grid desk:grid-cols-2 desk:items-start desk:gap-6">
          <div className="desk:col-span-2 empty:hidden"><UpdateCard /></div>
          <Fold id="phone" title="Use on your phone"><PhoneCard /></Fold>
          <Fold id="printer-connection" title="Printer connection"><PrinterConnection /></Fold>
          <Fold id="notifications" title="Notifications" open><Settings /></Fold>
          <Fold id="slicing" title="Slicing">
            <div className="rounded-[20px] bg-card p-4">
              <div className="flex items-center justify-between gap-3">
                <span className="text-sm font-semibold">Slice in the background when I open a model</span>
                <Toggle label="Slice in the background" on={auto} onChange={() => { setAuto(!auto); setAutoSlice(!auto); }} />
              </div>
              <p className="mt-2 text-xs text-muted">Starts slicing with the current settings so Slice is instant. Uses server CPU for models you may never print.</p>
            </div>
          </Fold>
          <Fold id="assistant" title="Connect your AI"><AssistantCard /></Fold>
          <Fold id="backup" title="Backup"><PresetBackup /></Fold>
          <Fold id="accounts" title="Accounts"><div className="space-y-3"><BambuAccount /><PrintablesAccount /><ThingiverseAccount /></div></Fold>
          <div className="mt-8 mb-6 desk:col-span-2"><LogoutButton onLoggedOut={onLoggedOut} /><Version /></div>
        </div>
      )}
      <div className="h-6" />
    </div>
  );
}
