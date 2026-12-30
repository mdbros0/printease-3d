import { useState } from "react";
import type { Block, Run } from "../browse";
import { Lightbox } from "./Lightbox";

function Inline({ runs }: { runs: Run[] }) {
  return (
    <>
      {runs.map((r, i) => {
        let el: React.ReactNode = r.text;
        if (r.code) el = <code className="rounded bg-raised px-1 py-0.5 text-[0.85em]">{el}</code>;
        if (r.b) el = <strong className="font-semibold text-fg">{el}</strong>;
        if (r.i) el = <em>{el}</em>;
        if (r.href) el = <a href={r.href} target="_blank" rel="noreferrer noopener" className="text-accent underline underline-offset-2">{el}</a>;
        return <span key={i} className="whitespace-pre-line">{el}</span>;
      })}
    </>
  );
}

/** A model's description, drawn from the plain blocks the server made (no HTML from the site is ever inserted). */
export function RichText({ blocks }: { blocks: Block[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="space-y-3 text-sm leading-relaxed text-muted [overflow-wrap:anywhere]">
      {blocks.map((b, i) => {
        switch (b.type) {
          case "h":
            return <h4 key={i} className={`pt-1 font-semibold text-fg ${b.level === 1 ? "text-base" : "text-sm"}`}><Inline runs={b.text} /></h4>;
          case "quote":
            return <blockquote key={i} className="border-l-2 border-white/20 pl-3 italic"><Inline runs={b.text} /></blockquote>;
          case "pre":
            return <pre key={i} className="overflow-x-auto rounded-[12px] bg-raised p-3 text-xs"><Inline runs={b.text} /></pre>;
          case "list": {
            const Tag = b.ordered ? "ol" : "ul";
            return (
              <Tag key={i} className={`space-y-1 pl-5 ${b.ordered ? "list-decimal" : "list-disc"}`}>
                {b.items.map((it, j) => <li key={j} style={{ marginLeft: it.depth * 16 }}><Inline runs={it.text} /></li>)}
              </Tag>
            );
          }
          case "img":
            return (
              <button key={i} type="button" aria-label={`Open ${b.alt || "picture"} full screen`} onClick={() => setOpen(b.src)} className="block w-full">
                <img src={b.src} alt={b.alt} loading="lazy" referrerPolicy="no-referrer" className="max-h-72 w-full rounded-[12px] bg-raised object-contain" />
              </button>
            );
          case "table":
            return (
              <div key={i} className="overflow-x-auto rounded-[12px] bg-raised/60">
                <table className="w-full text-left text-xs">
                  <tbody>{b.rows.map((r, j) => <tr key={j} className="border-b border-white/5 last:border-0">{r.map((c, k) => <td key={k} className="px-3 py-2 align-top">{c}</td>)}</tr>)}</tbody>
                </table>
              </div>
            );
          default:
            return <p key={i}><Inline runs={b.text} /></p>;
        }
      })}
      {open && <Lightbox images={[open]} index={0} onIndex={() => {}} onClose={() => setOpen(null)} />}
    </div>
  );
}
