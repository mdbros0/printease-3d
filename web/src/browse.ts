import { api } from "./api";
import type { Model } from "./library";
import { tvComments, tvDetail, tvImport, tvSearch } from "./thingiverse";

export interface BrowseRating { avg: number; count: number }
export interface BrowseItem {
  source: string; id: string; name: string; author: string | null; thumbnail: string | null; downloads: number | null;
  likes?: number | null; rating?: BrowseRating | null;
}
export interface BrowseFile {
  id: string; type: "stl" | "sla" | "3mf"; name: string; size: number | null; note?: string; created?: string | null; preview?: string | null; folder?: string | null;
  /** MakerWorld print profiles: what the designer's slice used and who has printed it. */
  hours?: number | null; grams?: number | null; filaments?: { type: string; color: string | null; grams: number | null }[];
  printers?: string[]; prints?: number | null; needs_ams?: boolean; rating?: BrowseRating | null;
}
/** What a description is made of (the server turns the site's HTML into this; nothing here is ever run as HTML). */
export interface Run { text: string; b?: 1; i?: 1; code?: 1; href?: string }
export type Block =
  | { type: "p" | "quote" | "pre"; text: Run[] }
  | { type: "h"; level: number; text: Run[] }
  | { type: "list"; ordered: boolean; items: { depth: number; text: Run[] }[] }
  | { type: "img"; src: string; alt: string }
  | { type: "table"; rows: string[][] };
export interface DesignerPrint { hours: number | null; grams: number | null; nozzles: number[]; materials: string[]; printer: string | null }
export interface SlicedFile {
  id: string; name: string; size: number | null; note: string; hours: number | null; grams: number | null;
  layer: number | null; nozzle: number | null; material: string | null; printer: string | null;
}
export interface BrowseDetail extends BrowseItem {
  source_name?: string; description: string;
  blocks?: Block[]; author_avatar?: string | null; makes?: number | null; views?: number | null; collections?: number | null;
  license?: string | null; category?: string | null; tags?: string[]; designer_print?: DesignerPrint;
  other_files?: BrowseFile[]; remix_of?: { id: string | null; name: string | null; url: string | null }[]; sliced_files?: SlicedFile[]; pdf?: string | null; likes: number | null; published: string | null; images: string[]; files: BrowseFile[]; url: string;
}

const enc = encodeURIComponent;
export interface SearchOptions { sort?: string; category?: string; makes?: boolean ; days?: number }
export const browseSearch = (source: string, q: string, page: number, o: SearchOptions = {}) =>
  source === "thingiverse" ? tvSearch(q, page, o.sort) : api<{ items: BrowseItem[]; page: number }>(
    `/api/browse/${enc(source)}/search?q=${enc(q)}&page=${page}${o.sort ? `&sort=${enc(o.sort)}` : ""}${o.category ? `&category=${enc(o.category)}` : ""}${o.makes ? "&makes=true" : ""}${o.days ? `&days=${o.days}` : ""}`);
export interface BrowseCategory { id: string; name: string }
export const browseCategories = (source: string) => api<BrowseCategory[]>(`/api/browse/${enc(source)}/categories`);
export const browseDetail = (source: string, id: string) =>
  source === "thingiverse" ? tvDetail(id) : api<BrowseDetail>(`/api/browse/${enc(source)}/models/${enc(id)}`);
export const browseImport = (source: string, id: string, f: BrowseFile) =>
  source === "thingiverse" ? tvImport(id, f) : api<{ model: Model; duplicate: boolean }>(`/api/browse/${enc(source)}/import`, {
    method: "POST", json: { id, file_id: f.id, file_type: f.type, name: f.name },
  });

export interface BrowseComment { id: string; author: string; avatar: string | null; created: string | null; text: string; images: string[]; replies?: BrowseComment[]; stars?: number | null; likes?: number | null }
export const browseComments = (source: string, id: string, offset: number) =>
  source === "thingiverse" ? tvComments(id, offset) : api<{ comments: BrowseComment[]; next_offset: number | null }>(`/api/browse/${enc(source)}/models/${enc(id)}/comments?offset=${offset}`);

export interface BrowseSource { id: string; name: string; sorts?: { id: string; name: string }[]; makes_filter?: boolean; date_filter?: boolean }
export const browseSources = () => api<BrowseSource[]>("/api/browse/sources");

/** The "All" tab: every site at once. Sorting is the common three; each site gets its own word for it. */
export const ALL_SOURCE: BrowseSource = { id: "all", name: "All", sorts: [{ id: "", name: "Best" }, { id: "popular", name: "Popular" }, { id: "newest", name: "Newest" }] };
const SORT_WORDS: Record<string, Record<string, string>> = {
  printables: { popular: "popular", newest: "latest" },
  thingiverse: { popular: "popular", newest: "newest" },
  makerworld: { popular: "likeCount" },
};

/** Results of all sites mixed one from each in turn, so no site buries the others; a site that fails is named, not fatal.
 *  `onProgress` hears about the mix as each site answers, so the first cards show without waiting for the slowest site. */
export async function browseSearchAll(sources: BrowseSource[], q: string, page: number, sort = "",
  onProgress?: (r: { items: BrowseItem[]; errors: string[] }) => void): Promise<{ items: BrowseItem[]; errors: string[] }> {
  const real = sources.filter((x) => x.id !== ALL_SOURCE.id);
  if (!sort && !q.trim()) sort = "popular";   // with no search text there is no "relevance", so Best means Popular
  const lists: (BrowseItem[] | undefined)[] = real.map(() => undefined);
  const errors: string[] = [];
  const mixed = () => {
    const got = lists.filter((l): l is BrowseItem[] => !!l);
    const items: BrowseItem[] = [];
    for (let i = 0; got.some((l) => i < l.length); i++) for (const l of got) if (i < l.length) items.push(l[i]);
    return { items, errors: [...errors] };
  };
  await Promise.all(real.map((x, i) => browseSearch(x.id, q, page, { sort: SORT_WORDS[x.id]?.[sort] ?? "" }).then(
    (r) => { lists[i] = r.items; onProgress?.(mixed()); },
    (e: unknown) => { errors.push(`${x.name}: ${e instanceof Error ? e.message : "failed"}`); onProgress?.(mixed()); })));
  return mixed();
}
