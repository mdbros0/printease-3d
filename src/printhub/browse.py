"""Browsing public model sites from inside PrintEase 3D, as plug-in sources (Printables so far).

A source subclasses `Source` and is added to `REGISTRY`; the API and the web app need no other change.

Printables has no official public API; this uses the same GraphQL endpoint the website itself calls,
so it can change without notice. Every failure is reported as a plain message, never a crash, and
each site lives in its own client so one breaking cannot take the others down.
"""

from __future__ import annotations

import asyncio
import html as htmllib
import ipaddress
import json
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .browse_html import html_to_blocks

ENDPOINT = "https://api.printables.com/graphql/"
MEDIA = "https://media.printables.com/"
PAGE = 30
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
HEADERS = {"Content-Type": "application/json", "Origin": "https://www.printables.com",
           "Referer": "https://www.printables.com/", "User-Agent": USER_AGENT}
MODEL_EXTS = (".3mf", ".stl")
SEARCH_QUERY = ("query SearchModels($q: String!, $off: Int!) { result: searchPrints2(query: $q, printType: print, "
                "limit: LIMIT, ordering: ORDERING, offset: $off) { items { id name downloadCount likesCount ratingAvg ratingCount "
                "user { publicUsername } image { filePath } } } }")


class BrowseError(Exception):
    """A message fit to show the user."""


def media(path: str | None) -> str | None:
    if not path:
        return None
    return path if path.startswith("http") else MEDIA + path.lstrip("/")


_CATEGORIES: dict = {}
_PR_IMAGE = re.compile(r"^(?P<dir>.*/images/[^/]+)/(?P<stem>[^/]+)\.(?P<ext>jpg|png|webp)$", re.I)


def _pr_sized(url: str | None, size: str) -> str | None:
    """Printables' own resized copy of a picture (a 40 KB file instead of a 4 MB original); anything else is left as is.
    Only 320x240, 640x480, 1280x960 and 1600x1200 exist, and the extension must match the original's."""
    m = _PR_IMAGE.match(url or "")
    if not (m and (url or "").startswith(MEDIA)):
        return url
    ext = m["ext"].lower()
    return f"{m['dir']}/thumbs/cover/{size}/{ext}/{m['stem']}.{ext}"


def _mw_sized(url: str | None, width: int) -> str | None:
    """MakerWorld's image host resizes on request (a 25 KB picture instead of a 3 MB animated GIF)."""
    return f"{url}?x-oss-process=image/resize,w_{width}" if url and "?" not in url else url


def _safe_link(url: str | None) -> str | None:
    u = urlparse((url or "").strip())
    return url.strip() if u.scheme in ("http", "https") and u.hostname else None


def _remixes(parents: Any) -> list[dict]:
    """"Remix of ...": another model on the site (opens in the app) or an outside link (opens in a new tab)."""
    out = []
    for r in parents or []:
        pp = r.get("parentPrint") or {}
        if pp.get("id"):
            out.append({"id": str(pp["id"]), "name": pp.get("name") or "another model", "url": None})
        elif _safe_link(r.get("url")):
            out.append({"id": None, "name": None, "url": _safe_link(r.get("url"))})
    return out[:5]


def _num(v: Any) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return round(n, 2) if n > 0 else None


def _rating(p: dict) -> dict | None:
    avg, count = _num(p.get("ratingAvg")), p.get("ratingCount")
    return {"avg": round(avg, 1), "count": count} if avg and count else None


def _image_ok(src: str) -> str | None:
    """Description pictures are kept only from Printables' own media host."""
    url = media(src.strip()) if src else None
    return url if url and url.startswith(MEDIA) else None


def safe_download_url(url: str) -> str:
    """Only https links to a named host are followed (never an IP address or a local name)."""
    u = urlparse(url)
    host = u.hostname or ""
    if u.scheme != "https" or not host or host == "localhost" or host.endswith((".local", ".internal")):
        raise BrowseError("Printables gave a download link that is not safe to open")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return url
    raise BrowseError("Printables gave a download link that is not safe to open")


class Source:
    """One model site. Subclasses fill in the class attributes and the four async methods."""

    id = ""
    name = ""
    id_pattern = r"\d{1,12}"                  # model and file ids must match this (checked before any request)
    file_types: tuple[str, ...] = ("stl", "sla")
    sorts: tuple[tuple[str, str], ...] = ()      # (id, label) the site can order search results by; "" means the site's default
    has_makes_filter = False                      # can search be limited to models other people have printed?
    has_date_filter = False                       # can results be limited to recently published models?

    def __init__(self, client: httpx.AsyncClient, data_dir: Path | None = None) -> None:
        self.http = client
        self.data_dir = data_dir

    def model_url(self, model_id: str) -> str:
        raise NotImplementedError

    async def search(self, q: str, page: int = 1, sort: str = "", category: str = "", makes: bool = False, days: int = 0) -> list[dict]:
        raise NotImplementedError

    async def categories(self) -> list[dict]:
        return []

    async def detail(self, model_id: str) -> dict:
        raise NotImplementedError

    async def comments(self, model_id: str, offset: int = 0, limit: int = 20) -> dict:
        return {"comments": [], "next_offset": None}

    async def download_link(self, model_id: str, file_id: str, file_type: str) -> str:
        raise NotImplementedError


class Printables(Source):
    id = "printables"
    name = "Printables"

    def model_url(self, model_id: str) -> str:
        return f"https://www.printables.com/model/{model_id}"

    async def _post(self, operation: str, query: str, variables: dict, token: str | None = None) -> dict:
        headers = {**HEADERS, "Authorization": f"Bearer {token}"} if token else HEADERS
        try:
            r = await self.http.post(ENDPOINT, headers=headers, timeout=20,
                                     json={"operationName": operation, "query": query, "variables": variables})
        except httpx.HTTPError as e:
            raise BrowseError(f"Printables is not reachable ({type(e).__name__})") from e
        if r.status_code != 200:
            raise BrowseError(f"Printables answered HTTP {r.status_code}")
        try:
            body = r.json()
        except ValueError as e:
            raise BrowseError("Printables sent something unreadable") from e
        errors = body.get("errors")
        if errors:
            raise BrowseError(f"Printables: {errors[0].get('message', 'the request failed')}")
        return body.get("data") or {}

    sorts = (("", "Best"), ("latest", "Newest"), ("rating", "Top rated"), ("popular", "Popular"))
    has_makes_filter = True

    async def search(self, q: str, page: int = 1, sort: str = "", category: str = "", makes: bool = False, days: int = 0) -> list[dict]:
        if sort and sort not in {k for k, _ in self.sorts}:
            raise BrowseError("Unknown sort order")
        ordering = sort or ("best_match" if q.strip() else "popular")
        extra = (f", categoryId: {int(category)}" if category else "") + (", hasMake: true" if makes else "")
        query = SEARCH_QUERY.replace("ORDERING", ordering + extra).replace("LIMIT", str(PAGE))
        data = await self._post("SearchModels", query, {"q": q.strip(), "off": (page - 1) * PAGE})
        items = (data.get("result") or {}).get("items") or []
        return [{"source": "printables", "id": str(i["id"]), "name": i.get("name") or "Untitled",
                 "author": (i.get("user") or {}).get("publicUsername"),
                 "thumbnail": _pr_sized(media((i.get("image") or {}).get("filePath")), "640x480"),
                 "downloads": i.get("downloadCount"), "likes": i.get("likesCount"),
                 "rating": _rating(i)} for i in items if i.get("id")]

    async def categories(self) -> list[dict]:
        """The site's categories for the filter (kept for a few hours: they hardly ever change)."""
        if _CATEGORIES.get("at", 0) > time.monotonic() - 6 * 3600 and _CATEGORIES.get("items"):
            return _CATEGORIES["items"]
        data = await self._post("Categories", "query Categories { categories { id name } }", {})
        items = [{"id": str(c["id"]), "name": c["name"]} for c in data.get("categories") or [] if c.get("id") and c.get("name")]
        _CATEGORIES.update(at=time.monotonic(), items=items)
        return items

    async def detail(self, model_id: str) -> dict:
        query = ("query PrintDetail($id: ID!) { print(id: $id) { id name summary description likesCount downloadCount makesCount "
                 "viewsCount collectionsCount ratingAvg ratingCount datePublished filesType pdfFilePath printDuration weight "
                 "nozzleDiameters materials { name } printer { name } license { name } category { name } tags { name } "
                 "user { publicUsername avatarFilePath } images { filePath } remixParents { id url parentPrint { id name } } "
                 "stls { id name fileSize note created filePreviewPath folder } slas { id name fileSize note created filePreviewPath } "
                 "gcodes { id name fileSize note printDuration weight layerHeight nozzleDiameter material { name } printer { name } } } }")
        data = await self._post("PrintDetail", query, {"id": model_id})
        p = data.get("print")
        if not p:
            raise BrowseError("Printables has no model with that id")
        files, other = [], []
        for key, kind in (("stls", "stl"), ("slas", "sla")):
            for f in p.get(key) or []:
                name = f.get("name") or ""
                if not f.get("id") or not name:
                    continue
                row = {"id": str(f["id"]), "type": kind, "name": name, "size": f.get("fileSize"), "note": (f.get("note") or "").strip(),
                       "created": (f.get("created") or "")[:10] or None, "preview": media(f.get("filePreviewPath")),
                       "folder": (f.get("folder") or "").strip() or None}
                (files if name.lower().endswith(MODEL_EXTS) else other).append(row)
        sliced = [{"id": str(g["id"]), "name": g.get("name") or "", "size": g.get("fileSize"), "note": (g.get("note") or "").strip(),
                   "hours": _num(g.get("printDuration")), "grams": _num(g.get("weight")), "layer": _num(g.get("layerHeight")),
                   "nozzle": _num(g.get("nozzleDiameter")), "material": (g.get("material") or {}).get("name"),
                   "printer": (g.get("printer") or {}).get("name")} for g in p.get("gcodes") or [] if g.get("id")]
        author = p.get("user") or {}
        pdf = media(p.get("pdfFilePath"))
        return {"source": "printables", "id": str(p["id"]), "name": p.get("name") or "Untitled",
                "author": author.get("publicUsername"), "author_avatar": media(author.get("avatarFilePath")),
                "description": (p.get("summary") or "").strip(),
                "blocks": html_to_blocks(p.get("description") or "", _image_ok),
                "likes": p.get("likesCount"), "downloads": p.get("downloadCount"), "makes": p.get("makesCount"),
                "views": p.get("viewsCount"), "collections": p.get("collectionsCount"), "rating": _rating(p),
                "published": (p.get("datePublished") or "")[:10] or None,
                "license": (p.get("license") or {}).get("name"), "category": (p.get("category") or {}).get("name"),
                "tags": [t["name"] for t in p.get("tags") or [] if t.get("name")][:20],
                "designer_print": {"hours": _num(p.get("printDuration")), "grams": _num(p.get("weight")),
                                   "nozzles": [n for n in (_num(x) for x in p.get("nozzleDiameters") or []) if n],
                                   "materials": [m["name"] for m in p.get("materials") or [] if m.get("name")],
                                   "printer": (p.get("printer") or {}).get("name")},
                "images": [u for u in (_pr_sized(media(i.get("filePath")), "1280x960") for i in p.get("images") or []) if u],
                "remix_of": _remixes(p.get("remixParents")),
                "files": files, "other_files": other, "sliced_files": sliced, "pdf": pdf,
                "url": self.model_url(str(p["id"]))}

    async def download_link(self, model_id: str, file_id: str, file_type: str) -> str:
        query = ("mutation GetDownloadLink($id: ID!, $modelId: ID!, $fileType: DownloadFileTypeEnum!, $source: DownloadSourceEnum!) "
                 "{ getDownloadLink(id: $id, printId: $modelId, fileType: $fileType, source: $source) "
                 "{ ok errors { field messages } output { link } } }")
        from . import prusa
        token = await prusa.token(self.http, self.data_dir)
        data = await self._post("GetDownloadLink", query, {"id": file_id, "modelId": model_id,
                                                           "fileType": file_type, "source": "model_detail"}, token)
        res: dict[str, Any] = data.get("getDownloadLink") or {}
        link = (res.get("output") or {}).get("link") or ""
        if not res.get("ok") or not link:
            msgs = ((res.get("errors") or [{}])[0].get("messages") or [""])
            if "turnstile" in (msgs[0] or "") and not token:
                raise BrowseError("Printables only allows downloads when signed in")
            if "turnstile" in (msgs[0] or ""):
                raise BrowseError("Printables now asks for a human check (a Cloudflare test) before each download, which only a browser can pass")
            raise BrowseError(msgs[0] or "Printables has no download link for this file")
        return safe_download_url(link)

    async def comments(self, model_id: str, offset: int = 0, limit: int = 20) -> dict:
        """One page of root comments, each with its replies nested. `next_offset` is None at the end."""
        query = ("query PrintComments($id: ID!, $off: Int!, $limit: Int!) { print(id: $id) { id "
                 "comments(limit: $limit, offset: $off) { id text created author { publicUsername avatarFilePath } "
                 "images { filePath } replies { id text created author { publicUsername avatarFilePath } images { filePath } } } } }")
        data = await self._post("PrintComments", query, {"id": model_id, "off": offset, "limit": limit})
        roots = (data.get("print") or {}).get("comments") or []
        out = []
        for c in roots:
            row = _comment(c)
            if row is None:
                continue
            row["replies"] = [r for r in (_comment(x) for x in c.get("replies") or []) if r]
            out.append(row)
        return {"comments": out, "next_offset": offset + len(roots) if len(roots) >= limit else None}


_MW_CATEGORIES: dict[str, Any] = {}
TV_API = "https://api.thingiverse.com"
_TAGS = re.compile(r"<[^>]+>")


def _tv_image_ok(src: str) -> str | None:
    u = (src or "").strip()
    return u if u.startswith(("https://cdn.thingiverse.com/", "https://resize.thingiverse.com/")) else None


def _plain(html: str) -> str:
    return htmllib.unescape(_TAGS.sub("", re.sub(r"<br\s*/?>|</p>", "\n", html or ""))).strip()


class Thingiverse(Source):
    """Thingiverse through its official REST API, using the user's read-only App Token
    (the THINGIVERSE_TOKEN environment variable, or {"token": "..."} in data/thingiverse.json)."""

    id = "thingiverse"
    name = "Thingiverse"
    file_types = ("stl", "3mf")
    sorts = (("", "Best"), ("popular", "Popular"), ("newest", "Newest"), ("makes", "Most made"))

    def model_url(self, model_id: str) -> str:
        return f"https://www.thingiverse.com/thing:{model_id}"

    def token(self) -> str:
        return self._token()

    def _token(self) -> str:
        t = os.environ.get("THINGIVERSE_TOKEN", "").strip()
        if not t and self.data_dir is not None:
            try:
                t = str(json.loads((self.data_dir / "thingiverse.json").read_text(encoding="utf-8")).get("token", "")).strip()
            except (OSError, ValueError, AttributeError):
                t = ""
        if not t:
            raise BrowseError('Thingiverse needs a free App Token: add yours in Me -> Settings -> Accounts')
        return t

    async def _get(self, path: str, **params: Any) -> Any:
        try:
            r = await self.http.get(TV_API + path, params=params, timeout=20,
                                    headers={"Authorization": f"Bearer {self._token()}", "Accept": "application/json",
                                             "User-Agent": "PrintEase 3D"})
        except httpx.HTTPError as e:
            raise BrowseError(f"Thingiverse is not reachable ({type(e).__name__})") from e
        if r.status_code in (401, 403):
            raise BrowseError("Thingiverse refused the request (check the App Token, or it is blocking this server)")
        if r.status_code == 404:
            raise BrowseError("Thingiverse has no model with that id")
        if r.status_code != 200:
            raise BrowseError(f"Thingiverse answered HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as e:
            raise BrowseError("Thingiverse sent something unreadable") from e

    @staticmethod
    def _row(i: dict) -> dict:
        return {"source": "thingiverse", "id": str(i["id"]), "name": i.get("name") or "Untitled",
                "author": (i.get("creator") or {}).get("name"), "thumbnail": _tv_image_ok(i.get("preview_image") or i.get("thumbnail") or ""),
                "downloads": None, "likes": i.get("like_count"), "rating": None}

    async def search(self, q: str, page: int = 1, sort: str = "", category: str = "", makes: bool = False, days: int = 0) -> list[dict]:
        if sort and sort not in {k for k, _ in self.sorts}:
            raise BrowseError("Unknown sort order")
        q = q.strip()
        if q:
            data = await self._get(f"/search/{q.replace('/', ' ')}", type="things", page=page, per_page=PAGE,
                                   sort=sort or "relevant")
        else:
            data = await self._get("/newest" if sort == "newest" else "/popular", page=page, per_page=PAGE)
        return self.map_search(data)

    def map_search(self, data: Any) -> list[dict]:
        """Search or feed JSON from Thingiverse (fetched by the server, or by the phone) -> result cards."""
        hits = data.get("hits") if isinstance(data, dict) else data
        return [self._row(i) for i in hits or [] if isinstance(i, dict) and i.get("id")]

    async def detail(self, model_id: str) -> dict:
        t = await self._get(f"/things/{model_id}")
        try:
            raw_files = await self._get(f"/things/{model_id}/files")
        except BrowseError:
            raw_files = []
        raw_images = await self._get(f"/things/{model_id}/images") if isinstance(t, dict) and t.get("default_image") else []
        return self.map_detail(t, raw_files, raw_images)

    def map_detail(self, t: Any, raw_files: Any, raw_images: Any) -> dict:
        """A thing, its files and its images (Thingiverse JSON) -> the model page."""
        if not isinstance(t, dict) or not t.get("id"):
            raise BrowseError("Thingiverse has no model with that id")
        files, other = [], []
        for f in raw_files if isinstance(raw_files, list) else []:
            name = f.get("name") or ""
            if not f.get("id") or not name:
                continue
            row = {"id": str(f["id"]), "type": "3mf" if name.lower().endswith(".3mf") else "stl", "name": name,
                   "size": f.get("size"), "note": "", "downloads": f.get("download_count"), "created": (f.get("date") or "")[:10] or None,
                   "preview": _tv_image_ok(f.get("thumbnail") or "")}
            (files if name.lower().endswith(MODEL_EXTS) else other).append(row)
        images = []
        for im in raw_images if isinstance(raw_images, list) else []:
            sizes = {f"{s.get('type')}/{s.get('size')}": s.get("url") for s in im.get("sizes") or [] if s.get("url")}
            u = _tv_image_ok(sizes.get("display/large") or next(iter(sizes.values()), ""))
            if u:
                images.append(u)
        if not images and _tv_image_ok(t.get("thumbnail") or ""):
            images = [t["thumbnail"]]
        creator = t.get("creator") or {}
        blocks = html_to_blocks(t.get("description_html") or t.get("description") or "", _tv_image_ok)
        instr = html_to_blocks(t.get("instructions_html") or "", _tv_image_ok)
        if instr:
            blocks = blocks + [{"type": "h", "level": 2, "text": [{"text": "Print settings and instructions"}]}] + instr
        lic = t.get("license")
        return {"source": "thingiverse", "id": str(t["id"]), "name": t.get("name") or "Untitled",
                "author": creator.get("name"), "author_avatar": _tv_image_ok(creator.get("thumbnail") or ""),
                "description": _plain(t.get("description_html") or t.get("description") or "")[:300],
                "blocks": blocks, "likes": t.get("like_count"), "downloads": t.get("download_count"),
                "makes": t.get("make_count"), "views": t.get("view_count"), "collections": t.get("collect_count"), "rating": None,
                "published": (t.get("added") or t.get("created_at") or "")[:10] or None,
                "license": lic if isinstance(lic, str) else None, "category": None,
                "tags": [x["name"] for x in t.get("tags") or [] if isinstance(x, dict) and x.get("name")][:20],
                "designer_print": {"hours": None, "grams": None, "nozzles": [], "materials": [], "printer": None},
                "images": images, "remix_of": [{"id": str(a["id"]), "name": a.get("name") or "another model", "url": None}
                                               for a in t.get("ancestors") or [] if isinstance(a, dict) and str(a.get("id") or "").isdigit()][:5],
                "files": files, "other_files": other, "sliced_files": [], "pdf": None,
                "url": self.model_url(str(t["id"]))}

    async def comments(self, model_id: str, offset: int = 0, limit: int = 20) -> dict:
        data = await self._get(f"/things/{model_id}/comments", page=offset // limit + 1, per_page=limit)
        return self.map_comments(data, offset, limit)

    def map_comments(self, data: Any, offset: int = 0, limit: int = 20) -> dict:
        rows = [c for c in (data if isinstance(data, list) else (data or {}).get("items") or []) if isinstance(c, dict)]
        by_id = {c.get("id"): c for c in rows}

        def root_of(c: dict) -> Any:        # replies to replies are all shown under the comment that started the thread
            seen = 0
            while c.get("parent_id") in by_id and seen < 50:
                c, seen = by_id[c["parent_id"]], seen + 1
            return c.get("id")

        def row(c: dict) -> dict | None:
            text = _plain(c.get("body_html") or c.get("body") or "")
            images = [u for u in (_tv_image_ok((a or {}).get("url") or (a or {}).get("thumbnail") or "") for a in c.get("attachments") or []) if u]
            if not c.get("id") or (not text and not images):
                return None
            u = c.get("user") or {}
            return {"id": str(c["id"]), "author": u.get("name") or "Unknown", "avatar": _tv_image_ok(u.get("thumbnail") or ""),
                    "created": (c.get("added") or "")[:10] or None, "text": text, "images": images, "replies": []}

        out, roots = [], {}
        for c in rows:
            r = row(c)
            if r is None:
                continue
            if c.get("parent_id") in by_id:
                continue
            roots[c["id"]] = r
            out.append(r)
        for c in sorted((c for c in rows if c.get("parent_id") in by_id), key=lambda c: c.get("added") or ""):
            r, parent = row(c), roots.get(root_of(c))
            if r and parent:
                parent["replies"].append(r)
        return {"comments": out, "next_offset": offset + len(rows) if len(rows) == limit else None}   # more than `limit` rows: Thingiverse ignored per_page and sent them all

    async def download_link(self, model_id: str, file_id: str, file_type: str) -> str:
        f = await self._get(f"/things/{model_id}/files/{file_id}")
        link = (f or {}).get("direct_url") or (f or {}).get("public_url") or ""
        if not link:
            raise BrowseError("Thingiverse has no download link for this file")
        return safe_download_url(link)


MW_API = "https://api.bambulab.com"
MW_CDN = ("https://makerworld.bblmw.com/", "https://public-cdn.bblmw.com/", "https://public-cdn.bambulab.com/")


def _mw_image_ok(src: str) -> str | None:
    u = (src or "").strip()
    return u if u.startswith(MW_CDN) else None


def _mw_tags(v: Any) -> list[str]:
    return [t for t in v if isinstance(t, str)][:20] if isinstance(v, list) else []


class MakerWorld(Source):
    """MakerWorld through the Bambu Cloud API. Search and model pages are public; the 3MF download needs the
    Bambu login set up in Me -> Accounts. Each print profile of a model is one importable file."""

    id = "makerworld"
    name = "MakerWorld"
    file_types = ("3mf",)
    sorts = (("foryou", "For You"), ("trending", "Trending"), ("following", "Following"), ("", "Newest"),
             ("likeCount", "Most liked"), ("downloadCount", "Most downloaded"), ("printCount", "Most printed"))
    has_date_filter = True
    feeds = ("foryou", "trending", "following")   # ready-made lists: only without search text, category or date

    def model_url(self, model_id: str) -> str:
        return f"https://makerworld.com/models/{model_id}"

    async def _get(self, path: str, auth: str | None = None, **params: Any) -> Any:
        headers = {"User-Agent": "PrintEase 3D", "Accept": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {auth}"
        try:
            r = await self.http.get(MW_API + path, params=params, headers=headers, timeout=20)
        except httpx.HTTPError as e:
            raise BrowseError(f"MakerWorld is not reachable ({type(e).__name__})") from e
        if r.status_code in (401, 403):
            raise BrowseError("MakerWorld only allows downloads when signed in")
        if r.status_code == 404:
            raise BrowseError("MakerWorld has no model with that id")
        if r.status_code != 200:
            raise BrowseError(f"MakerWorld answered HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as e:
            raise BrowseError("MakerWorld sent something unreadable") from e

    async def search(self, q: str, page: int = 1, sort: str = "", category: str = "", makes: bool = False, days: int = 0) -> list[dict]:
        if sort and sort not in {k for k, _ in self.sorts}:
            raise BrowseError("Unknown sort order")
        if days not in (0, 7, 30):
            raise BrowseError("Unknown date filter")
        window: dict[str, Any] = {"limit": PAGE, "offset": (page - 1) * PAGE}
        if sort in self.feeds and not q.strip() and not category and not days:
            data = await self._feed(sort, window)
        else:
            params: dict[str, Any] = {"keyword": q.strip(), **window}
            if sort and sort not in self.feeds:
                params["orderBy"] = sort
            if category:
                params["categories"] = category
            if days:
                params["designCreateSince"] = days
            data = await self._get("/v1/search-service/select/design2", **params)
        hits = (data.get("hits") if isinstance(data, dict) else None) or []
        return [{"source": "makerworld", "id": str(i["id"]), "name": i.get("title") or "Untitled",
                 "author": (i.get("designCreator") or {}).get("name"), "thumbnail": _mw_sized(_mw_image_ok(i.get("cover") or ""), 640),
                 "downloads": i.get("downloadCount"), "likes": i.get("likeCount"), "rating": None}
                for i in ((h.get("design") or h) for h in hits if isinstance(h, dict)) if i.get("id")]

    async def _feed(self, feed: str, window: dict) -> Any:
        """For You / Trending / Following. With a Bambu login they are personal; the first two work without."""
        from . import bambu
        t = bambu.token(self.data_dir)
        if feed == "foryou":
            path, params = "/v1/design-recommend-service/my/for-you", {"seed": int(time.time() // 86400), **window}
        else:
            path, params = "/v1/search-service/select/design/nav", {"navKey": feed.capitalize(), **window}
        if feed == "following" and not t:
            raise BrowseError("Log in to Bambu (Me -> Accounts) to see the people you follow")
        try:
            return await self._get(path, auth=t, **params)
        except BrowseError:
            if not t or feed == "following":
                raise
            return await self._get(path, **params)   # a stale login must not hide a public feed

    async def categories(self) -> list[dict]:
        if _MW_CATEGORIES.get("at", 0) > time.monotonic() - 6 * 3600 and _MW_CATEGORIES.get("items"):
            return _MW_CATEGORIES["items"]
        data = await self._get("/v1/search-service/homepage/nav")
        items = [{"id": n["key"].removeprefix("category_"), "name": n.get("name") or n["key"]}
                 for n in (data.get("navs") if isinstance(data, dict) else None) or []
                 if re.fullmatch(r"category_\d+", n.get("key") or "")]
        _MW_CATEGORIES.update(at=time.monotonic(), items=items)
        return items

    async def detail(self, model_id: str) -> dict:
        d = await self._get(f"/v1/design-service/design/{model_id}")
        if not isinstance(d, dict) or not d.get("id"):
            raise BrowseError("MakerWorld has no model with that id")
        ext = d.get("designExtension") or {}
        # the cover (the picture on the search card) first: design_pictures often leave it out
        pics = [d.get("coverUrl") or ""] + [p.get("url") or "" for p in ext.get("design_pictures") or [] if isinstance(p, dict)]
        images = list(dict.fromkeys(u for u in (_mw_sized(_mw_image_ok(x), 1000) for x in pics) if u))
        files, designer, default_id, photos = [], {}, d.get("defaultInstanceId"), []
        score_sum = rate_n = 0
        for inst in d.get("instances") or []:
            if not isinstance(inst, dict) or not inst.get("id"):
                continue
            info = (inst.get("extention") or {}).get("modelInfo") or {}
            plate = next(iter(info.get("plates") or []), {}) or {}
            comp = info.get("compatibility") or {}
            title = (inst.get("title") or f"profile {inst['id']}").strip()
            safe = re.sub(r"[^\w .()+%-]", "_", title)[:80].strip() or str(inst["id"])
            secs, grams = _num(plate.get("prediction") or inst.get("prediction")), _num(plate.get("weight") or inst.get("weight"))
            filaments = [{"type": f.get("type"), "color": f.get("color") if re.fullmatch(r"#[0-9A-Fa-f]{6,8}", f.get("color") or "") else None,
                          "grams": _num(f.get("usedG"))}
                         for f in (inst.get("instanceFilaments") or plate.get("filaments") or []) if isinstance(f, dict) and f.get("type")]
            printers = [x for x in [comp.get("devProductName")] + [o.get("devProductName") for o in info.get("otherCompatibility") or [] if isinstance(o, dict)] if x]
            rc, rt = inst.get("ratingCount") or 0, inst.get("ratingScoreTotal") or 0
            score_sum += rt if isinstance(rt, (int, float)) else 0
            rate_n += rc if isinstance(rc, int) else 0
            files.append({"id": str(inst["id"]), "type": "3mf", "name": safe + ".3mf", "size": (info.get("f3mf") or {}).get("size"),
                          "note": _plain(inst.get("summary") or ""), "created": (inst.get("createTime") or "")[:10] or None,
                          "preview": _mw_image_ok(((plate.get("thumbnail") or {}).get("url")) or ""),
                          "hours": round(secs / 3600, 2) if secs else None, "grams": grams, "filaments": filaments,
                          "printers": printers[:20], "prints": inst.get("printCount"), "needs_ams": bool(inst.get("needAms")),
                          "rating": {"avg": round(rt / rc, 1), "count": rc} if rc and rt else None})
            photos += [u for u in (_mw_sized(_mw_image_ok(pp.get("url") or ""), 1000) for pp in inst.get("pictures") or []
                                   if isinstance(pp, dict) and pp.get("isRealLifePhoto")) if u]
            if not designer or inst["id"] == default_id:
                designer = {"hours": round(secs / 3600, 2) if secs else None, "grams": grams,
                            "nozzles": [n for n in [_num(comp.get("nozzleDiameter"))] if n],
                            "materials": sorted({f["type"] for f in filaments if f.get("type")}), "printer": comp.get("devProductName")}
        images += [u for u in dict.fromkeys(photos) if u not in images][:12]
        rating = {"avg": round(score_sum / rate_n, 1), "count": rate_n} if rate_n and score_sum else None
        creator = d.get("designCreator") or {}
        cats = [c["name"] for c in d.get("categories") or [] if isinstance(c, dict) and c.get("name")]
        return {"source": "makerworld", "id": str(d["id"]), "name": d.get("title") or "Untitled", "author": creator.get("name"),
                "author_avatar": _mw_image_ok(creator.get("avatar") or ""), "description": "",
                "blocks": html_to_blocks(re.sub(r"<(commercialme|boostme)>.*?</\1>", " ", d.get("summary") or "", flags=re.S), _mw_image_ok),
                "likes": d.get("likeCount"), "downloads": d.get("downloadCount"), "makes": d.get("printCount"), "views": None,
                "collections": d.get("collectionCount"), "rating": rating, "published": (d.get("createTime") or "")[:10] or None,
                "license": d.get("license"), "category": cats[-1] if cats else None, "tags": _mw_tags(d.get("tags")),
                "designer_print": designer or {"hours": None, "grams": None, "nozzles": [], "materials": [], "printer": None},
                "images": images, "remix_of": [], "files": files, "other_files": [], "sliced_files": [], "pdf": None,
                "url": self.model_url(str(d["id"]))}

    async def comments(self, model_id: str, offset: int = 0, limit: int = 20) -> dict:
        """Reviews (stars, text, photos of the print) and comments together, the most liked first."""
        data = await self._get("/v1/comment-service/commentandrating", designId=model_id, type=0, offset=offset, limit=limit)
        hits = (data.get("hits") if isinstance(data, dict) else None) or []
        out, need = [], []
        for h in hits:
            if not isinstance(h, dict):
                continue
            rev = h.get("ratingItem") if h.get("type") == 2 else None
            c = rev or h.get("comment") or {}
            u = (c.get("creator") if rev else c.get("user")) or {}
            text = (c.get("content") or "").strip()
            images = [x for x in (_mw_image_ok(i if isinstance(i, str) else (i or {}).get("url", "")) for i in c.get("images") or []) if x]
            if not c.get("id") or (not text and not images):
                continue
            row = {"id": f"{'r' if rev else 'c'}{c['id']}", "author": u.get("name") or "Unknown", "avatar": _mw_image_ok(u.get("avatar") or ""),
                   "created": (c.get("createTime") or "")[:10] or None, "text": text, "images": images, "replies": [],
                   "stars": c.get("score") if rev and isinstance(c.get("score"), int) else None, "likes": c.get("likeCount") or None}
            out.append(row)
            if (c.get("replyCount") or 0) > 0 and len(need) < 10:
                need.append((row, bool(rev), c["id"]))
        for (row, _, _), replies in zip(need, await asyncio.gather(*(self._replies(is_rev, cid) for _, is_rev, cid in need))):
            row["replies"] = replies
        return {"comments": out, "next_offset": offset + len(hits) if len(hits) >= limit and offset + len(hits) < 200 else None}

    async def _replies(self, is_review: bool, cid: Any) -> list[dict]:
        """The first few replies to a review or comment (the designer's answers are the useful ones); a failure just means none."""
        try:
            if is_review:
                data = await self._get(f"/v1/comment-service/rating/{cid}/reply", offset=0, limit=5)
                rows = [(r, r.get("creator")) for r in (data.get("hits") if isinstance(data, dict) else None) or []]
            else:
                data = await self._get(f"/v1/comment-service/comment/{cid}/reply", offset=0, limit=5)
                rows = [(r, r.get("user")) for r in (data.get("replies") if isinstance(data, dict) else None) or []]
        except BrowseError:
            return []
        out = []
        for r, u in rows:
            if not isinstance(r, dict) or not r.get("id"):
                continue
            text = (r.get("content") or "").strip()
            if text:
                u = u or {}
                out.append({"id": f"p{r['id']}", "author": u.get("name") or "Unknown", "avatar": _mw_image_ok(u.get("avatar") or ""),
                            "created": (r.get("createTime") or "")[:10] or None, "text": text, "images": [], "replies": [],
                            "stars": None, "likes": r.get("likeCount") or None})
        return out

    async def download_link(self, model_id: str, file_id: str, file_type: str) -> str:
        from . import bambu
        t = bambu.token(self.data_dir)
        if not t:
            raise BrowseError("MakerWorld only allows downloads when signed in")
        d = await self._get(f"/v1/design-service/instance/{file_id}/f3mf", auth=t, type="download")
        url = (d or {}).get("url") if isinstance(d, dict) else ""
        if not url:
            raise BrowseError("MakerWorld gave no download link for this profile")
        return safe_download_url(url)


REGISTRY: dict[str, type[Source]] = {c.id: c for c in (Printables, Thingiverse, MakerWorld)}
SOURCES = [{"id": c.id, "name": c.name, "sorts": [{"id": k, "name": n} for k, n in c.sorts], "makes_filter": c.has_makes_filter,
            "date_filter": c.has_date_filter}
           for c in REGISTRY.values()]


_MENTION = re.compile(r"##user-\d+##\s*")


def _comment(c: dict) -> dict | None:
    """A comment worth showing: it has words or pictures. User mentions (##user-123##) are dropped."""
    text = _MENTION.sub("", c.get("text") or "").strip()
    images = [u for u in (media(i.get("filePath")) for i in c.get("images") or []) if u]
    if not c.get("id") or (not text and not images):
        return None
    author = c.get("author") or {}
    return {"id": str(c["id"]), "author": author.get("publicUsername") or "Unknown", "avatar": media(author.get("avatarFilePath")),
            "created": (c.get("created") or "")[:10] or None, "text": text, "images": images}
