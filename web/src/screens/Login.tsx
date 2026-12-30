import { useState } from "react";
import { api, ApiError } from "../api";

export function Login({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/login", { method: "POST", json: { pin } });
      onLoggedIn();
    } catch (err) {
      setPin("");
      setError(err instanceof ApiError && err.status === 401 ? "Wrong PIN" :
        err instanceof Error ? err.message : "Could not log in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto flex h-full max-w-xs flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-semibold">PrintEase 3D</h1>
      <label htmlFor="pin" className="text-sm text-zinc-400">PIN</label>
      <input id="pin" type="password" inputMode="numeric" autoComplete="current-password" autoFocus
        value={pin} onChange={(e) => setPin(e.target.value)}
        className="rounded-xl bg-zinc-900 px-4 py-3 text-lg tracking-widest outline-none focus:ring-2 focus:ring-sky-500" />
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      <button type="submit" disabled={busy || pin.length < 4}
        className="rounded-xl bg-sky-600 py-3 font-medium disabled:opacity-40">Log in</button>
    </form>
  );
}
