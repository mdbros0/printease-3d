import { useEffect, useRef, useState } from "react";
import { Clapperboard, Lightbulb, LightbulbOff, Maximize2, Minimize2, PictureInPicture2, RotateCw } from "lucide-react";
import { miniCamera } from "../miniCamera";
import { openSystemPip } from "../systemPip";
import { useZoom } from "../useZoom";
import { useToast } from "../toast";
import { ICON_SM } from "./ui";

/** The shared MJPEG stream with its overlays. Unmounted while the app is in the background, so
 *  the backend can close its one upstream connection to the printer when nobody is looking. */
export function Camera({ lightOn, onLight, lightDisabled }: {
  lightOn?: boolean | null; onLight?: () => void; lightDisabled?: boolean;
}) {
  const [visible, setVisible] = useState(document.visibilityState !== "hidden");
  const box = useRef<HTMLDivElement>(null);
  const toast = useToast();
  const float = async () => {
    const how = await openSystemPip();
    if (how === "fullscreen") toast("Now go to your home screen and the video keeps floating");
    else if (!how) miniCamera.open();
  };
  useEffect(() => {
    const on = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  const zoom = useZoom();
  const [full, setFull] = useState(false);
  useEffect(() => {
    const on = () => {
      const now = !!box.current && document.fullscreenElement === box.current;
      setFull(now);
      zoom.reset();
      if (!now) screen.orientation?.unlock?.();
    };
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const toggleFull = () => {
    if (full) document.exitFullscreen?.().catch(() => {});
    else box.current?.requestFullscreen?.().catch(() => {});
  };
  // turns the picture even when the phone's auto-rotate is off
  const rotate = () => {
    const o = screen.orientation as ScreenOrientation & { lock?: (to: string) => Promise<void> };
    o?.lock?.(o.type.startsWith("portrait") ? "landscape" : "portrait")?.catch(() => toast("Turn your phone to rotate"));
  };
  useEffect(() => miniCamera.fullShown(), []);   // the mini-player steps aside while this is mounted
  const chip = "absolute flex h-8 items-center gap-1.5 rounded-full bg-black/55 px-3 text-xs font-semibold text-white backdrop-blur";

  return (
    <div ref={box} className={`relative w-full overflow-hidden bg-black ${full ? "h-full" : "aspect-video rounded-[20px]"}`}>
      {/* a one-finger swipe still scrolls the page until the picture is zoomed or full screen */}
      <div data-testid="camera-picture" {...zoom.handlers}
        className={`h-full w-full ${full || zoom.view.scale > 1 ? "touch-none" : "touch-pan-y"}`}>
        {visible && <img src="/api/camera/stream" alt="Camera" draggable={false}
          style={{ transform: `translate(${zoom.view.x}px, ${zoom.view.y}px) scale(${zoom.view.scale})` }}
          className={`h-full w-full select-none ${full ? "object-contain" : "object-cover"}`} />}
      </div>
      {zoom.view.scale > 1 && (
        <button onClick={zoom.reset} aria-label="Reset zoom" className={`${chip} bottom-3 left-1/2 -translate-x-1/2`}>
          {`${zoom.view.scale.toFixed(1)}× · reset`}
        </button>
      )}
      <span className={`${chip} top-3 left-3`}><span className="h-1.5 w-1.5 rounded-full bg-red-500" />LIVE</span>
      <a href="#me" className={`${chip} top-3 right-3`}><Clapperboard {...ICON_SM} />Timelapses</a>
      {onLight && (
        <button aria-label={lightOn ? "Turn light off" : "Turn light on"} onClick={onLight} disabled={lightDisabled}
          className={`${chip} bottom-3 left-3 h-10 w-10 justify-center px-0 disabled:opacity-40 ${lightOn ? "text-warn" : ""}`}>
          {lightOn ? <Lightbulb {...ICON_SM} /> : <LightbulbOff {...ICON_SM} />}
        </button>
      )}
      <button aria-label="Mini player" title="Keep watching in a floating window" onClick={() => void float()}
        className={`${chip} right-16 bottom-3 h-10 w-10 justify-center px-0`}>
        <PictureInPicture2 {...ICON_SM} />
      </button>
      {full && (
        <button aria-label="Rotate" onClick={rotate} className={`${chip} right-[7.25rem] bottom-3 h-10 w-10 justify-center px-0`}>
          <RotateCw {...ICON_SM} />
        </button>
      )}
      <button aria-label={full ? "Exit full screen" : "Full screen"} onClick={toggleFull}
        className={`${chip} right-3 bottom-3 h-10 w-10 justify-center px-0`}>
        {full ? <Minimize2 {...ICON_SM} /> : <Maximize2 {...ICON_SM} />}
      </button>
    </div>
  );
}
