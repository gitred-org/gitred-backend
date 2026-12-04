import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response

from .crypto import InvalidSession, open_access_token
from .forgejo import forgejo_proxy_request

router = APIRouter(prefix="/api", tags=["bff"])

logger = logging.getLogger(__name__)

def _session_from_bearer(request: Request) -> dict:
    authorization = request.headers.get("authorization", "")
    scheme, separator, token = authorization.partition(" ")
    logger.debug("Bearer authorization header present: %s", scheme.lower() == "bearer" and bool(token))
    if scheme.lower() != "bearer" or not separator or not token:
        raise HTTPException(
            status_code=401,
            detail="A GitRed access token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        return open_access_token(token)
    except InvalidSession as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired GitRed access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _upstream_path(path: str) -> str:
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise HTTPException(status_code=400, detail="Invalid API path")

    aliases = {
        "me": "user",
        "repos": "user/repos",
        "repositories/search": "repos/search",
    }
    return aliases.get(path, path)


async def _proxy_request(
    request: Request,
    path: str,
    params: list[tuple[str, str]] | None = None,
) -> Response:
    if request.method == "OPTIONS":
        return Response(status_code=204)

    session = _session_from_bearer(request)
    upstream_path = _upstream_path(path)
    query = params if params is not None else list(request.query_params.multi_items())
    if path == "repos" and not any(key == "limit" for key, _ in query):
        query.append(("limit", "50"))

    try:
        return await forgejo_proxy_request(request, session, upstream_path, params=query)
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Forgejo request timed out") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Forgejo") from exc


@router.get("/users/search", summary="Search for users")
async def search_users(
    request: Request,
    q: Annotated[str, Query(min_length=1, description="Search keyword")],
) -> Response:
    query = [("q", q)]
    query.extend((key, value) for key, value in request.query_params.multi_items() if key != "q")
    return await _proxy_request(request, "users/search", params=query)


@router.api_route(
    "",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
@router.api_route(
    "/",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
@router.api_route(
    "/{path:path}",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def proxy_forgejo(request: Request, path: str = "") -> Response:
    return await _proxy_request(request, path)
