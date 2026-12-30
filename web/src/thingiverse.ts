/** Thingiverse blocks the PrintEase 3D server (Cloudflare) but not a phone browser, so the app talks to Thingiverse itself with the
 *  user's own read-only App Token (kept on the server, fetched once per session) and lets the server tidy the answers
 *  (images from Thingiverse's own host only, descriptions turned into safe blocks) exactly like every other source. */
import { ApiError, api, uploadForm } from "./api";
import type { BrowseComment, BrowseDetail, BrowseFile, BrowseItem } from "./browse";
import type { Model } from "./library";

const TV = "https://api.thingiverse.com";
const PER = 30;
let tokenOnce: Promise<string> | null = null;
const getToken = () => (tokenOnce ??= api<{ token: string }>("/api/browse/thingiverse/token").then((r) => r.token, (e) => { tokenOnce = null; throw e; }));

async function get(path: string, params: Record<string, string | number> = {}): Promise<Response> {
  const token = await getToken();
  const qs = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();
  let r: Response;
  try {
    r = await fetch(`${TV}${path}${qs ? `?${qs}` : ""}`, { headers: { Authorization: `Bearer ${token}` } });
  } catch {
    throw new ApiError(0, "Can't reach Thingiverse. Check your connection.");
  }
  if (!r.ok && /turnstile/i.test(await r.clone().text().catch(() => ""))) {
    throw new ApiError(r.status, "Thingiverse wants a human check for this download. Download it on thingiverse.com, then add it with Upload.");
  }
  if (r.status === 401 || r.status === 403) throw new ApiError(r.status, "Thingiverse refused the App Token");
  if (r.status === 404) throw new ApiError(404, "Thingiverse has no model with that id");
  if (r.status === 429) throw new ApiError(429, "Thingiverse says slow down; try again in a few minutes");
  if (!r.ok) throw new ApiError(r.status, `Thingiverse answered HTTP ${r.status}`);
  return r;
}
const json = async (path: string, params?: Record<string, string | number>) => (await get(path, params)).json();
const map = <T>(kind: string, body: unknown) => api<T>(`/api/browse/thingiverse/map/${kind}`, { method: "POST", json: body });

export async function tvSearch(q: string, page: number, sort = ""): Promise<{ items: BrowseItem[]; page: number }> {
  const term = q.trim().replace(/\//g, " ");
  const data = term
    ? await json(`/search/${encodeURIComponent(term)}`, { type: "things", page, per_page: PER, sort: sort || "relevant" })
    : await json(sort === "newest" ? "/newest" : "/popular", { page, per_page: PER });
  return { ...(await map<{ items: BrowseItem[] }>("search", { data })), page };
}

export async function tvDetail(id: string): Promise<BrowseDetail> {
  const [thing, files] = await Promise.all([json(`/things/${id}`), json(`/things/${id}/files`).catch(() => [])]);
  const images = thing?.default_image ? await json(`/things/${id}/images`).catch(() => []) : [];
  return map<BrowseDetail>("detail", { thing, files, images });
}

export async function tvComments(id: string, offset: number): Promise<{ comments: BrowseComment[]; next_offset: number | null }> {
  const limit = 20;
  const data = await json(`/things/${id}/comments`, { page: Math.floor(offset / limit) + 1, per_page: limit });
  return map("comments", { data, offset, limit });
}

/** The phone downloads the file (Thingiverse answers with a redirect to its CDN) and hands it to the library. */
export async function tvImport(id: string, f: BrowseFile): Promise<{ model: Model; duplicate: boolean }> {
  const blob = await (await get(`/files/${f.id}/download`)).blob();
  if (blob.size < 2048 && /turnstile|verification|"error"/i.test(await blob.text())) {
    throw new ApiError(403, "Thingiverse wants a human check for this download. Download it on thingiverse.com, then add it with Upload.");
  }
  const form = new FormData();
  form.append("file", new File([blob], f.name));
  form.append("source", "thingiverse");
  form.append("model_id", id);
  return uploadForm("/api/library/upload", form);
}
