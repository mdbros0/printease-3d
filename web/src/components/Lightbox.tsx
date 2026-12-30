import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { ICON } from "./ui";

/** A picture shown full screen. Swipe or use the arrows to move between pictures; tap the dark area, the X or Esc to close. */
export function Lightbox({ images, index, onIndex, onClose }: { images: string[]; index: number; onIndex: (i: number) => void; onClose: () => void }) {
  const touch = useRef<number | null>(null);
  const n = images.length;
  const step = (d: number) => n > 1 && onIndex((index + d + n) % n);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowLeft") step(-1);
      else if (e.key === "ArrowRight") step(1);
    };
    document.addEventListener("keydown", key);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", key); document.body.style.overflow = prev; };
  });

  const arrow = "absolute top-1/2 grid h-12 w-12 -translate-y-1/2 place-items-center rounded-full bg-white/10 text-white backdrop-blur";
  return createPortal(
    <div role="dialog" aria-modal="true" aria-label="Picture" className="fixed inset-0 z-[100] flex items-center justify-center bg-black/95"
      onClick={onClose}
      onTouchStart={(e) => { touch.current = e.touches.length === 1 ? e.touches[0].clientX : null; }}
      onTouchEnd={(e) => {
        const x0 = touch.current; touch.current = null;
        if (x0 != null && e.changedTouches.length === 1) { const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 60) step(dx < 0 ? 1 : -1); }
      }}>
      <img src={images[index]} alt="" referrerPolicy="no-referrer" onClick={(e) => e.stopPropagation()}
        className="max-h-full max-w-full select-none object-contain" style={{ touchAction: "pinch-zoom" }} />
      <button type="button" aria-label="Close picture" onClick={(e) => { e.stopPropagation(); onClose(); }}
        className="absolute right-3 top-[max(0.75rem,env(safe-area-inset-top))] grid h-12 w-12 place-items-center rounded-full bg-white/10 text-white backdrop-blur"><X {...ICON} /></button>
      {n > 1 && (
        <>
          <button type="button" aria-label="Previous picture" onClick={(e) => { e.stopPropagation(); step(-1); }} className={`${arrow} left-3`}><ChevronLeft {...ICON} /></button>
          <button type="button" aria-label="Next picture" onClick={(e) => { e.stopPropagation(); step(1); }} className={`${arrow} right-3`}><ChevronRight {...ICON} /></button>
          <p className="num absolute bottom-[max(1rem,env(safe-area-inset-bottom))] left-1/2 -translate-x-1/2 rounded-full bg-white/10 px-3 py-1 text-sm text-white backdrop-blur">{index + 1} / {n}</p>
        </>
      )}
    </div>,
    document.body,
  );
}
