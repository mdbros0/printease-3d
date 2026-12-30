import { useEffect, useState } from "react";
import { api } from "../api";
import { Button, FIELD, LABEL } from "../components/ui";
import { message } from "../setup";

const PATH = "/api/accounts/thingiverse";

/** Thingiverse's official API: each person uses their own free, read-only App Token. */
export function ThingiverseAccount({ onConnected }: { onConnected?: () => void }) {
  const [connected, setConnected] = useState<boolean | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { api<{ connected: boolean }>(PATH).then((r) => setConnected(r.connected), () => setConnected(false)); }, []);

  const send = async (init: RequestInit & { json?: unknown }) => {
    setError("");
    try { const r = await api<{ connected: boolean }>(PATH, init); setConnected(r.connected); setToken(""); if (r.connected) onConnected?.(); } catch (e) { setError(message(e)); }
  };
  return (
    <div className="space-y-3 rounded-[20px] bg-card p-4">
      <div className="text-sm font-semibold">Thingiverse</div>
      {connected ? <>
        <p className="text-xs text-muted">Connected with your App Token.</p>
        <Button className="w-full" kind="danger" onClick={() => void send({ method: "DELETE" })}>Remove token</Button>
      </> : <>
        <p className="text-xs text-muted">Make a free app at <a className="underline" href="https://www.thingiverse.com/developers" target="_blank" rel="noreferrer">thingiverse.com/developers</a> and paste its App Token here.</p>
        <label className={`block ${LABEL}`}>App Token
          <input value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false} className={`${FIELD} mt-1`} />
        </label>
        <Button className="w-full" kind="primary" disabled={!token.trim()} onClick={() => void send({ method: "PUT", json: { token: token.trim() } })}>Save</Button>
      </>}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}
