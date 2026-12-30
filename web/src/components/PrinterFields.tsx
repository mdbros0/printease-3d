import { useState } from "react";
import { message, post } from "../setup";
import { Button, FIELD, HELP, LABEL } from "./ui";

/** Printer address (typed, or found on the network) and access code. */
export function PrinterFields({ host, code, onHost, onCode, findPath, codeHint }: {
  host: string; code: string; onHost: (v: string) => void; onCode: (v: string) => void; findPath: string; codeHint: string;
}) {
  const [found, setFound] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function find() {
    setBusy(true); setError(""); setFound(null);
    try {
      const r = await post<{ found: string[] }>(findPath);
      setFound(r.found);
      if (r.found.length === 1) onHost(r.found[0]);
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-3">
      <Button className="w-full" onClick={() => void find()} disabled={busy}>{busy ? "Looking…" : "Find my printer"}</Button>
      {found?.length === 1 && <p role="status" className="text-xs text-accent">Found a printer at {found[0]}</p>}
      {found?.length === 0 && <p role="status" className="text-xs text-warn">No printer found. Check that it is on and on the same network, or type its address below.</p>}
      {found && found.length > 1 && (
        <div role="group" aria-label="Printers found" className="flex flex-wrap gap-2">
          {found.map((ip) => (
            <button key={ip} type="button" aria-pressed={host === ip} onClick={() => onHost(ip)}
              className={`min-h-11 rounded-[12px] px-3 text-sm ${host === ip ? "bg-accent/15 ring-2 ring-accent" : "bg-raised"}`}>{ip}</button>
          ))}
        </div>
      )}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      <label className={`block ${LABEL}`}>Printer address
        <input value={host} onChange={(e) => onHost(e.target.value)} placeholder="192.168.1.50" autoComplete="off" spellCheck={false} className={`${FIELD} mt-1`} />
      </label>
      <label className={`block ${LABEL}`}>Access code
        <input value={code} onChange={(e) => onCode(e.target.value)} autoComplete="off" spellCheck={false} className={`${FIELD} mt-1`} />
      </label>
      <p className={HELP}>{codeHint}</p>
    </div>
  );
}
