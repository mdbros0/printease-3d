import { useEffect, useState } from "react";
import { api } from "../api";
import { message } from "../setup";
import type { Caps } from "../types";
import { Button, CARD, CARD_TITLE, HELP } from "./ui";

/** Shown when a newer version is out (only the installed Windows app looks for one). */
export function UpdateCard() {
  const [c, setC] = useState<Caps | null>(null);
  const [target, setTarget] = useState("");
  const [error, setError] = useState("");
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
  if (!c?.update) return null;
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
