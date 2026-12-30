import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Share2 } from "lucide-react";
import { api } from "../api";
import { useToast } from "../toast";
import { visibleInterval } from "../visibleInterval";
import { Button, ICON_SM, Sheet } from "./ui";

type Duration = "1h" | "print" | "24h";
interface Share { url: string; duration: Duration; expires_at: number; viewers: number }
interface Reply { share?: Share | null; max_viewers?: number }

const OPEN_KEY = "printhub.share.open";

const until = (s: Share) => s.duration === "print" ? "Until this print ends"
  : `Until ${new Date(s.expires_at * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}`;

/** Share the camera with someone outside the tailnet: a view-only link that expires. */
export function CameraShare({ printing }: { printing: boolean }) {
  const [data, setData] = useState<Reply | null>(null);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(() => localStorage.getItem(OPEN_KEY) === "1");
  const toggle = () => { localStorage.setItem(OPEN_KEY, open ? "0" : "1"); setOpen(!open); };
  const toast = useToast();
  const share = data?.share;

  useEffect(() => {
    const load = () => { api<Reply>("/api/share").then(setData, () => {}); };
    load();
    return visibleInterval(load, 5000);   // viewer count, and the link ending by itself
  }, []);

  const send = async (url: string) => {
    try {
      if (navigator.share) await navigator.share({ title: "3D printer camera", url });
      else { await navigator.clipboard.writeText(url); toast("Link copied"); }
    } catch { /* closed the sheet, or the browser wants a fresh tap: Send link does that */ }
  };

  const start = async (duration: Duration) => {
    setPicking(false);
    setError("");
    try {
      const r = await api<Reply>("/api/share", { method: "POST", json: { duration } });
      setData(r);
      if (r.share) await send(r.share.url);
    } catch (e) { setError((e as Error).message); }
  };

  const stop = async () => {
    setError("");
    try { setData(await api<Reply>("/api/share", { method: "DELETE" })); toast("Sharing stopped"); }
    catch (e) { setError((e as Error).message); }
  };

  const choices: [Duration, string][] = [["1h", "1 hour"], ...(printing ? [["print", "Until this print ends"] as [Duration, string]] : []), ["24h", "24 hours"]];

  return (
    <>
      {error && <p role="alert" className="px-1 text-sm text-danger">{error}</p>}
      {share ? (
        <section aria-label="Camera sharing" className="rounded-[20px] bg-card px-4 py-1">
          <button type="button" aria-expanded={open} onClick={toggle} className="flex min-h-11 w-full items-center gap-2 text-left">
            <Share2 {...ICON_SM} className="text-accent" />
            <h2 className="flex-1 text-sm font-semibold">Camera is shared</h2>
            <span className="text-xs text-muted">{share.viewers} of {data?.max_viewers} watching</span>
            {open ? <ChevronDown {...ICON_SM} className="text-faint" /> : <ChevronRight {...ICON_SM} className="text-faint" />}
          </button>
          {open && <div className="space-y-3 pt-1 pb-3">
          <p className="text-xs text-muted">{until(share)}</p>
          <p className="truncate rounded-[12px] bg-raised px-3 py-2 text-xs select-all">{share.url}</p>
          <div className="grid grid-cols-2 gap-3">
            <Button kind="primary" onClick={() => void send(share.url)}>Send link</Button>
            <Button onClick={() => void stop()}>Stop sharing</Button>
          </div>
          </div>}
        </section>
      ) : data && (
        <button onClick={() => setPicking(true)}
          className="flex min-h-11 w-full items-center justify-center gap-2 rounded-[12px] bg-card text-sm font-semibold">
          <Share2 {...ICON_SM} />Share camera
        </button>
      )}
      {picking && (
        <Sheet label="Share camera" title="Share camera" onClose={() => setPicking(false)}>
            <p className="text-sm leading-relaxed text-muted">
              Anyone with the link can watch the camera and see the file name and progress. They cannot control anything.
            </p>
            <div className="mt-5 space-y-2">
              {choices.map(([id, text]) => (
                <Button key={id} onClick={() => void start(id)} className="w-full">{text}</Button>
              ))}
            </div>
        </Sheet>
      )}
    </>
  );
}
