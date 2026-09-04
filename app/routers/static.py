"""Static-file routes (only ``slices/tokens.css`` for now).

The slice ships its design tokens as a real file in ``slices/``; the
screens reference it via ``<link rel="stylesheet" href="/slices/tokens.css">``.
This module is the tiny route that reads the file and writes it back.
"""
from __future__ import annotations

import os
from app.httpd import Response, Router


_SLICES_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "slices")
)


router = Router()


@router.add("GET", "/slices/{path}")
def serve_slice(request: Request) -> Response:
    """Serve a file from the ``slices/`` directory.

    The path is sanitized — only relative paths inside ``slices/`` are
    served, and only for known file types. Unknown files return 404.
    """
    rel = request.path_params["path"]
    if ".." in rel or rel.startswith("/"):
        return Response(status=404, body="not found")
    full = os.path.join(_SLICES_DIR, rel)
    if not os.path.isfile(full):
        return Response(status=404, body="not found")
    if not (full.endswith(".css") or full.endswith(".js") or full.endswith(".html")):
        return Response(status=404, body="not found")
    with open(full, "rb") as fh:
        data = fh.read()
    ctype = "text/css; charset=utf-8" if full.endswith(".css") else "application/octet-stream"
    return Response(status=200, body=data, headers={"Content-Type": ctype})


__all__ = ["router"]
