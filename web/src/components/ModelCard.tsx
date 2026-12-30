import { useRef, useState } from "react";
import { Box, Check, Star } from "lucide-react";
import { plateColours, type Model } from "../library";
import { ICON, ICON_SM, Swatches } from "./ui";

function Thumb({ model }: { model: Model }) {
  const [broken, setBroken] = useState(false);
  if (model.status !== "ready" || broken)
    return <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-[12px] bg-raised text-faint"><Box {...ICON} /></div>;
  return <img src={`/api/library/models/${model.id}/plates/1/thumbnail`} alt="" loading="lazy" onError={() => setBroken(true)}
    className="h-14 w-14 shrink-0 rounded-[12px] bg-raised object-contain" />;
}

export function ModelCard({ model, selected, onOpen, favourite, onFavourite, selectMode, onLongPress }: {
  model: Model; selected?: boolean; onOpen: () => void; favourite?: boolean; onFavourite?: () => void;
  /** Library select mode: a tap ticks the card (onOpen is then the toggle) and the star is hidden. */
  selectMode?: boolean; onLongPress?: () => void;
}) {
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const fired = useRef(false);
  const cancel = () => clearTimeout(timer.current);
  const press = onLongPress && !selectMode ? {
    onPointerDown: () => { fired.current = false; timer.current = setTimeout(() => { fired.current = true; onLongPress(); }, 500); },
    onPointerUp: cancel, onPointerLeave: cancel, onPointerCancel: cancel,
    onContextMenu: (e: { preventDefault: () => void }) => e.preventDefault(),
  } : {};
  const plates = model.info?.plates.length ?? 0;
  const dots = plateColours(model);
  return (
    <li className={`relative rounded-[20px] ${selected ? "bg-accent/15 ring-2 ring-accent" : "bg-card"}`}>
      {onFavourite && !selectMode && (
        <button type="button" aria-label={favourite ? `Unstar ${model.name}` : `Star ${model.name}`} aria-pressed={!!favourite} onClick={onFavourite}
          className={`absolute right-1 top-1 z-10 grid h-11 w-11 place-items-center rounded-full ${favourite ? "text-accent" : "text-faint"}`}>
          <Star {...ICON_SM} fill={favourite ? "currentColor" : "none"} />
        </button>
      )}
      {selectMode && (
        <span aria-hidden className={`absolute right-3 top-3 z-10 grid h-7 w-7 place-items-center rounded-full ${selected ? "bg-accent text-black" : "border-2 border-white/30"}`}>
          {selected && <Check {...ICON_SM} strokeWidth={3} />}
        </span>
      )}
      <button aria-label={selectMode ? `Select ${model.name}` : `Open ${model.name}`} aria-pressed={selectMode ? !!selected : undefined}
        onClick={() => { if (fired.current) { fired.current = false; return; } onOpen(); }} {...press}
        className="flex min-h-[44px] w-full min-w-0 select-none items-center gap-3 p-3 pr-12 text-left">
        <Thumb model={model} />
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-sm leading-snug font-semibold [overflow-wrap:anywhere]" title={model.name}>{model.name}</span>
          {model.status === "reading" && <span className="mt-0.5 block text-xs text-muted">Reading…</span>}
          {model.status === "failed" && <span className="mt-0.5 block text-xs text-danger">{model.error || "Could not read this file"}</span>}
          {model.status === "ready" && (
            <span className="num mt-0.5 flex items-center gap-2 text-xs text-muted">
              <span>{plates} {plates === 1 ? "plate" : "plates"}</span>
              <Swatches colours={dots} />
            </span>
          )}
        </span>
      </button>
    </li>
  );
}
