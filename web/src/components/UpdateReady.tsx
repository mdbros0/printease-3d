import { useEffect, useState } from "react";
import { api } from "../api";
import type { Caps } from "../types";
import { Button } from "./ui";

const KEY = "printease.update.later";

/** Opening the app looks for a newer version now and then; this says so, once per version. */
export function UpdateReady({ hidden }: { hidden: boolean }) {
  const [version, setVersion] = useState("");
  useEffect(() => {
    api<Pick<Caps, "update">>("/api/update/check?auto=true", { method: "POST" })
      .then((r) => { const v = r?.update?.version; if (v && localStorage.getItem(KEY) !== v) setVersion(v); }, () => {});
  }, []);
  if (!version || hidden) return null;
  const done = () => { localStorage.setItem(KEY, version); setVersion(""); };
  return (
    <div role="status" className="fixed inset-x-3 top-[calc(8px+env(safe-area-inset-top))] z-40 mx-auto flex max-w-xl items-center gap-3 rounded-[16px] bg-card px-4 py-2.5 text-sm shadow-lg ring-1 ring-white/10">
      <span className="flex-1 font-semibold">Version {version} is ready</span>
      <Button onClick={done}>Later</Button>
      <Button kind="primary" onClick={() => { done(); location.hash = "settings"; }}>See</Button>
    </div>
  );
}
