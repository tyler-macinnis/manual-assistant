"""The request guard, the CSRF check and the security headers, one failing request each.

POST routes are found in app.routes, so every page's routes are covered as they are added.
A test-only route proves the checks before any page exists, and that a refused request
never reaches its route."""

import asyncio

import pytest
from fastapi import Form, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse, Response
from starlette.websockets import WebSocketDisconnect

from manual_assistant.web import core
from manual_assistant.web.core import Setup, render

from .web import BASE, browser, make_app

CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}


@pytest.fixture
def app(tmp_path):
    with make_app(tmp_path) as app:
        calls = app.state.test_calls = []

        @app.post("/test/post")
        def _post() -> PlainTextResponse:
            calls.append("post")
            return PlainTextResponse("done")

        @app.post("/test/form")
        def _form(name: str = Form()) -> PlainTextResponse:
            calls.append(name)
            return PlainTextResponse("done")

        @app.get("/test/page")
        def _page(request: Request) -> Response:
            return render(request, "base.html")

        @app.get("/test/fragment")
        def _fragment(request: Request) -> Response:
            return render(request, "_setup.html", setup=Setup("down", "http://x", "boom"))

        @app.get("/test/own-policy")
        def _own() -> Response:
            return Response("x", headers={"content-security-policy": "default-src 'none'"})

        @app.get("/test/crash")
        def _crash() -> None:
            raise RuntimeError("boom")

        yield app


def post_routes(app) -> list[str]:
    return [r.path for r in app.routes if isinstance(r, APIRoute) and "POST" in r.methods]


def raw(app, method: str, path: str, headers: list[tuple[bytes, bytes]], reads=None) -> int:
    """One request straight to the ASGI app, for headers httpx always sends.
    Each read of the body is appended to reads."""
    sent = []

    async def receive():
        if reads is not None:
            reads.append("read")
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


def test_post_routes_include_the_test_route(app):
    assert "/test/post" in post_routes(app)


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "localhost.x:8765", ""])
def test_foreign_host_is_refused_everywhere(app, host):
    c = browser(app)
    for method, path in (("GET", "/test/page"), ("GET", "/static/app.css"), ("POST", "/test/post")):
        r = c.request(method, path, headers={"Host": host})
        assert r.status_code == 400, (method, path)
        assert r.text == "Open the address that manual-assistant serve printed."
        assert host not in r.text or not host
    assert app.state.test_calls == []


def test_missing_host_is_refused(app):
    assert raw(app, "GET", "/test/page", []) == 400


def test_localhost_by_name_passes(app):
    c = TestClient(
        app,
        base_url="http://localhost:8765",
        headers={"Origin": "http://localhost:8765", "X-CSRF-Token": app.state.csrf},
    )
    assert c.get("/test/page").status_code == 200
    assert c.post("/test/post").status_code == 200


@pytest.mark.parametrize("origin", ["http://evil.example", "http://localhost:3000", "null", None])
def test_foreign_or_missing_origin_is_refused(app, origin):
    headers = {"X-CSRF-Token": app.state.csrf}
    if origin:
        headers["Origin"] = origin
    c = TestClient(app, base_url=BASE, headers=headers)
    for path in post_routes(app):
        r = c.post(path, data={"csrf_token": app.state.csrf, "name": "x"})
        assert r.status_code == 403, path
        assert r.text == "Reload this page."
    assert app.state.test_calls == []


def test_every_post_route_needs_the_token(app):
    good = app.state.csrf
    no_token = TestClient(app, base_url=BASE, headers={"Origin": BASE})
    wrong = TestClient(app, base_url=BASE, headers={"Origin": BASE, "X-CSRF-Token": "wrong"})
    pdf = {"files": ("m.pdf", b"%PDF-1.4", "application/pdf")}
    for path in post_routes(app):
        for c in (no_token, wrong):
            assert c.post(path, data={"name": "x"}).status_code == 403, path
            assert c.post(path, data={"name": "x"}, files=pdf).status_code == 403, path
        assert no_token.post(path, data={"csrf_token": "wrong"}).status_code == 403, path
        # Multipart must carry the header: the form field alone is not read.
        r = no_token.post(path, data={"csrf_token": good, "name": "x"}, files=pdf)
        assert r.status_code == 403, path
        assert r.text == "Reload this page."
    assert app.state.test_calls == []


def test_the_token_works_as_header_or_urlencoded_field(app):
    no_token = TestClient(app, base_url=BASE, headers={"Origin": BASE})
    assert no_token.post("/test/form", data={"csrf_token": app.state.csrf, "name": "a"}).text == (
        "done"
    )
    assert browser(app).post("/test/form", data={"name": "b"}).text == "done"
    files = {"f": ("m.pdf", b"%PDF-1.4", "application/pdf")}
    assert browser(app).post("/test/form", data={"name": "c"}, files=files).text == "done"
    assert app.state.test_calls == ["a", "b", "c"]


def test_tokens_differ_between_apps(tmp_path, app):
    with make_app(tmp_path / "other") as other:
        assert other.state.csrf != app.state.csrf
        assert len(app.state.csrf) >= 40


def test_only_get_head_and_post(app):
    with_get = {r.path for r in app.routes if isinstance(r, APIRoute) and "GET" in r.methods}
    for route in app.routes:
        if isinstance(route, APIRoute):
            assert route.methods <= {"GET", "HEAD", "POST"}, route.path
    c = browser(app)
    for path in post_routes(app):
        if path not in with_get:
            assert c.get(path).status_code == 405, path
    for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
        r = c.request(method, "/test/post")
        assert r.status_code == 405
        assert not [h for h in r.headers if h.startswith("access-control-")]
    assert app.state.test_calls == []


def test_no_cors_headers_for_a_foreign_origin(app):
    c = TestClient(app, base_url=BASE, headers={"Origin": "http://evil.example"})
    r = c.get("/test/page")
    assert r.status_code == 200
    assert not [h for h in r.headers if h.startswith("access-control-")]


def test_security_headers_on_every_kind_of_response(app):
    c = browser(app)
    no_token = TestClient(app, base_url=BASE, headers={"Origin": BASE})
    responses = {
        "page": c.get("/test/page"),
        "fragment": c.get("/test/fragment"),
        "static": c.get("/static/app.css"),
        "static 404": c.get("/static/nothing.js"),
        "400": c.get("/test/page", headers={"Host": "evil.example"}),
        "403": no_token.post("/test/post"),
        "404": c.get("/nothing"),
        "405": c.request("OPTIONS", "/test/page"),
        "500": TestClient(
            app, base_url=BASE, raise_server_exceptions=False, headers={"Origin": BASE}
        ).get("/test/crash"),
    }
    codes = [200, 200, 200, 404, 400, 403, 404, 405, 500]
    assert [r.status_code for r in responses.values()] == codes
    assert core.CSP == CSP
    for kind, r in responses.items():
        static = kind.startswith("static")
        # A static file run as a worker or opened as a page may load nothing.
        expected = HEADERS | ({"content-security-policy": "default-src 'none'"} if static else {})
        for name, value in expected.items():
            assert r.headers.get(name) == value, (kind, name)
        assert (r.headers.get("cache-control") == "no-store") == (not static), kind


def test_a_route_may_set_its_own_policy(app):
    r = browser(app).get("/test/own-policy")
    assert r.headers["content-security-policy"] == "default-src 'none'"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_refusals_are_plain_text_that_echo_nothing(app):
    r = browser(app).post("/test/form", data={})  # the form field is missing
    assert r.status_code == 400
    assert r.text == "Reload this page and try again."
    r = browser(app).get("/nothing<script>")
    assert r.status_code == 404
    assert "<script>" not in r.text and r.headers["content-type"].startswith("text/plain")


def test_built_in_docs_are_off(app):
    c = browser(app)
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert c.get(path).status_code == 404, path


def test_body_limits(app, monkeypatch):
    c = browser(app)
    big = {"name": "x" * (64 * 1024)}
    r = c.post("/test/form", data=big)
    assert r.status_code == 413
    assert r.text == "That request is too large."

    monkeypatch.setattr(core, "UPLOAD_LIMIT", 1000)
    files = {"f": ("m.pdf", b"%PDF-" + b"x" * 2000, "application/pdf")}
    r = c.post("/test/form", data={"name": "x"}, files=files)
    assert r.status_code == 413
    assert "Add the files a few at a time." in r.text
    files = {"f": ("m.pdf", b"%PDF-" + b"x" * 500, "application/pdf")}
    assert c.post("/test/form", data={"name": "small"}, files=files).status_code == 200
    assert app.state.test_calls == ["small"]


def test_a_post_without_content_length_is_refused(app):
    headers = [
        (b"host", b"127.0.0.1:8765"),
        (b"origin", b"http://127.0.0.1:8765"),
        (b"x-csrf-token", app.state.csrf.encode()),
        (b"transfer-encoding", b"chunked"),
    ]
    assert raw(app, "POST", "/test/post", headers) == 411
    assert raw(app, "POST", "/test/post", [*headers, (b"content-length", b"0")]) == 200
    assert app.state.test_calls == ["post"]


def test_websockets_are_closed(app):
    with pytest.raises(WebSocketDisconnect), browser(app).websocket_connect("/test/page"):
        pass


def test_refused_before_the_body_is_read(app):
    local = [(b"host", b"127.0.0.1:8765"), (b"content-length", b"10")]
    multipart = (b"content-type", b"multipart/form-data; boundary=x")
    for headers in (
        [*local, (b"origin", b"http://evil.example"), (b"x-csrf-token", app.state.csrf.encode())],
        [*local, (b"origin", b"http://127.0.0.1:8765"), multipart],
        [*local, (b"origin", b"http://127.0.0.1:8765"), multipart, (b"x-csrf-token", b"no")],
    ):
        reads = []
        # /test/form has a Form field, so FastAPI would read the body before any dependency.
        assert raw(app, "POST", "/test/form", headers, reads) == 403
        assert reads == []
    assert app.state.test_calls == []
