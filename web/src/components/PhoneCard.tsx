import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { message, post } from "../setup";
import { Button, CARD, HELP } from "./ui";

interface Phone { step: "install" | "login" | "enable" | "allow" | "busy" | "ready"; url: string; qr?: string[]; error?: string }

/** A QR code from rows of 0/1; always dark on white with the quiet zone, so any camera reads it. */
export function Qr({ rows, label }: { rows: string[]; label: string }) {
  const n = rows.length + 8;
  const d = rows.flatMap((r, y) => [...r].map((c, x) => (c === "1" ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join("");
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${n} ${n}`} shapeRendering="crispEdges" className="w-full max-w-56 rounded-[12px] bg-white">
      <path d={d} fill="#000" />
    </svg>
  );
}

const linkCls = "flex min-h-11 items-center justify-center rounded-[12px] bg-accent px-4 text-sm font-semibold text-black";

/** Gets the app onto the phone, one step at a time, through the user's own private Tailscale network. */
export function PhoneCard() {
  const [p, setP] = useState<Phone | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<Phone>("/api/phone").then(setP, (e) => setError(message(e))), []);
  useEffect(() => { void load(); }, [load]);
  // installing and signing in happen outside this page: look again when the user comes back to it
  useEffect(() => {
    if (!p || p.step === "ready" || p.step === "allow") return;
    const on = () => { if (document.visibilityState === "visible") void load(); };
    window.addEventListener("focus", on);
    document.addEventListener("visibilitychange", on);
    return () => { window.removeEventListener("focus", on); document.removeEventListener("visibilitychange", on); };
  }, [p, load]);

  async function enable() {
    setBusy(true); setError("");
    try { setP(await post<Phone>("/api/phone")); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }

  const again = <Button className="w-full" onClick={() => void load()}>Check again</Button>;
  return (
    <div className={CARD}>
      {!p && !error && <p className={HELP}>Checking…</p>}
      {p?.step === "install" && <>
        <p className="text-sm">Your phone reaches this PC through Tailscale, a free private network. It works at home and away, and nothing is open to the internet.</p>
        <a href={p.url} target="_blank" rel="noreferrer" className={linkCls}>Get Tailscale for this PC</a>
        {again}
      </>}
      {p?.step === "login" && <>
        <p className="text-sm">Open Tailscale on this PC and sign in.</p>
        {p.url && <a href={p.url} target="_blank" rel="noreferrer" className={linkCls}>Sign in</a>}
        {p.error && <p className={HELP}>{p.error}</p>}
        {again}
      </>}
      {p?.step === "enable" && <>
        <p className="text-sm">Tailscale is ready. Switch on the private address for your own devices.</p>
        <Button className="w-full" kind="primary" disabled={busy} onClick={() => void enable()}>{busy ? "Switching on…" : "Switch on"}</Button>
      </>}
      {p?.step === "allow" && <>
        <p className="text-sm">Tailscale asks you to allow this once. Press Enable on its page, then come back.</p>
        <a href={p.url} target="_blank" rel="noreferrer" className={linkCls}>Open Tailscale's page</a>
        <Button className="w-full" disabled={busy} onClick={() => void enable()}>{busy ? "Checking…" : "I allowed it"}</Button>
      </>}
      {p?.step === "busy" && <p className="text-sm text-warn">Another program on this PC already uses its Tailscale address, so it was left alone.</p>}
      {p?.step === "ready" && <>
        <ol className="list-decimal space-y-1 pl-5 text-sm">
          <li>Install Tailscale on your phone and sign in with the same account.</li>
          <li>Scan this code with the phone's camera.</li>
          <li>Enter your PIN, then choose Add to Home Screen in the browser's menu.</li>
        </ol>
        {p.qr && <Qr rows={p.qr} label="QR code with the app's address" />}
        <a href={p.url} className="block text-xs break-all text-muted underline">{p.url}</a>
      </>}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}
