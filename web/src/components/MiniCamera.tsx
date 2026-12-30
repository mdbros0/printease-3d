import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { miniCamera, useMiniCamera } from "../miniCamera";
import { ICON_SM } from "./ui";

/** Floating live view that follows the user across screens. It shows the same /api/camera/stream
 *  the backend already shares (one upstream), and renders nothing while the full camera is on
 *  screen or the app is in the background. */
export function MiniCamera() {
  const { open, fullShown } = useMiniCamera();
  const [visible, setVisible] = useState(document.visibilityState !== "hidden");
  useEffect(() => {
    const on = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  if (!open || fullShown) return null;
  return (
    <div data-testid="mini-camera"
      className="fixed right-3 bottom-[calc(88px+env(safe-area-inset-bottom))] z-20 w-44 overflow-hidden rounded-[16px] bg-black shadow-[0_10px_30px_-8px_rgb(0_0_0/0.8)] ring-1 ring-white/15 desk:bottom-6 desk:w-64">
      <a href="#printer" aria-label="Open camera" className="block aspect-video">
        {visible && <img src="/api/camera/stream" alt="Camera mini player" className="h-full w-full object-cover" />}
      </a>
      <button aria-label="Close mini player" onClick={() => miniCamera.close()}
        className="absolute top-1 right-1 flex h-8 w-8 items-center justify-center rounded-full bg-black/55 text-white backdrop-blur">
        <X {...ICON_SM} />
      </button>
    </div>
  );
}
