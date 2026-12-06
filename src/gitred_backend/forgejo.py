from typing import Any
import logging

import httpx
from fastapi import Request, Response

from .config import settings
from .deps import refresh_session


logger: logging.Logger = logging.getLogger(__name__)
logger.debug("DEBUG test")

_HOP_BY_HOP_HEADERS: set[str] = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
_REQUEST_ONLY_HEADERS: set[str] = _HOP_BY_HOP_HEADERS | {
    "authorization",
    "cookie",
    "host",
    "content-length",
}
_RESPONSE_ONLY_HEADERS: set[str] = _HOP_BY_HOP_HEADERS | {
    "content-encoding",
    "content-length",
    "set-cookie",
}


class ForgejoError(RuntimeError):
    def __init__(self, status_code: int, detail: Any):
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail


async def forgejo_request(session: dict, method: str, path: str, **kwargs: Any) -> Any:
    url = f"{settings.forgejo_url.rstrip('/')}/{path.lstrip('/')}"

    async def call(access_token: str) -> httpx.Response:
        async with httpx.AsyncClient(timeout=20.0) as client:
            return await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
                **kwargs,
            )

    response = await call(session["access_token"])
    if response.status_code == 401:
        renewed = await refresh_session(session)
        session.clear()
        session.update(renewed)
        response = await call(session["access_token"])

    if response.status_code >= 400:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text
        raise ForgejoError(response.status_code, detail)

    if response.status_code == 204:
        return None
    return response.json()


async def forgejo_proxy_request(
    request: Request,
    session: dict,
    path: str,
    params: list[tuple[str, str]] | None = None,
) -> Response:
    url: str = f"{settings.forgejo_url.rstrip('/')}/{path.lstrip('/')}"
    connection_headers: set[Any]: set[Any] = {
        value.strip().lower()
        for value in request.headers.get("connection", "").split(",")
        if value.strip()
    } # Set comprehension, basicamente construir um conjunto com base na iteração sobre uma expressão
    excluded_request_headers: set[str | Any] = _REQUEST_ONLY_HEADERS | connection_headers
    headers: dict[Any, Any] = {
        name: value
        for name, value in request.headers.items()
        if name.lower() not in excluded_request_headers
    }
    logger.debug(f'Request headers: {headers}')
    headers["Authorization"] = f"Bearer {session['access_token']}"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        upstream = await client.request(
            request.method,
            url,
            params=params if params is not None else request.query_params.multi_items(),
            content=await request.body(),
            headers=headers,
        )

    upstream_connection_headers = {
        value.strip().lower()
        for value in upstream.headers.get("connection", "").split(",")
        if value.strip()
    }
    excluded_response_headers = _RESPONSE_ONLY_HEADERS | upstream_connection_headers
    response_headers = {
        name: value
        for name, value in upstream.headers.items()
        if name.lower() not in excluded_response_headers
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=response_headers,
    )
