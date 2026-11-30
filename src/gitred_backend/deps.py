import time
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request, Response

from .config import settings
from .crypto import InvalidSession, open_session, seal

SESSION_COOKIE = "gitred_session"
REFRESH_MARGIN_SECONDS = 300


class Session(dict):
    pass


async def refresh_session(session: dict) -> dict:
    refresh_token = session.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Session cannot be refreshed")

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            f"{settings.forgejo_url.replace('/api/v1', '')}/login/oauth/access_token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
            },
            headers={"Accept": "application/json"},
        )

    if response.status_code != 200:
        raise HTTPException(status_code=401, detail="Could not refresh Forgejo session")

    payload = response.json()
    if "access_token" not in payload:
        raise HTTPException(status_code=401, detail="Forgejo refresh failed")

    renewed = dict(session)
    renewed["access_token"] = payload["access_token"]
    renewed["refresh_token"] = payload.get("refresh_token", refresh_token)
    renewed["expires_at"] = time.time() + float(payload.get("expires_in", 3600))
    return renewed


async def current_session(request: Request, response: Response) -> Session:
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        session = open_session(cookie)
    except InvalidSession as exc:
        raise HTTPException(status_code=401, detail="Invalid session") from exc

    if float(session.get("expires_at", 0)) <= time.time() + REFRESH_MARGIN_SECONDS:
        try:
            session = await refresh_session(session)
        except HTTPException:
            response.delete_cookie(SESSION_COOKIE, path="/")
            raise
        response.set_cookie(
            key=SESSION_COOKIE,
            value=seal(session),
            httponly=True,
            secure=settings.cookie_secure,
            samesite=settings.cookie_samesite,
            max_age=60 * 60 * 24 * 30,
            path="/",
        )

    return Session(session)


CurrentSessionDep = Annotated[Session, Depends(current_session)]
