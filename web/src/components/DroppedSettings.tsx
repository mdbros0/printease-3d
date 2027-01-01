import { useState } from "react";
import { partName } from "../partName";
import type { Dropped } from "../library";

const SHOWN = 4;

/** Every setting in the designer's file that is not used, by name. Parts that lost the same settings share a line. */
export function DroppedSettings({ rows }: { rows: Dropped[] }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return null;
  const by = new Map<string, string[]>();
  for (const r of rows) {
    const key = r.names.join(", ");
    by.set(key, [...(by.get(key) ?? []), partName(r.where)]);
  }
  const lines = [...by];
  return (
    <div className="mt-2">
      <p id="not-carried-over" className="font-semibold text-muted">Not carried over</p>
      <ul aria-labelledby="not-carried-over" className="mt-1 space-y-1 text-muted">
        {(all ? lines : lines.slice(0, SHOWN)).map(([names, where]) => (
          <li key={names} className="[overflow-wrap:anywhere]"><span className="font-medium text-fg">{`${where.join(", ")}: `}</span>{names}</li>
        ))}
      </ul>
      {lines.length > SHOWN && (
        <button type="button" onClick={() => setAll(!all)} className="min-h-9 font-medium text-accent">{all ? "Show fewer" : `Show all ${lines.length}`}</button>
      )}
    </div>
  );
}
