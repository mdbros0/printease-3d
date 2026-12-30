/** Pinch to zoom, drag to look around, double-tap to zoom in and out, for a picture that fills its box. */
import { useRef, useState, type MouseEvent, type PointerEvent } from "react";

export interface View { scale: number; x: number; y: number }
export const FIT: View = { scale: 1, x: 0, y: 0 };
const MAX = 5;

/** Zoom by `factor` keeping the point `at` (relative to the box's centre) under the finger, then move by
 *  `move`; the picture never leaves its box. */
export function zoomed(v: View, factor: number, at: [number, number], move: [number, number], box: [number, number]): View {
  const scale = Math.min(MAX, Math.max(1, v.scale * factor));
  const k = scale / v.scale;
  const hold = (value: number, size: number) => {
    const limit = ((scale - 1) * size) / 2;
    return Math.min(limit, Math.max(-limit, value)) || 0;
  };
  return { scale, x: hold(at[0] - (at[0] - v.x) * k + move[0], box[0]), y: hold(at[1] - (at[1] - v.y) * k + move[1], box[1]) };
}

export function useZoom() {
  const [view, setView] = useState<View>(FIT);
  const fingers = useRef(new Map<number, [number, number]>());

  const spot = (el: Element, x: number, y: number): { at: [number, number]; box: [number, number] } => {
    const r = el.getBoundingClientRect();
    return { at: [x - r.left - r.width / 2, y - r.top - r.height / 2], box: [r.width, r.height] };
  };

  const down = (e: PointerEvent) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    fingers.current.set(e.pointerId, [e.clientX, e.clientY]);
  };
  const up = (e: PointerEvent) => { fingers.current.delete(e.pointerId); };
  const move = (e: PointerEvent) => {
    const before = fingers.current.get(e.pointerId);
    if (!before) return;
    const now: [number, number] = [e.clientX, e.clientY];
    const other = [...fingers.current].find(([id]) => id !== e.pointerId)?.[1];
    fingers.current.set(e.pointerId, now);
    const el = e.currentTarget;
    if (other) { // pinch: the distance sets the zoom, the midpoint drags
      const was = Math.hypot(before[0] - other[0], before[1] - other[1]);
      const is = Math.hypot(now[0] - other[0], now[1] - other[1]);
      const { at, box } = spot(el, (now[0] + other[0]) / 2, (now[1] + other[1]) / 2);
      if (was > 0) setView((v) => zoomed(v, is / was, at, [(now[0] - before[0]) / 2, (now[1] - before[1]) / 2], box));
    } else {
      const { box } = spot(el, 0, 0);
      setView((v) => (v.scale > 1 ? zoomed(v, 1, [0, 0], [now[0] - before[0], now[1] - before[1]], box) : v));
    }
  };
  const doubleClick = (e: MouseEvent) => {
    const { at, box } = spot(e.currentTarget, e.clientX, e.clientY);
    setView((v) => (v.scale > 1 ? FIT : zoomed(v, 2.5, at, [0, 0], box)));
  };

  return {
    view,
    reset: () => setView(FIT),
    handlers: { onPointerDown: down, onPointerMove: move, onPointerUp: up, onPointerCancel: up, onDoubleClick: doubleClick },
  };
}
