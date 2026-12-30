import { useEffect, useRef, useState } from "react";
import { Calendar, Check, Package, Search, CircleDot, ChevronDown, Upload, Clock, Disc3, Download, ExternalLink, FileText, Folder, Hammer, Heart, Layers, Printer, Scale, Shuffle, Star, Weight, Eye } from "lucide-react";
import { browseComments, browseDetail, browseImport, browseSearch, browseSources, type BrowseComment, type BrowseItem, type BrowseDetail as Detail, type BrowseFile } from "../browse";
import { uploadForm } from "../api";
import { SkeletonList } from "../components/feedback";
import { useSavedBrowse } from "../browseSaved";
import { Lightbox } from "../components/Lightbox";
import { RichText } from "../components/RichText";
import { BackButton, Banner, Button, ICON, ICON_SM, Meta, SectionHeading } from "../components/ui";
import { hoursText } from "../format";
import { useToast } from "../toast";
import { BambuAccount } from "./BambuAccount";
import { DownloadByHand } from "./DownloadByHand";
import { PrintablesAccount } from "./PrintablesAccount";
import { ThingiverseAccount } from "./ThingiverseAccount";

const HUMAN_CHECK = /human check/i;
const NEEDS_LOGIN = /when signed in|App Token/i;
const size = (n: number | null) => (n == null ? "" : n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

function Avatar({ src, name }: { src: string | null; name: string }) {
  const [broken, setBroken] = useState(false);
  return src && !broken
    ? <img src={src} alt="" referrerPolicy="no-referrer" onError={() => setBroken(true)} className="h-8 w-8 shrink-0 rounded-full bg-raised object-cover" />
    : <span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-raised text-xs font-semibold text-muted">{name.slice(0, 1).toUpperCase()}</span>;
}

function Comment({ c, reply = false }: { c: BrowseComment; reply?: boolean }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <li className={reply ? "mt-3" : ""}>
      <div className="flex gap-3">
        <Avatar src={c.avatar} name={c.author} />
        <div className="min-w-0 flex-1">
          <p className="flex items-baseline justify-between gap-2 text-sm font-semibold"><span className="truncate">{c.author}</span><span className="num shrink-0 text-xs font-normal text-faint">{c.created}</span></p>
          {(c.stars || c.likes) ? (
            <p className="mt-0.5 flex items-center gap-3 text-xs text-muted">
              {c.stars ? <Meta icon={Star} label="Rating" className="text-warn">{c.stars}</Meta> : null}
              {c.likes ? <Meta icon={Heart} label="Likes">{c.likes}</Meta> : null}
            </p>
          ) : null}
          {c.text && <p className="mt-0.5 whitespace-pre-line text-sm text-muted [overflow-wrap:anywhere]">{c.text}</p>}
          {c.images.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-2">
              {c.images.map((u, i) => (
                <button key={u} type="button" aria-label={`Open picture ${i + 1} full screen`} onClick={() => setOpen(i)} className="h-24 w-24 overflow-hidden rounded-[12px] bg-raised">
                  <img src={u} alt="" loading="lazy" referrerPolicy="no-referrer" className="h-full w-full object-cover" />
                </button>
              ))}
              {open != null && <Lightbox images={c.images} index={open} onIndex={setOpen} onClose={() => setOpen(null)} />}
            </div>
          )}
          {c.replies && c.replies.length > 0 && (
            <ul className="mt-3 space-y-3 border-l border-white/10 pl-3">{c.replies.map((r) => <Comment key={r.id} c={r} reply />)}</ul>
          )}
        </div>
      </div>
    </li>
  );
}

function Comments({ source, id }: { source: string; id: string }) {
  const [list, setList] = useState<BrowseComment[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = (offset: number) => {
    setBusy(true);
    browseComments(source, id, offset).then(
      (r) => { setList((cur) => [...(offset ? cur ?? [] : []), ...(r.comments ?? [])]); setNext(r.next_offset ?? null); },
      (e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => { setList(null); setError(""); load(0); }, [source, id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="space-y-3">
      <SectionHeading className="px-1">Comments</SectionHeading>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {list === null && !error && <div className="skeleton h-24 rounded-[20px]" aria-busy="true" />}
      {list?.length === 0 && <p className="rounded-[16px] bg-card p-4 text-sm text-muted">No comments yet.</p>}
      {list && list.length > 0 && <ul className="space-y-5 rounded-[20px] bg-card p-4">{list.map((c) => <Comment key={c.id} c={c} />)}</ul>}
      {next !== null && (
        <button type="button" onClick={() => load(next)} disabled={busy} className="mx-auto flex min-h-11 items-center rounded-full bg-raised px-6 text-sm font-semibold disabled:opacity-50">
          {busy ? "Loading…" : "More comments"}
        </button>
      )}
    </div>
  );
}

/** One model on a public site: pictures, text and the files that can go into the library. */
const is3mf = (f: BrowseFile) => f.type === "3mf" || f.name.toLowerCase().endsWith(".3mf");

/** Not every site offers a 3MF (the ready-to-print file with plates, colours and settings); look for the same model on the others. */
function Elsewhere({ source, name, onOpen }: { source: string; name: string; onOpen: (source: string, id: string) => void }) {
  const [found, setFound] = useState<{ site: string; items: BrowseItem[] }[] | null>(null);
  const [busy, setBusy] = useState(false);
  async function look() {
    setBusy(true);
    const sites = (await browseSources().catch(() => [])).filter((x) => x.id !== source);
    const res = await Promise.allSettled(sites.map((x) => browseSearch(x.id, name, 1)));
    setFound(res.flatMap((r, i) => (r.status === "fulfilled" && r.value.items.length ? [{ site: sites[i].name, items: r.value.items.slice(0, 3) }] : [])));
    setBusy(false);
  }
  return (
    <div className="rounded-[16px] bg-card p-3">
      <p className="text-sm text-muted">This model only has STL files (no print settings). A 3MF is ready to slice as the designer meant.</p>
      {found === null
        ? <button type="button" onClick={() => void look()} disabled={busy} className="mt-2 flex min-h-11 items-center gap-2 rounded-full bg-raised px-4 text-sm font-semibold disabled:opacity-50">
            <Search {...ICON_SM} />{busy ? "Looking…" : "Look for it on other sites"}</button>
        : found.length === 0 ? <p className="mt-2 text-sm text-faint">Nothing with that name on the other sites.</p>
        : found.map((g) => (
            <div key={g.site} className="mt-2">
              <p className="text-xs font-semibold text-faint">{g.site}</p>
              {g.items.map((m) => (
                <button key={m.id} type="button" onClick={() => onOpen(m.source, m.id)} className="mt-1 block w-full truncate rounded-[12px] bg-raised px-3 py-2 text-left text-sm">{m.name}{m.author ? <span className="text-muted"> · {m.author}</span> : null}</button>
              ))}
            </div>
          ))}
    </div>
  );
}

export function BrowseDetail({ source, id, onBack, onImported, onImportedMany, onOpenModel }: {
  source: string; id: string; onBack: () => void; onImported: (modelId: string) => void; onImportedMany?: (modelIds: string[]) => void; onOpenModel?: (source: string, id: string) => void;
}) {
  const saved = useSavedBrowse();
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [img, setImg] = useState(0);
  const [zoom, setZoom] = useState(false);
  const [more, setMore] = useState(false);
  const [added, setAdded] = useState<Set<string>>(new Set());
  const toast = useToast();
  const retry = useRef<() => void>(() => {});
  const signedIn = () => { toast("Signed in"); retry.current(); };   // carry on with what the sign-in interrupted

  useEffect(() => {
    let live = true;
    setD(null); setError("");
    browseDetail(source, id).then((r) => live && setD(r), (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [source, id]);

  async function add(f: BrowseFile) {
    setBusy(f.id); setError(""); retry.current = () => void add(f);
    try {
      const r = await browseImport(source, id, f);
      setAdded((a) => new Set(a).add(f.id));
      toast(r.duplicate ? "Already in your library" : "Added to your library");
      onImported(r.model.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  /** Every file of a multi-part model in one go (MakerWorld's files are alternative print profiles, so no "all" there). */
  async function addAll(list: BrowseFile[]) {
    setBusy("all"); setError(""); retry.current = () => void addAll(list);
    let fresh = 0, dup = 0, failed = 0;
    const ids: string[] = [];
    for (const f of list) {
      try {
        const r = await browseImport(source, id, f);
        r.duplicate ? dup++ : fresh++;
        ids.push(r.model.id);
        setAdded((a) => new Set(a).add(f.id));
      } catch (e) {
        failed++; setError((e as Error).message);
        if (HUMAN_CHECK.test((e as Error).message) || NEEDS_LOGIN.test((e as Error).message)) break;     // every other file would be refused the same way
      }
    }
    setBusy(null);
    toast([fresh ? `Added ${fresh}` : "", dup ? `${dup} already there` : "", failed ? `${failed} failed` : ""].filter(Boolean).join(", "));
    if (fresh + dup > 0 && !failed) (onImportedMany ?? (() => {}))(ids);
  }

  /** The fallback when a site asks for a human check: the file the person downloaded on the site themselves (or its "all files" zip). */
  async function addPicked(list: FileList | null) {
    if (!list || list.length === 0) return;
    setBusy("manual"); setError("");
    let fresh = 0, dup = 0, failed = 0;
    const ids: string[] = [];
    for (const file of Array.from(list)) {
      const form = new FormData();
      form.append("file", file); form.append("source", source); form.append("model_id", id);
      try {
        const r = await uploadForm<{ duplicate: boolean; added?: number; duplicates?: number; model?: { id: string } }>("/api/library/upload", form);
        if (r.model) ids.push(r.model.id);
        if (r.added != null) { fresh += r.added; dup += r.duplicates ?? 0; } else r.duplicate ? dup++ : fresh++;
      } catch (e) { failed++; setError((e as Error).message); }
    }
    setBusy(null);
    toast([fresh ? `Added ${fresh}` : "", dup ? `${dup} already there` : "", failed ? `${failed} failed` : ""].filter(Boolean).join(", "));
    if (fresh + dup > 0 && !failed) (onImportedMany ?? (() => {}))(ids);
  }

  const site = d?.source_name ?? "the site";
  const files = d ? [...d.files].sort((a, b) => Number(is3mf(b)) - Number(is3mf(a))) : [];   // 3MF (ready to print) first
  const groups = [...files.reduce((m, f) => m.set(f.folder ?? "", [...(m.get(f.folder ?? "") ?? []), f]), new Map<string, BrowseFile[]>())]
    .sort((a, b) => Number(!!a[0]) - Number(!!b[0]));                                         // loose files first, then each folder
  const humanCheck = HUMAN_CHECK.test(error);
  const needsLogin = NEEDS_LOGIN.test(error);
  const handCard = useRef<HTMLDivElement>(null);
  useEffect(() => { if (humanCheck || needsLogin) handCard.current?.scrollIntoView?.({ behavior: "smooth", block: "center" }); }, [humanCheck, needsLogin, busy]);
  const backBtn = <BackButton onClick={onBack} />;
  const back = <div className="mb-2 flex items-center justify-between">{backBtn}</div>;
  const isSaved = saved.has(source, id);
  const topBar = d && (
    <div className="mb-2 flex items-center justify-between gap-2">
      {backBtn}
      <div className="flex items-center gap-2">
        <button type="button" aria-pressed={isSaved} aria-label={isSaved ? "Remove from saved" : "Save this model"}
          onClick={() => saved.toggle({ source, id, name: d.name, author: d.author, thumbnail: d.images[0] ?? null, downloads: d.downloads, likes: d.likes, rating: d.rating })}
          className={`grid h-11 w-11 place-items-center rounded-full bg-card ${isSaved ? "text-accent" : "text-muted"}`}>
          <Heart {...ICON} fill={isSaved ? "currentColor" : "none"} />
        </button>
        <a href={d.url} target="_blank" rel="noreferrer" className="flex min-h-11 items-center gap-2 rounded-full bg-card px-4 text-sm font-semibold text-fg">
          <ExternalLink {...ICON_SM} />Open on {site}
        </a>
      </div>
    </div>
  );
  if (!d) return <section aria-label={`Model on ${site}`} className="pb-6">{back}{error ? <Banner kind="error" role="alert">{error}</Banner> : <SkeletonList rows={3} tall />}</section>;
  const text = d.description;
  const dp = d.designer_print;
  return (
    <section aria-label={`Model on ${site}`} className="space-y-4 pb-24">
      {topBar}
      {d.images.length > 0 && (
        <div className="space-y-2">
          <button type="button" aria-label="Open picture full screen" onClick={() => setZoom(true)} className="block w-full">
            <img src={d.images[img]} alt="" className="aspect-[4/3] w-full rounded-[20px] bg-raised object-cover" referrerPolicy="no-referrer" />
          </button>
          {zoom && <Lightbox images={d.images} index={img} onIndex={setImg} onClose={() => setZoom(false)} />}
          {d.images.length > 1 && (
            <div className="no-scrollbar -mx-1 flex gap-2 overflow-x-auto p-1">
              {d.images.map((u, i) => (
                <button key={u} type="button" aria-label={`Picture ${i + 1}`} aria-pressed={i === img} onClick={() => setImg(i)}
                  className={`h-16 w-20 shrink-0 overflow-hidden rounded-[12px] ${i === img ? "ring-2 ring-accent" : "opacity-70"}`}>
                  <img src={u} alt="" loading="lazy" className="h-full w-full object-cover" referrerPolicy="no-referrer" />
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="space-y-2">
        <h2 className="text-xl font-bold [overflow-wrap:anywhere]">{d.name}</h2>
        {d.author && (
          <p className="flex items-center gap-2 text-sm text-muted">
            <Avatar src={d.author_avatar ?? null} name={d.author} />by {d.author}
          </p>
        )}
        <p className="num flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
          {d.rating && <Meta icon={Star} label="Rating" className="text-warn">{`${d.rating.avg} (${d.rating.count})`}</Meta>}
          {d.downloads != null && <Meta icon={Download} label="Downloads">{d.downloads}</Meta>}
          {d.likes != null && <Meta icon={Heart} label="Likes">{d.likes}</Meta>}
          {d.makes ? <Meta icon={Hammer} label="Makes">{d.makes}</Meta> : null}
          {d.views ? <Meta icon={Eye} label="Views">{d.views}</Meta> : null}
          {d.published && <Meta icon={Calendar} label="Published">{d.published}</Meta>}
        </p>
        {d.remix_of && d.remix_of.length > 0 && (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted">
            <Shuffle {...ICON_SM} aria-hidden="true" className="text-faint" /><span>Remix of</span>
            {d.remix_of.map((r, i) => r.id
              ? <button key={i} type="button" onClick={() => onOpenModel?.(source, r.id!)} className="font-semibold text-accent underline underline-offset-2">{r.name}</button>
              : <a key={i} href={r.url!} target="_blank" rel="noreferrer noopener" className="font-semibold text-accent underline underline-offset-2">an outside model</a>)}
          </p>
        )}
        {d.tags && d.tags.length > 0 && (
          <ul aria-label="Tags" className="flex flex-wrap gap-1.5">
            {d.tags.map((t) => <li key={t} className="rounded-full bg-raised px-2.5 py-1 text-xs text-muted">{t}</li>)}
          </ul>
        )}
      </div>
      {dp && (dp.hours || dp.grams || dp.nozzles.length > 0 || dp.materials.length > 0 || dp.printer) && (
        <section aria-label="Designer's print" className="rounded-[20px] bg-card p-4">
          <SectionHeading className="mb-2">How the designer printed it</SectionHeading>
          <p className="num flex flex-wrap items-center gap-x-4 gap-y-2 text-sm font-semibold">
            {dp.hours ? <Meta icon={Clock} label="Print time">{hoursText(dp.hours)}</Meta> : null}
            {dp.grams ? <Meta icon={Weight} label="Filament">{`${dp.grams} g`}</Meta> : null}
            {dp.nozzles.length > 0 && <Meta icon={CircleDot} label="Nozzle">{dp.nozzles.map((n) => `${n} mm`).join(", ")}</Meta>}
            {dp.materials.length > 0 && <Meta icon={Disc3} label="Material">{dp.materials.join(", ")}</Meta>}
            {dp.printer && <Meta icon={Printer} label="Printer">{dp.printer}</Meta>}
          </p>
        </section>
      )}
      {(d.blocks && d.blocks.length > 0 || text) && (
        <div className="rounded-[20px] bg-card p-4">
          {text && d.blocks && d.blocks.length > 0 && <p className="mb-3 text-sm font-semibold text-fg [overflow-wrap:anywhere]">{text}</p>}
          <div className={`relative ${more ? "" : "max-h-56 overflow-hidden"}`}>
            {d.blocks && d.blocks.length > 0
              ? <RichText blocks={d.blocks} />
              : <p className="whitespace-pre-line text-sm text-muted [overflow-wrap:anywhere]">{text}</p>}
            {!more && <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-card to-transparent" />}
          </div>
          <button type="button" onClick={() => setMore(!more)} className="mt-2 text-sm font-semibold text-accent">{more ? "Show less" : "Read the full description"}</button>
        </div>
      )}
      {(d.license || d.category) && (
        <p className="flex flex-wrap items-center gap-x-4 gap-y-1 px-1 text-xs text-muted">
          {d.category && <Meta icon={Folder} label="Category">{d.category}</Meta>}
          {d.license && <Meta icon={Scale} label="License">{d.license}</Meta>}
        </p>
      )}
      {error && !needsLogin && <Banner kind="error" role="alert">{error}</Banner>}
      {(humanCheck || needsLogin) && (
        <div ref={handCard} className="space-y-3">
          {needsLogin && <p role="status" className="px-1 text-sm text-muted">{site} only gives files to people who are signed in there. Pick one way:</p>}
          <DownloadByHand site={site} url={d.url} source={source} id={id} busy={busy === "manual"} onPick={(l) => void addPicked(l)}
            onAdded={(ids) => (onImportedMany ?? (() => {}))(ids)} />
          {needsLogin && source === "makerworld" && <BambuAccount onConnected={signedIn} />}
          {needsLogin && source === "printables" && <PrintablesAccount onConnected={signedIn} />}
          {needsLogin && source === "thingiverse" && <ThingiverseAccount onConnected={signedIn} />}
        </div>
      )}
      <div className="space-y-2">
        <SectionHeading className="px-1">Files</SectionHeading>
        {d.files.length > 1 && source !== "makerworld" && (
          <Button kind="primary" onClick={() => void addAll(files)} disabled={busy !== null} className="w-full">
            <Package {...ICON_SM} />{busy === "all" ? "Adding all…" : `Add all ${d.files.length} files`}
          </Button>
        )}
        {d.files.length > 0 && !d.files.some(is3mf) && onOpenModel && <Elsewhere source={source} name={d.name} onOpen={onOpenModel} />}
        {d.files.length === 0 && <p className="rounded-[16px] bg-card p-4 text-sm text-muted">This model has no .3mf or .stl file to import. Open it on {site} instead.</p>}
        {groups.map(([folder, list]) => { const cards = list.map((f) => (
          <div key={f.id} className="rounded-[16px] bg-card p-3">
            <div className="flex items-center gap-3">
              {f.preview && <img src={f.preview} alt="" loading="lazy" referrerPolicy="no-referrer" onError={(e) => { e.currentTarget.style.display = "none"; }}
                className="h-14 w-14 shrink-0 rounded-[12px] bg-white object-contain" />}
              <span className="min-w-0 flex-1">
                <span title={f.name} className="block text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{f.name}</span>
                <span className="num block text-xs text-muted">{[is3mf(f) ? "3MF · ready to print" : f.type === "stl" || f.name.toLowerCase().endsWith(".stl") ? "STL · model only" : null, size(f.size), f.created].filter(Boolean).join(" · ")}</span>
              </span>
              <Button kind="primary" onClick={() => void add(f)} disabled={busy !== null} label={`Add ${f.name} to library`}>
                {added.has(f.id) ? <Check {...ICON_SM} /> : <Download {...ICON_SM} />}{busy === f.id || busy === "all" ? "Adding…" : added.has(f.id) ? "Added" : "Add"}
              </Button>
            </div>
            {(f.hours || f.grams || f.filaments?.length || f.rating || f.prints) ? (
              <p className="num mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                {f.hours ? <Meta icon={Clock} label="Print time">{hoursText(f.hours)}</Meta> : null}
                {f.grams ? <Meta icon={Weight} label="Filament weight">{`${Math.round(f.grams)} g`}</Meta> : null}
                {f.filaments?.length ? (
                  <span title="Filaments" className="flex w-full flex-wrap items-center gap-x-3 gap-y-1">
                    <Layers size={14} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-faint" />
                    <span className="sr-only">Filaments: </span>
                    {f.filaments.map((x, i) => (
                      <span key={i} className="inline-flex items-center gap-1 whitespace-nowrap">
                        {x.color && <span aria-hidden="true" className="inline-block h-2.5 w-2.5 rounded-full border border-white/20" style={{ background: x.color }} />}{x.type}
                      </span>
                    ))}
                  </span>
                ) : null}
                {f.rating ? <Meta icon={Star} label="Rating" className="text-warn">{`${f.rating.avg} (${f.rating.count})`}</Meta> : null}
                {f.prints ? <Meta icon={Printer} label="Times printed">{f.prints}</Meta> : null}
                {f.needs_ams ? <span className="rounded-full bg-raised px-2 py-0.5">Needs AMS</span> : null}
              </p>
            ) : null}
            {f.printers && f.printers.length > 0 && <p className="mt-1 text-xs text-faint">Made for {f.printers.join(", ")}</p>}
            {f.note && <p className="mt-2 text-sm text-muted [overflow-wrap:anywhere]">{f.note}</p>}
          </div>
        )); return folder ? (
          <details key={`f:${folder}`} open={groups.length === 1} className="space-y-2 rounded-[16px] bg-raised/40 p-2">
            <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-2 text-sm font-semibold [&::-webkit-details-marker]:hidden">
              <Folder {...ICON_SM} aria-hidden="true" className="shrink-0 text-faint" />
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{folder}</span>
              <span className="num text-xs font-normal text-muted">{list.length}</span>
              <ChevronDown {...ICON_SM} aria-hidden="true" className="shrink-0 text-faint" />
            </summary>
            {source !== "makerworld" && list.length > 1 && (
              <button type="button" onClick={() => void addAll(list)} disabled={busy !== null} aria-label={`Add all ${list.length} files in ${folder}`}
                className="flex min-h-10 w-full items-center justify-center gap-2 rounded-[12px] bg-accent/90 text-sm font-semibold text-black disabled:opacity-40">
                <Package {...ICON_SM} />Add this folder ({list.length})
              </button>
            )}
            {cards}
          </details>
        ) : cards; })}
        {d.other_files && d.other_files.length > 0 && (
          <details className="rounded-[16px] bg-card px-3 py-2 text-sm text-muted">
            <summary className="min-h-9 cursor-pointer py-1.5 font-medium">{`${d.other_files.length} other file${d.other_files.length === 1 ? "" : "s"} (not importable here)`}</summary>
            <ul className="space-y-1.5 pb-2">
              {d.other_files.map((f) => (
                <li key={f.id} className="[overflow-wrap:anywhere]"><span className="text-fg">{f.name}</span> <span className="num text-xs">{size(f.size)}</span>{f.note ? <span className="block text-xs">{f.note}</span> : null}</li>
              ))}
            </ul>
          </details>
        )}
      </div>
      {d.sliced_files && d.sliced_files.length > 0 && (
        <section aria-label="Designer's print files" className="space-y-2">
          <SectionHeading className="px-1">Designer's print files</SectionHeading>
          <p className="px-1 text-xs text-muted">G-code made for other printers. It is not imported here, but shows what settings worked.</p>
          {d.sliced_files.map((g) => (
            <div key={g.id} className="rounded-[16px] bg-card p-3">
              <p className="truncate text-sm font-semibold">{g.name}</p>
              <p className="num mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                {g.hours ? <Meta icon={Clock} label="Print time">{hoursText(g.hours)}</Meta> : null}
                {g.grams ? <Meta icon={Weight} label="Filament">{`${g.grams} g`}</Meta> : null}
                {g.layer ? <Meta icon={Layers} label="Layer height">{`${g.layer} mm`}</Meta> : null}
                {g.nozzle ? <Meta icon={CircleDot} label="Nozzle">{`${g.nozzle} mm`}</Meta> : null}
                {g.material && <Meta icon={Disc3} label="Material">{g.material}</Meta>}
                {g.printer && <Meta icon={Printer} label="Printer">{g.printer}</Meta>}
              </p>
              {g.note && <p className="mt-2 text-sm text-muted [overflow-wrap:anywhere]">{g.note}</p>}
            </div>
          ))}
        </section>
      )}
      {d.pdf && (
        <a href={d.pdf} target="_blank" rel="noreferrer" className="flex min-h-11 items-center gap-2 rounded-[16px] bg-card px-4 text-sm font-semibold text-fg">
          <FileText {...ICON_SM} />Instructions (PDF)
        </a>
      )}
      <Comments source={source} id={id} />
    </section>
  );
}
