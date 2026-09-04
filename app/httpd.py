"""Tiny HTTP server glue for the engineering task entity.

The slice ships a small request dispatcher built on ``http.server``. It
is not a general-purpose framework — it exists to keep the slice free
of third-party web libraries, in line with the packet's
``cost_ceiling_monthly: "$0 USD incremental (on-premises)"`` and the
"No new libraries" rule.

The dispatch model is: a request comes in, the dispatcher walks the
list of route handlers looking for one that matches the method+path,
and invokes it. The handler returns a ``Response`` (or a plain dict /
list which is auto-serialized as JSON). The dispatcher writes the
response, the request body has already been read into ``request.json``
on demand.

Handlers are written as simple functions taking ``(request, **kwargs)``
and returning a ``Response`` or a JSON-serializable object. Each route
declares its method, path and parameter extractors; the dispatcher
matches path segments as ``{name}`` placeholders.

Concurrency: the server uses ``ThreadingHTTPServer`` so concurrent
requests are served in parallel. The SLO ("task list p95 < 800ms;
create/transition/assign p95 < 1s") is achievable under concurrent
load only with a threaded or async server; the previous single-threaded
HTTPServer serialised every request behind the first. (See the
``SLO`` line in SPEC frontmatter.)
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote_plus, parse_qsl


# Maximum request body size the dispatcher will read. A task create /
# edit body is a small JSON object; 64 KiB is generous for the slice
# and bounds a single client from hanging the server with a large
# Content-Length on a tiny body (or a negative Content-Length).
MAX_BODY_BYTES = 64 * 1024


# ---------------------------------------------------------------------------
# Response and request types
# ---------------------------------------------------------------------------


@dataclass
class Response:
    """An HTTP response.

    ``body`` may be a string (sent verbatim) or a JSON-serializable
    object (auto-serialized). ``headers`` may carry extra headers in
    addition to ``Content-Type``.
    """

    status: int
    body: Any
    headers: Dict[str, str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.headers is None:
            self.headers = {}


class Request:
    """A parsed HTTP request.

    The dispatcher builds one of these for each incoming request and
    passes it to the route handler. ``path_params`` carries any ``{x}``
    matches from the route's path. ``json`` is the parsed request body
    if the content type is JSON and the body parses cleanly; otherwise
    it is ``None``.
    """

    def __init__(
        self,
        method: str,
        path: str,
        query: Dict[str, str],
        path_params: Dict[str, str],
        headers: Dict[str, str],
        body: bytes,
    ) -> None:
        self.method = method
        self.path = path
        self.query = query
        self.path_params = path_params
        self.headers = headers
        self._body = body
        self._json_cache: Any = None
        self._json_parsed: bool = False

    @property
    def json(self) -> Any:
        """Return the parsed JSON body, or None on a non-JSON or empty body."""
        if self._json_parsed:
            return self._json_cache
        self._json_parsed = True
        if not self._body:
            self._json_cache = None
            return None
        ctype = self.headers.get("Content-Type", "")
        if "json" not in ctype.lower():
            self._json_cache = None
            return None
        try:
            self._json_cache = json.loads(self._body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json_cache = None
        return self._json_cache


# ---------------------------------------------------------------------------
# Route table
# ---------------------------------------------------------------------------


# A route is a 4-tuple: (method, regex, param names, handler).
# The regex is matched against the path. The param names list tells the
# dispatcher which captured groups to put in request.path_params.
Route = Tuple[str, "re.Pattern[str]", List[str], Callable[[Request], Response]]


def _compile(method: str, path: str, handler: Callable[[Request], Response]) -> Route:
    """Compile a path spec like ``/engineering/tasks/{id}`` into a route.

    ``{id}`` becomes the named capture ``id``; other path components are
    escaped literally. The compiled regex matches the whole path.
    """
    parts: List[str] = []
    param_names: List[str] = []
    for segment in path.split("/"):
        if not segment:
            continue
        if segment.startswith("{") and segment.endswith("}"):
            name = segment[1:-1]
            param_names.append(name)
            parts.append("([^/]+)")
        else:
            parts.append(re.escape(segment))
    pattern = "^/" + "/".join(parts) + "$"
    return (method.upper(), re.compile(pattern), param_names, handler)


class Router:
    """A simple method+path dispatcher."""

    def __init__(self) -> None:
        self._routes: List[Route] = []

    def add(self, method: str, path: str) -> Callable[[Callable[[Request], Response]], Callable[[Request], Response]]:
        """Decorator to register a handler for ``method path``."""

        def wrap(fn: Callable[[Request], Response]) -> Callable[[Request], Response]:
            self._routes.append(_compile(method, path, fn))
            return fn

        return wrap

    def resolve(self, method: str, path: str) -> Tuple[Optional[Callable[[Request], Response]], Dict[str, str]]:
        """Return the matching handler and the path params, or (None, {})."""
        for m, pattern, names, handler in self._routes:
            if m != method.upper():
                continue
            m2 = pattern.match(path)
            if not m2:
                continue
            params = {names[i]: m2.group(i + 1) for i in range(len(names))}
            return handler, params
        return None, {}


# ---------------------------------------------------------------------------
# Query string parsing
# ---------------------------------------------------------------------------


def _parse_query(query: str) -> Dict[str, str]:
    """Parse a URL query string into a flat dict.

    Both keys and values are URL-decoded (``%2D`` becomes ``-``) so
    callers can compare to fields like ``"re-1"`` directly. Repeated
    keys: the last value wins; this is enough for the slice's filters
    (every filter is a single-value form field).
    """
    out: Dict[str, str] = {}
    if not query:
        return out
    for k, v in parse_qsl(query, keep_blank_values=True):
        out[unquote_plus(k)] = unquote_plus(v)
    return out


# ---------------------------------------------------------------------------
# Base handler — bridges http.server to the Router.
# ---------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    """A BaseHTTPRequestHandler that defers to a Router.

    The Router is set on the class via ``router`` (an instance attribute
    set by ``make_handler_class``). The handler reads the request body,
    builds a ``Request`` and calls the matching route. The route's
    ``Response`` (or a coerced dict) is sent back.
    """

    router: Router = None  # type: ignore[assignment]
    actor_resolver: Optional[Callable[[Request], Any]] = None

    def log_message(self, format: str, *args: Any) -> None:  # silence stdlib logging
        return

    def do_GET(self) -> None:  # noqa: N802 — http.server protocol
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def _read_content_length(self) -> Tuple[int, bool]:
        """Return ``(body_length, overflow)``.

        ``body_length`` is the number of bytes the dispatcher should
        read. A negative or non-numeric Content-Length is treated as
        0 (no body). A positive value above ``MAX_BODY_BYTES`` is
        capped at the limit and the second return value is ``True``
        so the dispatcher can return a 413 Payload Too Large instead
        of silently truncating the body — a truncated body would
        almost certainly fail to parse and look like a client bug.
        """
        raw = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw)
        except ValueError:
            return 0, False
        if length < 0:
            return 0, False
        if length > MAX_BODY_BYTES:
            return MAX_BODY_BYTES, True
        return length, False

    def _dispatch(self, method: str) -> None:
        length, overflow = self._read_content_length()
        if overflow:
            # Reject the body up front with a 413 so the client
            # doesn't block waiting for the server to read more than
            # it ever will.
            self._send_json(
                413,
                {"error": f"request body exceeds {MAX_BODY_BYTES} bytes"},
            )
            try:
                self.close_connection = True
            except Exception:
                pass
            return
        try:
            body = self.rfile.read(length) if length else b""
        except Exception:
            self._send_json(
                400,
                {"error": "could not read request body"},
            )
            try:
                self.close_connection = True
            except Exception:
                pass
            return
        path, _, query = self.path.partition("?")
        query_dict = _parse_query(query)
        handler, path_params = self.router.resolve(method, path)
        if handler is None:
            self._send_json(404, {"error": f"no route for {method} {path}"})
            return
        request = Request(
            method=method,
            path=path,
            query=query_dict,
            path_params=path_params,
            headers={k: v for k, v in self.headers.items()},
            body=body,
        )
        try:
            result = handler(request)
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(500, {"error": str(exc)})
            return
        self._send(result)

    def _send(self, result: Any) -> None:
        if isinstance(result, Response):
            body = result.body
            status = result.status
            headers = dict(result.headers)
        else:
            body = result
            status = 200
            headers = {}
        if isinstance(body, (dict, list)):
            payload = json.dumps(body, default=str).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, bytes):
            payload = body
        elif isinstance(body, str):
            payload = body.encode("utf-8")
            headers.setdefault("Content-Type", "text/html; charset=utf-8")
        else:
            payload = json.dumps(body, default=str).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        try:
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # Client hung up before the response was written. Drop the
            # connection cleanly; the request already failed.
            try:
                self.close_connection = True
            except Exception:
                pass

    def _send_json(self, status: int, body: Any) -> None:
        self._send(Response(status=status, body=body))


def make_handler_class(router: Router):
    """Return a BaseHTTPRequestHandler subclass bound to ``router``."""

    class BoundHandler(_Handler):
        pass

    BoundHandler.router = router
    return BoundHandler


# ---------------------------------------------------------------------------
# Convenience: spin up a thread-local WSGI-ish server for tests.
# ---------------------------------------------------------------------------


def make_server(router: Router, host: str = "127.0.0.1", port: int = 0):
    """Return ``(server, base_url)`` for an in-process HTTP server.

    Uses ``ThreadingHTTPServer`` so concurrent requests are served in
    parallel — the SLO (task list p95 < 800ms) is not achievable with a
    serialised single-threaded server.

    Tests use this to hit the real HTTP layer with ``http.client``;
    integration tests assert the wire-level response body and the
    status code, not just the function return.
    """
    handler_cls = make_handler_class(router)
    server = ThreadingHTTPServer((host, port), handler_cls)
    base_url = f"http://{host}:{server.server_address[1]}"
    return server, base_url


def serve_in_thread(server) -> threading.Thread:
    """Start the server in a daemon thread; the caller is responsible for
    ``server.shutdown()`` and ``server.server_close()`` after the test.
    """
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return t


__all__ = [
    "Response",
    "Request",
    "Router",
    "make_handler_class",
    "make_server",
    "serve_in_thread",
    "MAX_BODY_BYTES",
]
