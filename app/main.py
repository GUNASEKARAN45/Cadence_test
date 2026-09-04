"""Top-level app entry point for the engineering task entity.

The slice's only public surface is ``make_app()``, which returns a
``Router`` ready to be mounted on a ``BaseHTTPRequestHandler`` (see
``app.httpd``). Tests call ``make_app()`` to get the full router and
spin up a local HTTP server with ``http.client``.

For local dev, ``serve()`` runs an HTTP server on the given port. No
deployment is shipped with this slice (per the story rule) and no
Docker / CI workflow is added (per the $0-USD ceiling).
"""
from __future__ import annotations

import os

from app.httpd import Router, make_server
from app.routers.screens import router as screens_router
from app.routers.static import router as static_router
from app.routers.engineering import router as engineering_router


def make_app() -> Router:
    """Return the combined router for the engineering task entity.

    Routes are added in specificity order: more specific paths first
    (the screens router's ``/engineering/tasks/list`` and
    ``/engineering/tasks/{id}/detail`` are checked before the
    engineering router's ``/engineering/tasks/{id}``), then the
    engineering router, then the static router. The dispatcher picks
    the first match.
    """
    app = Router()
    for r in (screens_router, engineering_router, static_router):
        for method, pattern, names, handler in r._routes:
            app._routes.append((method, pattern, names, handler))
    return app


def serve(host: str = "127.0.0.1", port: int = 8080) -> None:  # pragma: no cover
    """Serve the app on ``host:port`` until interrupted (local dev only)."""
    server, _ = make_server(make_app(), host=host, port=port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":  # pragma: no cover
    serve(
        host=os.environ.get("ENGINEERING_TASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("ENGINEERING_TASK_PORT", "8080")),
    )
