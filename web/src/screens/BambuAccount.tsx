import { useEffect, useState } from "react";
import { api } from "../api";
import { Button } from "../components/ui";

const field = "h-11 w-full rounded-[12px] border border-white/10 bg-raised px-3 text-sm text-fg outline-none placeholder:text-faint";

/** Sign in to Bambu Cloud so MakerWorld downloads work. Only a token is kept on the server, never the password. */
export function BambuAccount({ onConnected }: { onConnected?: () => void }) {
  const [connected, setConnected] = useState<boolean | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [withPassword, setWithPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { api<{ connected: boolean }>("/api/accounts/bambu").then((r) => setConnected(r.connected), () => setConnected(false)); }, []);

  async function login() {
    setBusy(true); setError("");
    try {
      const r = await api<{ status: string }>("/api/accounts/bambu/login", { method: "POST", json: { email, password: needCode || !withPassword ? "" : password, code } });
      if (r.status === "ok") { setConnected(true); setPassword(""); setCode(""); setNeedCode(false); onConnected?.(); }
      else setNeedCode(true);
    } catch (e) { setError(e instanceof Error ? e.message : "Login failed"); }
    setBusy(false);
  }

  async function logout() {
    await api("/api/accounts/bambu", { method: "DELETE" }).catch(() => {});
    setConnected(false);
  }

  return (
    <div className="rounded-[20px] bg-card p-4">
      <div className="text-sm font-semibold">MakerWorld (Bambu account)</div>
      {connected ? (
        <>
          <p className="mt-2 text-xs text-muted">Signed in. MakerWorld models can be imported from Browse.</p>
          <div className="mt-3"><Button kind="danger" onClick={logout}>Sign out</Button></div>
        </>
      ) : (
        <form className="mt-3 flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void login(); }}>
          <input className={field} type="email" autoComplete="username" placeholder="Bambu e-mail" aria-label="Bambu e-mail" value={email} onChange={(e) => setEmail(e.target.value)} />
          {needCode ? (
            <input className={field} inputMode="numeric" autoComplete="one-time-code" placeholder="Code from the e-mail Bambu sent" aria-label="Verification code" value={code} onChange={(e) => setCode(e.target.value)} />
          ) : withPassword && (
            <input className={field} type="password" autoComplete="current-password" placeholder="Password" aria-label="Bambu password" value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
          {error && <p role="alert" className="text-xs text-danger">{error}</p>}
          <button type="submit" disabled={busy || !email || (needCode ? !code : withPassword && !password)}
            className="flex min-h-11 items-center justify-center rounded-[12px] bg-accent px-4 text-sm font-semibold text-black disabled:opacity-40">
            {busy ? "Signing in…" : needCode ? "Verify" : withPassword ? "Sign in" : "E-mail me a code"}
          </button>
          <button type="button" className="min-h-11 text-xs font-semibold text-muted underline"
            onClick={() => { setError(""); if (needCode) { setNeedCode(false); setCode(""); } else setWithPassword(!withPassword); }}>
            {needCode ? "Start again" : withPassword ? "Use an e-mailed code instead" : "Use my password instead"}
          </button>
          <p className="text-xs text-muted">Only needed for downloads. This sign-in is unofficial and could stop working; downloading in your browser always works.</p>
        </form>
      )}
    </div>
  );
}
