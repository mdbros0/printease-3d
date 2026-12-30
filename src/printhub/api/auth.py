"""PIN login / logout routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import auth
from ..db import log_action

router = APIRouter(prefix="/api/auth")


class LoginBody(BaseModel):
    pin: str


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    s = request.app.state
    ip = auth.client_ip(request.client.host if request.client else None,
                        request.headers.get("x-forwarded-for"))
    try:
        token = auth.login(s.db, s.limiter, body.pin, ip)
    except auth.RateLimited as e:
        log_action(s.db, "login", {"ip": ip}, "app", False, error="rate limited")
        raise HTTPException(429, str(e))
    except auth.AuthError as e:
        log_action(s.db, "login", {"ip": ip}, "app", False, error=str(e))
        raise HTTPException(401, str(e))
    log_action(s.db, "login", {"ip": ip}, "app", True)
    auth.set_session_cookie(response, token)
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    auth.logout(request.app.state.db, request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(p: auth.Principal = Depends(auth.require_session)) -> dict:
    return {"source": p.source}
