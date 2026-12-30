import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Button } from "../components/ui";

/** Sign in with a Prusa account so Printables allows downloads. Only tokens are kept on the server, never the password. */
export function PrintablesAccount({ onConnected }: { onConnected?: () => void }) {
  const [connected, setConnected] = useState<boolean | null>(null);
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [ask, setAsk] = useState(false);
  const told = useRef(false);

  const check = () => api<{ connected: boolean }>("/api/accounts/printables").then((r) => setConnected(r.connected), () => setConnected(false));
  useEffect(() => { void check(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // the sign-in finishes outside the app (a helper on the PC), so keep looking while it is under way
  useEffect(() => {
    if (!url || connected) return;
    const t = setInterval(() => void check(), 2000);
    return () => clearInterval(t);
  }, [url, connected]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (url && connected && !told.current) { told.current = true; onConnected?.(); } }, [url, connected]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start(borrow = false) {
    setError(""); told.current = false;
    try {
      const r = await api<{ url?: string; ask?: boolean }>("/api/accounts/printables/start", { method: "POST", json: { borrow } });
      setAsk(!!r.ask); setUrl(r.url ?? "");
    } catch (e) { setError(e instanceof Error ? e.message : "Sign-in failed"); }
  }

  async function logout() {
    await api("/api/accounts/printables", { method: "DELETE" }).catch(() => {});
    setConnected(false); setUrl("");
  }

  return (
    <div className="rounded-[20px] bg-card p-4">
      <div className="text-sm font-semibold">Printables (Prusa account)</div>
      {connected ? (
        <>
          <p className="mt-2 text-xs text-muted">Signed in. Printables models can be imported from Browse.</p>
          <div className="mt-3"><Button kind="danger" onClick={logout}>Sign out</Button></div>
        </>
      ) : (
        <div className="mt-3 flex flex-col gap-2">
          <p className="text-xs text-muted">Sign in once on the PC that runs PrintEase 3D. After that your phone can download too.</p>
          {ask ? (
            <>
              <p className="text-xs text-muted">PrusaSlicer uses the same sign-in link. PrintEase 3D can borrow it for this sign-in and give it back right after.</p>
              <Button kind="primary" onClick={() => void start(true)}>Borrow it and continue</Button>
            </>
          ) : !url ? (
            <Button kind="primary" onClick={() => void start()}>Start sign-in</Button>
          ) : (
            <>
              <a href={url} target="_blank" rel="noreferrer" className="flex min-h-11 items-center justify-center rounded-[12px] bg-accent text-sm font-semibold text-black">Open Prusa sign-in</a>
              <p className="text-xs text-muted">Sign in there. When the browser asks to open a program (it may be called Python), press Open. This card then says Signed in.</p>
            </>
          )}
          {error && <p role="alert" className="text-xs text-danger">{error}</p>}
          <p className="text-xs text-muted">Your password stays on Prusa's page. This sign-in is unofficial and could stop working; downloading in your browser always works.</p>
        </div>
      )}
    </div>
  );
}
