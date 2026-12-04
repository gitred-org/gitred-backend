import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from main import app
from src.gitred_backend.config import settings
from src.gitred_backend.crypto import open_access_token, seal, seal_access_token
from src.gitred_backend.forgejo import forgejo_proxy_request
from src.gitred_backend.routes import _upstream_path


class ProxyRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_cookie_key = settings.cookie_key
        settings.cookie_key = Fernet.generate_key().decode()
        self.session = {
            "sub": 42,
            "username": "tester",
            "access_token": "forgejo-upstream-token",
            "refresh_token": "refresh-token",
            "expires_at": time.time() + 3600,
        }
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        settings.cookie_key = self.previous_cookie_key

    def test_proxy_requires_valid_bearer_and_keeps_repos_alias(self) -> None:
        self.assertEqual(self.client.get("/api/repos").status_code, 401)
        bearer = seal_access_token(self.session)
        expired = seal({
            "token_type": "gitred_access",
            "expires_at": int(time.time()) - 1,
            "session": self.session,
        })
        self.assertEqual(
            self.client.get("/api/repos", headers={"Authorization": f"Bearer {expired}"}).status_code,
            401,
        )
        forwarded_response = Response(
            content=b"upstream payload",
            status_code=201,
            headers={"Content-Type": "text/plain"},
        )

        mocked = AsyncMock(return_value=forwarded_response)
        with patch("src.gitred_backend.routes.forgejo_proxy_request", mocked):
            response = self.client.get(
                "/api/repos?sort=updated",
                headers={"Authorization": f"Bearer {bearer}"},
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.content, b"upstream payload")
        call = mocked.call_args
        self.assertEqual(call.args[2], "user/repos")
        self.assertEqual(call.kwargs["params"], [("sort", "updated"), ("limit", "50")])

    def test_repository_search_proxies_query_to_forgejo(self) -> None:
        bearer = seal_access_token(self.session)
        forwarded_response = Response(
            content=b'{"data":[],"ok":true}',
            status_code=200,
            headers={"Content-Type": "application/json"},
        )
        mocked = AsyncMock(return_value=forwarded_response)

        with patch("src.gitred_backend.routes.forgejo_proxy_request", mocked):
            response = self.client.get(
                "/api/repositories/search?q=angular%20repo",
                headers={"Authorization": f"Bearer {bearer}"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": [], "ok": True})
        call = mocked.call_args
        self.assertEqual(call.args[2], "repos/search")
        self.assertEqual(call.kwargs["params"], [("q", "angular repo")])

    def test_user_search_proxies_query_to_forgejo(self) -> None:
        bearer = seal_access_token(self.session)
        forwarded_response = Response(
            content=b'{"data":[],"ok":true}',
            status_code=200,
            headers={"Content-Type": "application/json"},
        )
        mocked = AsyncMock(return_value=forwarded_response)

        with patch("src.gitred_backend.routes.forgejo_proxy_request", mocked):
            response = self.client.get(
                "/api/users/search?q=octo%20cat",
                headers={"Authorization": f"Bearer {bearer}"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": [], "ok": True})
        call = mocked.call_args
        self.assertEqual(call.args[2], "users/search")
        self.assertEqual(call.kwargs["params"], [("q", "octo cat")])

    def test_user_search_requires_non_empty_query(self) -> None:
        bearer = seal_access_token(self.session)

        response = self.client.get(
            "/api/users/search?q=",
            headers={"Authorization": f"Bearer {bearer}"},
        )

        self.assertEqual(response.status_code, 422)

    def test_access_token_endpoint_requires_session_cookie(self) -> None:
        self.assertEqual(self.client.post("/auth/access-token").status_code, 401)

        self.client.cookies.set("gitred_session", seal(self.session))
        response = self.client.post("/auth/access-token")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["expires_in"], 240)
        token_session = open_access_token(response.json()["access_token"])
        self.assertEqual(token_session["access_token"], "forgejo-upstream-token")

    def test_options_does_not_require_bearer(self) -> None:
        self.assertEqual(self.client.options("/api/repos").status_code, 204)

    def test_proxy_rejects_parent_path_segments(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            _upstream_path("repos/../../admin")
        self.assertEqual(raised.exception.status_code, 400)


class RawProxyTests(unittest.IsolatedAsyncioTestCase):
    async def test_preserves_body_query_and_binary_response_without_forwarding_cookies(self) -> None:
        captured = {}

        def upstream_handler(request: httpx.Request) -> httpx.Response:
            captured["request"] = request
            return httpx.Response(
                206,
                content=b"\x00binary\xff",
                headers={
                    "Content-Type": "application/octet-stream",
                    "Set-Cookie": "forgejo=secret",
                    "Connection": "x-upstream-private",
                    "X-Upstream-Private": "discard",
                },
            )

        real_async_client = httpx.AsyncClient

        def mock_async_client(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(upstream_handler)
            return real_async_client(*args, **kwargs)

        async def receive():
            return {"type": "http.request", "body": b"body\x00", "more_body": False}

        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/repos/acme/demo",
                "raw_path": b"/api/repos/acme/demo",
                "query_string": b"page=2&page=3",
                "headers": [
                    (b"authorization", b"Bearer client-token"),
                    (b"cookie", b"session=browser-secret"),
                    (b"content-type", b"application/octet-stream"),
                    (b"connection", b"x-private"),
                    (b"x-private", b"do-not-forward"),
                ],
                "client": ("127.0.0.1", 1234),
                "server": ("test", 80),
                "root_path": "",
            },
            receive=receive,
        )

        with patch("src.gitred_backend.forgejo.httpx.AsyncClient", mock_async_client):
            response = await forgejo_proxy_request(
                request,
                {"access_token": "forgejo-secret"},
                "repos/acme/demo",
            )

        upstream_request = captured["request"]
        self.assertEqual(upstream_request.url.path, "/api/v1/repos/acme/demo")
        self.assertEqual(upstream_request.url.query, b"page=2&page=3")
        self.assertEqual(upstream_request.content, b"body\x00")
        self.assertEqual(upstream_request.headers["authorization"], "Bearer forgejo-secret")
        self.assertNotIn("cookie", upstream_request.headers)
        self.assertNotIn("x-private", upstream_request.headers)
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.body, b"\x00binary\xff")
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        self.assertNotIn("set-cookie", response.headers)
        self.assertNotIn("x-upstream-private", response.headers)


if __name__ == "__main__":
    unittest.main()