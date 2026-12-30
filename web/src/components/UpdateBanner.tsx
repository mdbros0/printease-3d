import { useEffect, useState } from "react";
import { updates } from "../update";
import { Button } from "./ui";

/** "New version of PrintEase 3D · Reload": shown when the phone has downloaded a newer app than the one on screen. */
export function UpdateBanner() {
  const [apply, setApply] = useState(() => updates.current());
  const [later, setLater] = useState(false);
  useEffect(() => updates.subscribe((a) => { setApply(() => a); setLater(false); }), []);
  if (!apply || later) return null;
  return (
    <div role="status" className="fixed inset-x-3 top-[calc(8px+env(safe-area-inset-top))] z-50 mx-auto flex max-w-xl items-center gap-3 rounded-[16px] bg-card px-4 py-2.5 text-sm shadow-lg ring-1 ring-white/10">
      <span className="flex-1 font-semibold">New version of PrintEase 3D</span>
      <Button onClick={() => setLater(true)}>Later</Button>
      <Button kind="primary" onClick={() => apply()}>Reload</Button>
    </div>
  );
}
