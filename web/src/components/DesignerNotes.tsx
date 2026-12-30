import { useEffect, useState } from "react";
import { api } from "../api";
import { SectionHeading } from "./ui";

type Notes = { title: string; designer: string; text: string; hints: { id: string; label: string }[] };

/** The designer's description from the 3MF, with the hints that matter for printing (glue, press-fit, no supports,
 *  no AMS) picked out on top in English. The text stays in the designer's language; Translate opens Google Translate. */
export function DesignerNotes({ modelId }: { modelId: string }) {
  const [notes, setNotes] = useState<Notes | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => {
    let live = true;
    api<Notes>(`/api/library/models/${encodeURIComponent(modelId)}/notes`)
      .then((n) => { if (live) setNotes(n); }, () => {});
    return () => { live = false; };
  }, [modelId]);
  if (!notes || (!notes.text && !notes.hints?.length)) return null;
  const translate = `https://translate.google.com/?sl=auto&tl=en&op=translate&text=${encodeURIComponent(notes.text.slice(0, 1800))}`;
  return (
    <section aria-label="From the designer" className="rounded-[16px] bg-raised p-4">
      <SectionHeading>From the designer{notes.designer && <span className="font-normal text-muted">{` · by ${notes.designer}`}</span>}</SectionHeading>
      {notes.hints.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-2">
          {notes.hints.map((h) => <li key={h.id} className="rounded-full bg-accent/15 px-3 py-1 text-xs font-semibold text-accent">{h.label}</li>)}
        </ul>
      )}
      {notes.text && (
        <>
          <p data-testid="designer-text" className={`mt-2 whitespace-pre-line text-sm text-muted ${all ? "" : "line-clamp-3"}`}>{notes.text}</p>
          <div className="mt-2 flex gap-4 text-sm font-semibold text-accent">
            <button type="button" onClick={() => setAll(!all)}>{all ? "Show less" : "Show all"}</button>
            <a href={translate} target="_blank" rel="noreferrer">Translate</a>
          </div>
        </>
      )}
    </section>
  );
}
