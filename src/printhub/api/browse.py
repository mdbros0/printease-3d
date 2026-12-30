"""Search public model sites and import a model into the library."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import auth
from ..browse import MODEL_EXTS, REGISTRY, SOURCES, BrowseError, Source, Thingiverse, safe_download_url
from .files import MAX_UPLOAD

router = APIRouter(prefix="/api/browse")


def _client(request: Request) -> httpx.AsyncClient:
    c = getattr(request.app.state, "browse_http", None)
    if c is None:
        c = request.app.state.browse_http = httpx.AsyncClient(follow_redirects=True)
    return c


def _site(request: Request, source: str) -> Source:
    cls = REGISTRY.get(source)
    if cls is None:
        raise HTTPException(404, "unknown source")
    return cls(_client(request), request.app.state.settings.data_dir)


def _check(site: Source, v: str, what: str) -> str:
    if not re.fullmatch(site.id_pattern, v or ""):
        raise HTTPException(400, f"{what} is not valid for {site.name}")
    return v


@router.get("/sources")
async def sources(p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return SOURCES


@router.get("/thingiverse/token")
async def thingiverse_token(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Thingiverse blocks this server (Cloudflare) but not a phone browser, so the app calls it directly
    with the user's own read-only App Token and sends the answers to /map for the same tidying as any source."""
    try:
        return {"token": Thingiverse(_client(request), request.app.state.settings.data_dir).token()}
    except BrowseError as e:
        raise HTTPException(502, str(e))


@router.post("/thingiverse/map/{kind}")
async def thingiverse_map(kind: str, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    site = Thingiverse(_client(request))
    try:
        if kind == "search":
            return {"items": site.map_search(body.get("data"))}
        if kind == "detail":
            return {**site.map_detail(body.get("thing"), body.get("files"), body.get("images")), "source_name": site.name}
        if kind == "comments":
            offset, limit = body.get("offset", 0), body.get("limit", 20)
            if not (isinstance(offset, int) and isinstance(limit, int) and 0 <= offset <= 5000 and 1 <= limit <= 50):
                raise HTTPException(400, "bad offset or limit")
            return site.map_comments(body.get("data"), offset, limit)
    except BrowseError as e:
        raise HTTPException(502, str(e))
    raise HTTPException(404, "unknown kind")


@router.get("/{source}/search")
async def search(source: str, request: Request, q: str = "", page: int = 1, sort: str = "", category: str = "", makes: bool = False, days: int = 0,
                 p: auth.Principal = Depends(auth.require_session)) -> dict:
    if len(q) > 200 or not 1 <= page <= 50:
        raise HTTPException(400, "search text up to 200 characters, page 1-50")
    site = _site(request, source)
    if category:
        _check(site, category, "category")
    try:
        return {"items": await site.search(q, page, sort, category, makes, days), "page": page}
    except BrowseError as e:
        raise HTTPException(502, str(e))


@router.get("/{source}/categories")
async def categories(source: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    try:
        return await _site(request, source).categories()
    except BrowseError as e:
        raise HTTPException(502, str(e))


@router.get("/{source}/models/{model_id}")
async def detail(source: str, model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        site = _site(request, source)
        return {**await site.detail(_check(site, model_id, "model id")), "source_name": site.name}
    except BrowseError as e:
        raise HTTPException(502, str(e))


@router.get("/{source}/models/{model_id}/comments")
async def comments(source: str, model_id: str, request: Request, offset: int = 0,
                   p: auth.Principal = Depends(auth.require_session)) -> dict:
    if not 0 <= offset <= 5000:
        raise HTTPException(400, "offset must be 0-5000")
    try:
        site = _site(request, source)
        return await site.comments(_check(site, model_id, "model id"), offset)
    except BrowseError as e:
        raise HTTPException(502, str(e))


class ImportBody(BaseModel):
    id: str
    file_id: str
    file_type: str
    name: str


@router.post("/{source}/import")
async def import_model(source: str, body: ImportBody, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    site = _site(request, source)
    model_id = _check(site, body.id, "model id")
    file_id = _check(site, body.file_id, "file id")
    if body.file_type not in site.file_types:
        raise HTTPException(400, "file_type must be " + " or ".join(site.file_types))
    base = body.name.replace("\\", "/").rsplit("/", 1)[-1]
    if not base.lower().endswith(MODEL_EXTS):
        raise HTTPException(400, "only .3mf and .stl files can be imported")
    s = request.app.state
    tmp_dir = s.settings.data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / uuid.uuid4().hex
    try:
        try:
            link = await site.download_link(model_id, file_id, body.file_type)
            await _download(_client(request), link, tmp)
        except BrowseError as e:
            raise HTTPException(502, str(e))
        try:
            model, duplicate = await s.library.add(tmp, base, source, site.model_url(model_id))
        except ValueError:
            raise HTTPException(400, "only .3mf and .stl files can be imported")
    finally:
        tmp.unlink(missing_ok=True)
    return {"model": model, "duplicate": duplicate}


async def _download(client: httpx.AsyncClient, url: str, dest: Path) -> None:
    size = 0
    try:
        async with client.stream("GET", safe_download_url(url), timeout=60, headers={"User-Agent": "Mozilla/5.0"}) as r:
            if r.status_code != 200:
                raise BrowseError(f"the download answered HTTP {r.status_code}")
            with dest.open("wb") as f:
                async for chunk in r.aiter_bytes(1024 * 256):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise BrowseError("the file is larger than 512 MB")
                    f.write(chunk)
    except httpx.HTTPError as e:
        raise BrowseError(f"the download failed ({type(e).__name__})") from e
