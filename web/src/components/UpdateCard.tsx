import { useEffect, useState } from "react";
import { api } from "../api";
import { message } from "../setup";
import type { Caps } from "../types";
import { Button, CARD, CARD_TITLE, HELP } from "./ui";

function when(t: number): string {
  const min = Math.floor((Date.now() / 1000 - t) / 60);
  return min < 1 ? "just now" : min < 60 ? `${min} min ago` : min < 1440 ? `${Math.floor(min / 60)} h ago` : `${Math.floor(min / 1440)} d ago`;
}

/** The version, a button to look for a newer one, and Update when there is one (only in the installed Windows app). */
export function UpdateCard() {
  const [c, setC] = useState<Caps | null>(null);
  const [target, setTarget] = useState("");
  const [error, setError] = useState("");
  const [looking, setLooking] = useState(false);
  useEffect(() => { api<Caps>("/api/config").then(setC, () => {}); }, []);
  useEffect(() => {      // the app goes away for a moment while it is replaced
    if (!target) return;
    const began = Date.now();
    const t = setInterval(() => void api<Caps>("/api/config").then((n) => {
      if (n.version === target) location.reload();
      else if (n.update?.error || Date.now() - began > 300_000) { setTarget(""); setError(n.update?.error || "The update did not finish. Look at the PC."); }
    }, () => {}), 3000);
    return () => clearInterval(t);
  }, [target]);
  if (!c || (!c.update && !c.can_update)) return null;
  const look = async () => {
    setError(""); setLooking(true);
    try { setC({ ...c, ...await api<Pick<Caps, "update" | "checked">>("/api/update/check", { method: "POST" }) }); }
    catch (e) { setError(message(e)); }
    setLooking(false);
  };
  if (!c.update) return (
    <section aria-label="Update" className={`mt-4 ${CARD}`}>
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className={CARD_TITLE}>Version {c.version}</p>
          <p role="status" className={HELP}>{looking ? "Checking…" : c.checked ? `Up to date · ${when(c.checked)}` : "Not checked yet"}</p>
        </div>
        <Button className="shrink-0" disabled={looking} onClick={() => void look()}>Check for updates</Button>
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </section>
  );
  const next = c.update;
  const go = async () => {
    setError("");
    try { await api("/api/update", { method: "POST" }); setTarget(next.version); } catch (e) { setError(message(e)); }
  };
  return (
    <section aria-label="Update" className={`mt-4 ${CARD}`}>
      <p className={CARD_TITLE}>Version {next.version} is ready</p>
      <p className={HELP}>{target ? "Updating. The app comes back by itself in a minute or two." : "Your library, history and settings stay."}</p>
      <Button kind="primary" className="w-full" disabled={!!target} onClick={() => void go()}>{target ? "Updating…" : "Update now"}</Button>
      {(error || (!target && next.error)) && <p role="alert" className="text-xs text-danger">{error || next.error}</p>}
    </section>
  );
}
