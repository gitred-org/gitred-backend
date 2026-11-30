import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from ..config import settings
from ..crypto import seal, seal_access_token
from ..deps import CurrentSessionDep

router = APIRouter(prefix="/auth", tags=["auth"])
STATE_COOKIE = "gitred_oauth_state"
SESSION_COOKIE = "gitred_session"


def _forgejo_root() -> str:
    return settings.forgejo_url.removesuffix("/api/v1").rstrip("/")


@router.get("/login")
def login() -> RedirectResponse:
    if not settings.client_id:
        raise HTTPException(status_code=503, detail="Forgejo OAuth is not configured")

    state = secrets.token_urlsafe(32)
    query = urlencode({
        "client_id": settings.client_id,
        "redirect_uri": settings.redirect_uri,
        "response_type": "code",
        "state": state,
    })
    response = RedirectResponse(url=f"{_forgejo_root()}/login/oauth/authorize?{query}", status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        state,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=600,
        path="/",
    )
    return response


@router.get("/callback")
async def callback(request: Request, code: str, state: str) -> RedirectResponse:
    saved_state = request.cookies.get(STATE_COOKIE)
    if not saved_state or not secrets.compare_digest(saved_state, state):
        raise HTTPException(status_code=400, detail="Invalid OAuth state")

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_response = await client.post(
            f"{_forgejo_root()}/login/oauth/access_token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.redirect_uri,
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
            },
            headers={"Accept": "application/json"},
        )

    if token_response.status_code != 200:
        raise HTTPException(status_code=502, detail="Forgejo rejected the authorization code")

    tokens = token_response.json()
    access_token = tokens.get("access_token")
    if not access_token:
        raise HTTPException(status_code=502, detail="Forgejo did not return an access token")

    async with httpx.AsyncClient(timeout=15.0) as client:
        user_response = await client.get(
            f"{settings.forgejo_url}/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )

    if user_response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not load the Forgejo user")

    user = user_response.json()
    session = {
        "sub": user.get("id"),
        "username": user.get("login") or user.get("username"),
        "access_token": access_token,
        "refresh_token": tokens.get("refresh_token", ""),
        "expires_at": time.time() + float(tokens.get("expires_in", 3600)),
    }

    response = RedirectResponse(url=settings.frontend_url, status_code=302)
    response.delete_cookie(STATE_COOKIE, path="/")
    response.set_cookie(
        SESSION_COOKIE,
        seal(session),
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=60 * 60 * 24 * 30,
        path="/",
    )
    return response


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(STATE_COOKIE, path="/")
    return {"detail": "Logged out"}


@router.post("/access-token")
def access_token(session: CurrentSessionDep, response: Response) -> dict[str, str | int]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {
        "access_token": seal_access_token(dict(session)),
        "token_type": "Bearer",
        "expires_in": 240,
    }
