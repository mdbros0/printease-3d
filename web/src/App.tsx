import { UpdateBanner } from "./components/UpdateBanner";
import { UpdateReady } from "./components/UpdateReady";
import { Suspense, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { MiniStatus, PullToRefresh } from "./components/feedback";
import { MiniCamera } from "./components/MiniCamera";
import { Sidebar } from "./components/Sidebar";
import { TABS, TabBar, type Tab } from "./components/TabBar";
import { lazyScreen } from "./lazyScreen";
import { Login } from "./screens/Login";
import { Printer } from "./screens/Printer";
import type { Caps } from "./types";
import { uploadModel } from "./library";
import { takeShared } from "./shareInbox";
import { ToastProvider, useToast } from "./toast";
import { useDesktop } from "./useDesktop";
import { useStatus } from "./useStatus";

const loadLibrary = () => import("./screens/Library").then((m) => m.Library);
const loadMe = () => import("./screens/Me").then((m) => m.Me);
const Library = lazyScreen(loadLibrary);
const Me = lazyScreen(loadMe);
const Setup = lazyScreen(() => import("./screens/Setup").then((m) => m.Setup));
const SetupElsewhere = lazyScreen(() => import("./screens/Setup").then((m) => m.SetupElsewhere));

type Auth = "checking" | "in" | "out" | "setup" | "elsewhere";

/** Old tab names (notification links, bookmarks) still land on the right screen. */
const ALIASES: Record<string, Tab> = { files: "library", live: "printer", controls: "printer", timelapses: "me", settings: "me", maintenance: "me", phone: "me", assistant: "me" };

export function tabFromHash(): Tab {
  const h = location.hash.slice(1).split("/")[0];
  if ((TABS as readonly string[]).includes(h)) return h as Tab;
  return ALIASES[h] ?? "printer";
}

export default function App() {
  const [auth, setAuth] = useState<Auth>("checking");
  const check = useCallback(() => {
    api("/api/auth/me").then(() => setAuth("in"), (e) => {
      const code = e instanceof ApiError ? e.code : "";
      setAuth(code === "setup_needed" ? "setup" : code === "setup_elsewhere" ? "elsewhere" : "out");
    });
  }, []);
  useEffect(check, [check]);

  if (auth === "checking") return null;
  if (auth === "elsewhere") return <Suspense fallback={null}><SetupElsewhere /></Suspense>;
  if (auth === "setup") return <Suspense fallback={null}><Setup onDone={() => { location.hash = "phone"; setAuth("in"); }} /></Suspense>;
  if (auth === "out") return <Login onLoggedIn={() => setAuth("in")} />;
  return <ToastProvider><Shell onUnauthorized={check} /></ToastProvider>;
}

function Shell({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { status, reconnecting } = useStatus(onUnauthorized);
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [caps, setCaps] = useState<Caps | null>(null);
  useEffect(() => { api<Caps>("/api/config").then(setCaps, () => {}); }, []);
  useEffect(() => {
    // We place the page ourselves: the browser's own restore on Back runs before the list has re-rendered.
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    const on = () => {
      setTab(tabFromHash());
      // the browse list puts you back where you were (Browse restores it), so don't jump to the top there
      if (location.hash.replace(/\/$/, "") !== "#library/browse") window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = (t: Tab) => { location.hash = t; setTab(t); window.scrollTo(0, 0); };
  const toast = useToast();
  useEffect(() => {          // files shared to PrintEase 3D from the phone's share sheet
    takeShared().then(async (files) => {
      if (!files.length) return;
      let added = 0, dup = 0, failed = "";
      for (const f of files) {
        try { (await uploadModel(f)).duplicate ? dup++ : added++; } catch (e) { failed = e instanceof Error ? e.message : "failed"; }
      }
      toast(failed ? `Could not add ${files.length > 1 ? "a file" : files[0].name}: ${failed}`
        : `Added ${added} to your library${dup ? `, ${dup} already there` : ""}`, failed ? "error" : "info");
      window.dispatchEvent(new Event("printhub:refresh"));
    }, () => {});
  }, [toast]);

  useEffect(() => {          // the other tabs are fetched once this one is up, so opening them doesn't wait
    const t = setTimeout(() => { void Promise.all([loadLibrary(), loadMe()]).catch(() => {}); }, 1500);
    return () => clearTimeout(t);
  }, []);

  const desktop = useDesktop();
  const screens = (
    <Suspense fallback={<div className="min-h-[60vh]" />}>
      {tab === "printer" && <Printer status={status} reconnecting={reconnecting} caps={caps} onOpenFiles={() => go("library")} />}
      {tab === "library" && <Library status={status} />}
      {tab === "me" && <Me onLoggedOut={onUnauthorized} />}
    </Suspense>
  );

  // One tree for both widths (only classes and the nav change), so crossing 1100 px never
  // remounts a screen and loses an open dialog or typed value.
  return (
    <div className={desktop ? "flex min-h-full" : "min-h-full"}>
      <UpdateBanner />
      <UpdateReady hidden={tab === "me"} />
      {desktop && <Sidebar tab={tab} onChange={go} status={status} />}
      <main className={desktop ? "min-w-0 flex-1" : ""}>
        <div className={desktop ? "mx-auto max-w-[1440px] px-6 pt-4 pb-10"
                                : "mx-auto max-w-xl pb-[calc(96px+env(safe-area-inset-bottom))]"}>
          {tab !== "printer" && <MiniStatus status={status} onOpen={() => go("printer")} />}
          <PullToRefresh onRefresh={() => { window.dispatchEvent(new Event("printhub:refresh")); return new Promise((r) => setTimeout(r, 600)); }}>{screens}</PullToRefresh>
        </div>
      </main>
      <MiniCamera />
      {!desktop && <TabBar tab={tab} onChange={go} />}
    </div>
  );
}
