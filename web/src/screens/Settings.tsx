import { useEffect, useState } from "react";
import { Bell, BellOff, BellRing, ChevronDown, LogOut } from "lucide-react";
import { api } from "../api";
import { Banner, Button, ICON_SM, Toggle } from "../components/ui";

const LABELS: [string, string][] = [
  ["started", "Print started"], ["first_layer_done", "First layer done"], ["paused", "Paused"],
  ["runout", "Filament runout"], ["error", "Printer error"], ["finished", "Print finished"],
  ["bed_cooled", "Bed cooled"], ["offline", "Printer offline during a print"], ["spool_low", "Spool low"], ["maintenance_due", "Maintenance due"], ["scheduled_start", "Scheduled print"],
];

export function urlB64ToUint8Array(b64: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

/** What to quote when reporting a problem. */
export function Version() {
  const [v, setV] = useState("");   // the version, and when a test build was made
  useEffect(() => { api<{ version?: string; test_build?: string | null }>("/api/config").then((r) => setV(r?.version ? r.version + (r.test_build ? ` · test build, ${r.test_build}` : "") : ""), () => {}); }, []);
  return v ? <p className="mt-4 text-center text-xs text-faint">PrintEase 3D {v}</p> : null;
}

export function LogoutButton({ onLoggedOut }: { onLoggedOut?: () => void }) {
  async function logout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    onLoggedOut?.();
  }
  return <Button onClick={logout} className="w-full"><LogOut {...ICON_SM} />Log out</Button>;
}

export function Settings() {
  const [sub, setSub] = useState<PushSubscription | null>(null);
  const [prefs, setPrefs] = useState<Record<string, boolean> | null>(null);
  const [showAlerts, setShowAlerts] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const supported = pushSupported();

  useEffect(() => {
    api<Record<string, boolean>>("/api/push/prefs").then(setPrefs, () => {});
    if (supported) navigator.serviceWorker.ready.then((r) => r.pushManager.getSubscription()).then(setSub, () => {});
  }, [supported]);

  async function enable() {
    setError("");
    try {
      if ((await Notification.requestPermission()) !== "granted") {
        setError("Notifications are blocked. Allow them for this site in the browser's settings.");
        return;
      }
      const reg = await navigator.serviceWorker.ready;
      const { key } = await api<{ key: string }>("/api/push/key");
      const s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(key) });
      await api("/api/push/subscribe", { method: "POST", json: s.toJSON() });
      setSub(s);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function disable() {
    if (!sub) return;
    const endpoint = sub.toJSON().endpoint;
    await sub.unsubscribe().catch(() => {});
    await api("/api/push/unsubscribe", { method: "POST", json: { endpoint } }).catch(() => {});
    setSub(null);
    setInfo("");
  }

  async function test() {
    setInfo("");
    try {
      let r = await api<{ sent: number }>("/api/push/test", { method: "POST" });
      if (r.sent === 0 && sub) {
        // the server dropped this phone's subscription (the push service called it gone): start a fresh one and retry once
        await sub.unsubscribe().catch(() => {});
        setSub(null);
        await enable();
        r = await api<{ sent: number }>("/api/push/test", { method: "POST" });
      }
      setInfo(r.sent > 0 ? `Sent to ${r.sent} device${r.sent === 1 ? "" : "s"}.`
        : "Sent to 0 devices. This phone's notifications are not registered; tap Turn off, then Turn on.");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function toggle(kind: string) {
    if (!prefs) return;
    try {
      setPrefs(await api<Record<string, boolean>>("/api/push/prefs", { method: "PUT", json: { [kind]: !prefs[kind] } }));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="space-y-3">
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      <section className="rounded-[20px] bg-card p-4">
        {!supported ? (
          <p className="text-sm leading-relaxed text-muted">
            This browser cannot receive notifications here. On iPhone, use Share → Add to Home Screen,
            then open PrintEase 3D from the home screen.
          </p>
        ) : sub ? (
          <div className="grid grid-cols-2 gap-3">
            <Button kind="primary" onClick={test}><BellRing {...ICON_SM} />Send test</Button>
            <Button onClick={disable}><BellOff {...ICON_SM} />Turn off</Button>
          </div>
        ) : (
          <Button kind="primary" onClick={enable} className="w-full"><Bell {...ICON_SM} />Enable notifications</Button>
        )}
        {info && <p className="mt-3 text-sm font-medium text-accent">{info}</p>}
        {prefs && (
          <button type="button" aria-expanded={showAlerts} onClick={() => setShowAlerts(!showAlerts)}
            className="mt-3 flex min-h-11 w-full items-center justify-between rounded-[12px] text-left text-sm">
            <span className="font-semibold">Which alerts</span>
            <span className="flex items-center gap-1.5 text-xs text-muted">
              {`${LABELS.filter(([k]) => prefs[k]).length} of ${LABELS.length} on`}
              <ChevronDown {...ICON_SM} className={`transition-transform ${showAlerts ? "rotate-180" : ""}`} />
            </span>
          </button>
        )}
        {prefs && showAlerts && (
          <ul className="mt-1 divide-y divide-white/5">
            {LABELS.map(([kind, label]) => (
              <li key={kind} className="flex min-h-12 items-center justify-between text-sm">
                <span>{label}</span>
                <Toggle label={label} on={!!prefs[kind]} onChange={() => toggle(kind)} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
