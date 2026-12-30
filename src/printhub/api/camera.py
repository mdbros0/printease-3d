"""Camera routes: one shared upstream (printhub.camera), any number of viewers."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from .. import auth

router = APIRouter(prefix="/api/camera")
NO_STORE = {"Cache-Control": "no-store"}


async def mjpeg(frames: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    async for f in frames:
        yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(f) + f + b"\r\n"


@router.get("/stream")
async def stream(request: Request, p: auth.Principal = Depends(auth.require_session)):
    return StreamingResponse(mjpeg(request.app.state.camera.subscribe()), headers=NO_STORE,
                             media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/snapshot.jpg")
async def snapshot(request: Request, p: auth.Principal = Depends(auth.require_session)):
    jpeg = await request.app.state.camera.snapshot()
    if jpeg is None:
        raise HTTPException(503, "camera not answering")
    return Response(jpeg, media_type="image/jpeg", headers=NO_STORE)
