import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { message, post, toolsReady, type PrinterInfo, type Tools } from "../setup";
import { PrinterFields } from "./PrinterFields";
import { ToolsStatus } from "./ToolsStatus";
import { Button, CARD } from "./ui";

interface Connection { host: string; online: boolean; tools: Tools }
const PATH = "/api/printer-connection";

/** The printer got a new address or access code, or the slicer went missing. */
export function PrinterConnection() {
  const [c, setC] = useState<Connection | null>(null);
  const [host, setHost] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => api<Connection>(PATH).then((r) => { setC(r); setHost((h) => h || r.host); }, (e) => setError(message(e))), []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!c?.tools.running) return;
    const t = setTimeout(() => void load(), 700);
    return () => clearTimeout(t);
  }, [c, load]);

  async function save() {
    setBusy(true); setError(""); setSaved(false);
    try { await post<PrinterInfo>(PATH, { host, code }); setSaved(true); setCode(""); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  }

  if (!c) return <div className={CARD}>{error ? <p role="alert" className="text-xs text-danger">{error}</p> : <p className="text-xs text-muted">Checking…</p>}</div>;
  return (
    <div className="space-y-3">
      <div className={CARD}>
        <p className="text-sm">{c.online ? "Connected" : "Not connected"} · <span className="num">{c.host}</span></p>
        <PrinterFields host={host} code={code} onHost={setHost} onCode={setCode} findPath={`${PATH}/find`}
          codeHint="Leave the code empty to keep the one you use now." />
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
        {saved && <p role="status" className="text-xs text-accent">Saved. Reconnecting…</p>}
        <Button className="w-full" kind="primary" disabled={busy || !host.trim() || (host.trim() === c.host && !code.trim())} onClick={() => void save()}>{busy ? "Testing…" : "Test and save"}</Button>
      </div>
      {!toolsReady(c.tools) && <div className={CARD}><ToolsStatus tools={c.tools} onStart={() => { post<Tools>(`${PATH}/tools`).then((tools) => setC({ ...c, tools }), (e) => setError(message(e))); }} /></div>}
    </div>
  );
}
