import { useState } from "react";
import { partName } from "../partName";

const SHOWN = 5;

/** Part names from a model file, grouped so 16 identical parts read "name ×16" instead of 16 chips;
 *  long lists collapse behind a "Show all" button. */
export function PartsList({ names }: { names: string[] }) {
  const [all, setAll] = useState(false);
  const groups = new Map<string, number>();
  for (const n of names.map(partName)) groups.set(n, (groups.get(n) ?? 0) + 1);
  const rows = [...groups];
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <div className="mb-2">
      <p className="mb-1.5 text-muted">{names.length === 1 ? "1 part" : `${names.length} parts`}
        {rows.length < names.length ? ` · ${rows.length} different` : ""}</p>
      <div className="flex flex-wrap gap-1.5">
        {shown.map(([n, c]) => (
          <span key={n} className="rounded-full bg-card px-2.5 py-1 [overflow-wrap:anywhere]">
            {n}{c > 1 && <span className="num ml-1.5 font-semibold text-accent">×{c}</span>}
          </span>
        ))}
      </div>
      {rows.length > SHOWN && (
        <button type="button" onClick={() => setAll(!all)} className="mt-2 text-xs font-medium text-accent">
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      )}
    </div>
  );
}
