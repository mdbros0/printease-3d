import { useRef, useState } from "react";
import { Eye, EyeOff, LoaderCircle } from "lucide-react";
import { api, ApiError } from "../api";
import { ICON } from "../components/ui";

export function Login({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState(false);
  const [shaking, setShaking] = useState(false);
  const field = useRef<HTMLInputElement>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || pin.length < 4) return;
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/login", { method: "POST", json: { pin } });
      onLoggedIn();
    } catch (err) {
      setPin("");
      setShaking(true);
      field.current?.focus();
      setError(err instanceof ApiError && err.status === 401 ? "Wrong PIN" :
        err instanceof Error ? err.message : "Could not log in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-glow flex min-h-full flex-col items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <img src="/favicon.svg" alt="" width={72} height={72} className="rounded-[18px] shadow-lg ring-1 ring-white/10" />
          <h1 className="mt-5 text-2xl font-bold tracking-tight">PrintEase 3D</h1>
          <p className="mt-1 text-sm text-muted">Enter your PIN to continue</p>
        </div>
        <form onSubmit={submit} className="space-y-3 rounded-card bg-card p-4">
          <div onAnimationEnd={() => setShaking(false)} className={`relative ${shaking ? "shake" : ""}`}>
            <label htmlFor="pin" className="sr-only">PIN</label>
            <input ref={field} id="pin" type={shown ? "text" : "password"} inputMode="numeric" autoComplete="current-password" autoFocus
              value={pin} onChange={(e) => { setPin(e.target.value); setError(""); }} aria-invalid={!!error}
              aria-describedby={error ? "pin-error" : undefined}
              className={`num h-14 w-full rounded-[14px] bg-raised px-14 text-center text-2xl font-semibold tracking-[0.3em] text-fg outline-none focus:ring-2 ${error ? "ring-2 ring-danger/70 focus:ring-danger/70" : "focus:ring-accent"}`} />
            <button type="button" aria-label={shown ? "Hide PIN" : "Show PIN"} onClick={() => setShown(!shown)}
              className="absolute inset-y-0 right-1 my-auto grid h-11 w-11 place-items-center rounded-full text-muted">
              {shown ? <EyeOff {...ICON} /> : <Eye {...ICON} />}
            </button>
          </div>
          {error && <p id="pin-error" role="alert" className="text-center text-sm text-danger">{error}</p>}
          <button type="submit" aria-label="Log in" disabled={busy || pin.length < 4}
            className="flex h-12 w-full items-center justify-center rounded-[14px] bg-accent text-sm font-semibold text-black transition-opacity disabled:opacity-40">
            {busy ? <LoaderCircle {...ICON} className="animate-spin" /> : "Log in"}
          </button>
        </form>
      </div>
    </main>
  );
}
