import { useCallback, useEffect, useRef, useState } from "react";
import { recallBrowse, rememberBrowse } from "../browseMemo";
import { Download, Hammer, Heart, Search, Star } from "lucide-react";
import { ALL_SOURCE, browseCategories, browseSearch, browseSearchAll, browseSources, type BrowseCategory, type BrowseItem, type BrowseSource } from "../browse";
import { useSavedBrowse } from "../browseSaved";
import { EmptyState, SkeletonList } from "../components/feedback";
import { Banner, Chip, ICON, ICON_SM, Meta } from "../components/ui";

const DEFAULT_SOURCES: BrowseSource[] = [{ id: "printables", name: "Printables" }];
const FEEDS = ["foryou", "trending", "following"];   // ready-made lists: no search text, category or date
const DATES = [[0, "Any time"], [7, "Past week"], [30, "Past month"]] as const;
const SELECT = "h-full min-w-0 flex-1 appearance-none bg-transparent pl-3 pr-7 bg-[position:right_center] text-right font-semibold text-fg outline-none";

/** Search a public model site; tapping a card opens its page (#library/browse/<source>/<id>). */
export function Browse({ onOpen }: { onOpen: (source: string, id: string) => void }) {
  const memo = useRef(recallBrowse()).current;       // coming back from a model page: same search, results and place on the page
  const [sources, setSources] = useState(memo?.sources ?? DEFAULT_SOURCES);
  const [source, setSource] = useState(() => localStorage.getItem("browse-source") ?? ALL_SOURCE.id);
  const [q, setQ] = useState(memo?.q ?? "");
  const [sort, setSort] = useState(memo?.sort ?? "");
  const [category, setCategory] = useState(memo?.category ?? "");
  const [makes, setMakes] = useState(memo?.makes ?? false);
  const [days, setDays] = useState(memo?.days ?? 0);
  const [savedOnly, setSavedOnly] = useState(memo?.savedOnly ?? false);
  const [categories, setCategories] = useState<BrowseCategory[]>([]);
  const [items, setItems] = useState<BrowseItem[] | null>(memo?.items ?? null);
  const [page, setPage] = useState(memo?.page ?? 1);
  const [more, setMore] = useState(memo?.more ?? false);
  const [error, setError] = useState("");
  const [partial, setPartial] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const latest = useRef(0);
  const saved = useSavedBrowse();

  useEffect(() => { browseSources().then((r) => r.length && setSources(r), () => {}); }, []);
  const tabs = sources.length > 1 ? [ALL_SOURCE, ...sources] : sources;      // "All" only makes sense with more than one site
  const current = tabs.find((x) => x.id === source) ?? tabs[0];
  const isAll = current.id === ALL_SOURCE.id;
  const pick = (id: string) => { setSource(id); setSort(""); setCategory(""); setMakes(false); setDays(0); localStorage.setItem("browse-source", id); };
  useEffect(() => { setCategories([]); if (!isAll) browseCategories(current.id).then(setCategories, () => {}); }, [current.id, isAll]);

  const search = useCallback((text: string, pg: number, onProgress?: (r: { items: BrowseItem[] }) => void) => isAll
    ? browseSearchAll(sources, text, pg, sort, onProgress).then((r) => ({ items: r.items, error: r.items.length ? "" : r.errors.join(" · "), partial: r.items.length ? r.errors.join(" · ") : "" }))
    : browseSearch(current.id, text, pg, { sort: text.trim() && FEEDS.includes(sort) ? "" : sort, category, makes, days }).then((r) => ({ items: r.items, error: "", partial: "" })),
  [isAll, sources, current.id, sort, category, makes, days]);

  const run = useCallback((text: string) => {
    const n = ++latest.current;
    setItems(null); setError(""); setPage(1);
    setPartial("");
    search(text, 1, (r) => { if (n === latest.current && r.items.length) setItems(r.items); }).then(
      (r) => { if (n === latest.current) { setItems(r.items); setMore(r.items.length >= 20); setError(r.error); setPartial(r.partial); } },
      (e: Error) => { if (n === latest.current) { setError(e.message); setItems([]); } });
  }, [search]);

  const searchKey = JSON.stringify([q, current.id, sort, category, makes, days, sources.map((x) => x.id)]);
  const restoredKey = useRef(memo?.items ? memo.key : null);
  useEffect(() => {
    if (savedOnly) return;
    if (restoredKey.current === searchKey) return;      // these results are already on screen (restored)
    restoredKey.current = null;
    const t = setTimeout(() => run(q), q ? 400 : 0);
    return () => clearTimeout(t);
  }, [q, run, savedOnly, searchKey]);

  const live = useRef({ searchKey, sources, q, sort, category, makes, days, savedOnly, items, page, more });
  live.current = { searchKey, sources, q, sort, category, makes, days, savedOnly, items, page, more };
  const open = (src: string, id: string) => {
    const l = live.current;
    rememberBrowse({ key: l.searchKey, sources: l.sources, q: l.q, sort: l.sort, category: l.category, makes: l.makes, days: l.days, savedOnly: l.savedOnly,
      items: l.items, page: l.page, more: l.more, scroll: window.scrollY });
    onOpen(src, id);
  };
  const scrollTo = useRef(memo?.scroll ?? 0);
  useEffect(() => {
    if (scrollTo.current && items?.length) { window.scrollTo(0, scrollTo.current); scrollTo.current = 0; }
  }, [items]);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const r = await search(q, page + 1);
      setItems((cur) => [...new Map([...(cur ?? []), ...r.items].map((m) => [`${m.source}/${m.id}`, m])).values()]);
      if (r.partial) setPartial(r.partial);
      setPage(page + 1); setMore(r.items.length >= 20);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoadingMore(false);
    }
  }

  // "Best" is the site's relevance ranking: with nothing typed it is just Popular again, so it only shows while searching
  const searching = q.trim() !== "";
  const hideBest = (current.sorts ?? []).some((x) => x.id === "" && x.name === "Best") && (current.sorts ?? []).some((x) => x.id === "popular");
  const shownSorts = (current.sorts ?? []).filter((x) => (searching ? !FEEDS.includes(x.id) : !(hideBest && x.id === "" && x.name === "Best")));

  const shown = savedOnly
    ? saved.items.filter((m) => (isAll || m.source === current.id) && (!q.trim() || m.name.toLowerCase().includes(q.trim().toLowerCase())))
    : items;
  const heading = savedOnly ? "Saved models"
    : q.trim() ? `Results for “${q.trim()}”`
    : isAll ? (sort === "newest" ? "Newest everywhere" : "Popular everywhere")
    : FEEDS.includes(sort) ? `${current.sorts?.find((x) => x.id === sort)?.name} on ${current.name}`
    : sort === "downloadCount" ? `Most downloaded on ${current.name}`
    : sort === "latest" ? `Newest on ${current.name}` : sort === "rating" ? `Top rated on ${current.name}` : `Popular on ${current.name}`;

  return (
    <div className="space-y-4">
      {tabs.length > 1 && (
        <div role="tablist" aria-label="Model site" className="no-scrollbar -mx-4 -mt-1 flex gap-5 overflow-x-auto border-b border-white/[0.06] px-5">
          {tabs.map((x) => {
            const on = x.id === current.id;
            return (
              <button key={x.id} type="button" role="tab" aria-selected={on} onClick={() => pick(x.id)}
                className={`relative h-10 shrink-0 text-sm font-semibold ${on ? "text-fg" : "text-muted"}`}>
                {x.name}
                {on && <span aria-hidden className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-accent" />}
              </button>
            );
          })}
        </div>
      )}
      <label className="flex h-12 items-center gap-3 rounded-full border border-white/10 bg-card px-4">
        <Search {...ICON_SM} className="shrink-0 text-faint" aria-hidden="true" />
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={isAll ? "Search all sites…" : `Search ${current.name}…`} aria-label="Search models"
          className="h-full min-w-0 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-faint" />
      </label>
      <div className="no-scrollbar -mx-4 flex items-center gap-2 overflow-x-auto px-4" role="group" aria-label="Sort and filter">
        <Chip on={savedOnly} onClick={() => setSavedOnly(!savedOnly)}>
          <Heart size={14} fill={savedOnly ? "currentColor" : "none"} aria-hidden="true" />Saved{saved.items.length > 0 && <span className="num">{saved.items.length}</span>}
        </Chip>
        {!savedOnly && shownSorts.length > 1 && shownSorts.map((x) => {
          const on = x.id === sort || (!searching && hideBest && x.id === "popular" && sort === "");
          return <Chip key={x.id} on={on} onClick={() => { setSort(x.id); if (FEEDS.includes(x.id)) { setCategory(""); setDays(0); } }}>{x.name}</Chip>;
        })}
        {!savedOnly && current.makes_filter && (
          <Chip on={makes} onClick={() => setMakes(!makes)} title="Only models other people have printed and posted a photo of"><Hammer size={14} aria-hidden="true" />With community prints</Chip>
        )}
      </div>
      {!savedOnly && categories.length > 0 && (
        <label className="relative flex h-11 items-center rounded-full border border-white/10 bg-card px-4 text-sm">
          <span className="shrink-0 text-faint">Category</span>
          <select aria-label="Category" value={category} onChange={(e) => { setCategory(e.target.value); if (FEEDS.includes(sort)) setSort(""); }}
            className={SELECT}>
            <option value="">All categories</option>
            {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      )}
      {!savedOnly && current.date_filter && (
        <label className="relative flex h-11 items-center rounded-full border border-white/10 bg-card px-4 text-sm">
          <span className="shrink-0 text-faint">Published</span>
          <select aria-label="Published" value={days} onChange={(e) => { setDays(Number(e.target.value)); if (FEEDS.includes(sort)) setSort(""); }} className={SELECT}>
            {DATES.map(([v, name]) => <option key={v} value={v}>{name}</option>)}
          </select>
        </label>
      )}
      <p className="px-1 text-sm font-semibold text-accent">{heading}</p>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {partial && !savedOnly && <p className="px-1 text-xs text-faint">{partial}</p>}
      {shown === null && <SkeletonList rows={4} tall />}
      {shown?.length === 0 && !error && (savedOnly
        ? <EmptyState icon={<Heart {...ICON} size={32} />} title="Nothing saved yet" hint="Tap the heart on a model to keep it here." />
        : <EmptyState icon={<Search {...ICON} size={32} />} title="Nothing found" hint="Try a different search or filter." />)}
      {shown && shown.length > 0 && (
        <ul className="grid grid-cols-2 gap-3 desk:grid-cols-[repeat(auto-fill,minmax(200px,1fr))]">
          {shown.map((m) => (
            <li key={`${m.source}/${m.id}`} className="relative overflow-hidden rounded-[20px] bg-card">
              <button type="button" aria-label={saved.has(m.source, m.id) ? `Unsave ${m.name}` : `Save ${m.name}`} aria-pressed={saved.has(m.source, m.id)}
                onClick={() => saved.toggle(m)}
                className={`absolute right-1.5 top-1.5 z-10 grid h-10 w-10 place-items-center rounded-full bg-black/40 backdrop-blur ${saved.has(m.source, m.id) ? "text-accent" : "text-white/80"}`}>
                <Heart {...ICON_SM} fill={saved.has(m.source, m.id) ? "currentColor" : "none"} />
              </button>
              {isAll && <span className="pointer-events-none absolute left-2 top-2 z-10 rounded-full bg-black/50 px-2 py-0.5 text-[11px] font-semibold text-white/90 backdrop-blur">{sources.find((x) => x.id === m.source)?.name ?? m.source}</span>}
              <button type="button" aria-label={`Open ${m.name}`} onClick={() => open(m.source, m.id)} className="block w-full text-left">
                <span className="block aspect-[4/3] w-full bg-raised">
                  {m.thumbnail && <img src={m.thumbnail} alt="" loading="lazy" className="h-full w-full object-cover" referrerPolicy="no-referrer" decoding="async"
                    onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} />}
                </span>
                <span className="block p-3">
                  <span className="line-clamp-2 text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{m.name}</span>
                  <span className="mt-1 block truncate text-xs text-muted">{m.author ?? ""}</span>
                  <span className="num mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">
                    {m.rating && <Meta icon={Star} label="Rating" className="text-warn">{m.rating.avg}</Meta>}
                    {m.downloads != null && <Meta icon={Download} label="Downloads">{m.downloads}</Meta>}
                    {m.likes ? <Meta icon={Heart} label="Likes">{m.likes}</Meta> : null}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {more && !savedOnly && (
        <button type="button" onClick={() => void loadMore()} disabled={loadingMore}
          className="mx-auto flex min-h-11 items-center rounded-full bg-raised px-6 text-sm font-semibold disabled:opacity-50">
          {loadingMore ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}
