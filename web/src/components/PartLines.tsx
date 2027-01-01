import { useState } from "react";

export interface PartLine { name: string; text: string[]; areas?: string[] }
const SHOWN = 5;
const NAMED = 3;   // a group this small is named, a bigger one counted

/** What single parts print with. Parts with the same settings share a line; "Show each part" lists them one by one. */
export function PartLines({ lines }: { lines: PartLine[] }) {
  const [all, setAll] = useState(false);
  const groups = new Map<string, PartLine[]>();
  for (const l of lines) {
    const key = JSON.stringify([l.text, l.areas ?? []]);
    groups.set(key, [...(groups.get(key) ?? []), l]);
  }
  const joined = [...groups.values()].map((g) => ({ ...g[0], name: g.length <= NAMED ? g.map((l) => l.name).join(", ") : `${g.length} parts` }));
  const hides = joined.length > SHOWN || [...groups.values()].some((g) => g.length > NAMED);
  return (
    <>
      <ul className="space-y-1.5 pt-2 text-xs">
        {(all ? lines : joined.slice(0, SHOWN)).map((l, i) => (
          <li key={i} className="grid grid-cols-2 gap-3">
            <span className="text-muted [overflow-wrap:anywhere]">{l.name}</span>
            <span className="num text-right font-semibold [overflow-wrap:anywhere]">
              {l.text.length > 0 && <span className="block">{l.text.join(" · ")}</span>}
              {l.areas?.map((a, k) => <span key={k} className="block font-medium text-muted">{a}</span>)}
            </span>
          </li>
        ))}
      </ul>
      {hides && <button type="button" onClick={() => setAll(!all)} className="min-h-9 text-xs font-semibold text-accent">{all ? "Show fewer" : "Show each part"}</button>}
    </>
  );
}
