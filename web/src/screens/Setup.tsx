import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { PrinterFields } from "../components/PrinterFields";
import { ToolsStatus } from "../components/ToolsStatus";
import { Button, CARD, FIELD, HELP, LABEL } from "../components/ui";
import { message, post, toolsReady, type PrinterInfo, type SetupState } from "../setup";

function Step({ n, title, done, children }: { n: number; title: string; done: boolean; children: React.ReactNode }) {
  return (
    <section aria-label={title} className={CARD}>
      <h2 className="flex items-center gap-3 text-base font-semibold">
        <span aria-hidden className={`num grid h-7 w-7 shrink-0 place-items-center rounded-full text-sm ${done ? "bg-accent text-black" : "bg-raised"}`}>{done ? "✓" : n}</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

/** First run, on the PC PrintEase 3D is installed on: slicer, printer, PIN. Then the server switches to the full app. */
export function Setup({ onDone }: { onDone: () => void }) {
  const [st, setSt] = useState<SetupState | null>(null);
  const [host, setHost] = useState("");
  const [code, setCode] = useState("");
  const [printer, setPrinter] = useState<PrinterInfo | null>(null);
  const [printerError, setPrinterError] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "printer" | "finish">("");
  const auto = useRef(false);

  const load = useCallback(() => api<SetupState>("/api/setup").then(setSt, (e) => setError(message(e))), []);
  const startTools = useCallback(() => { post<SetupState>("/api/setup/tools").then(setSt, (e) => setError(message(e))); }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (st?.printer_host) setHost((h) => h || st.printer_host); }, [st?.printer_host]);
  // the profiles are tiny, so get them without asking; OrcaSlicer is big, so that waits for the button
  useEffect(() => {
    if (!st || auto.current || !st.tools.orca || st.tools.profiles) return;
    auto.current = true;
    startTools();
  }, [st, startTools]);
  useEffect(() => {
    if (!st?.tools.running) return;
    const t = setTimeout(() => void load(), 700);
    return () => clearTimeout(t);
  }, [st, load]);

  async function connect() {
    setBusy("printer"); setPrinterError(""); setPrinter(null);
    try { setPrinter(await post<PrinterInfo>("/api/setup/printer", { host, code })); await load(); }
    catch (e) { setPrinterError(message(e)); } finally { setBusy(""); }
  }

  async function finish() {
    setBusy("finish"); setError("");
    try { await post("/api/setup/finish", { pin }); } catch (e) { setError(message(e)); setBusy(""); return; }
    for (let i = 0; i < 60; i++) {             // the full app starts at the same address
      await new Promise((r) => setTimeout(r, 500));
      try { await api("/api/auth/me"); onDone(); return; } catch { /* not up yet */ }
    }
    setBusy(""); setError("PrintEase 3D is taking long to start. Reload this page in a moment.");
  }

  if (!st) return error ? <p role="alert" className="p-6 text-sm text-danger">{error}</p> : null;
  const ready = toolsReady(st.tools);
  return (
    <div className="mx-auto max-w-lg space-y-4 px-4 py-8">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Welcome to PrintEase 3D</h1>
        <p className="mt-1 text-sm text-muted">Three steps, then you can print from your phone.</p>
      </header>
      <Step n={1} title="Slicer" done={ready}><ToolsStatus tools={st.tools} onStart={startTools} /></Step>
      <Step n={2} title="Your printer" done={st.printer_ok}>
        <PrinterFields host={host} code={code} onHost={setHost} onCode={setCode} findPath="/api/setup/find"
          codeHint="On the printer's screen, open the network settings and turn on LAN Only. The access code is shown there." />
        {printerError && <p role="alert" className="text-sm text-danger">{printerError}</p>}
        {printer && <p role="status" className="text-sm text-accent">Connected{printer.name || printer.model ? ` to ${printer.name || printer.model}` : ""}</p>}
        <Button className="w-full" kind="primary" onClick={() => void connect()} disabled={!!busy || !host.trim() || !code.trim()}>{busy === "printer" ? "Testing…" : "Test connection"}</Button>
      </Step>
      <Step n={3} title="Choose a PIN" done={pin.length >= 4}>
        <label className={`block ${LABEL}`}>PIN (4 or more digits)
          <input value={pin} onChange={(e) => setPin(e.target.value)} inputMode="numeric" autoComplete="off" className={`${FIELD} num mt-1 tracking-widest`} />
        </label>
        <p className={HELP}>You enter it once on each phone or computer.</p>
      </Step>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      <Button className="w-full" kind="primary" onClick={() => void finish()} disabled={!!busy || !ready || !st.printer_ok || pin.length < 4}>
        {busy === "finish" ? "Starting…" : "Finish"}
      </Button>
      <p className={HELP}>Not affiliated with Elegoo.</p>
    </div>
  );
}

export function SetupElsewhere() {
  return (
    <div className="mx-auto flex h-full max-w-xs flex-col justify-center gap-3 p-6">
      <h1 className="text-2xl font-semibold">Almost there</h1>
      <p className="text-sm text-muted">Finish the setup on the PC where PrintEase 3D is installed. Then open this page again.</p>
    </div>
  );
}
