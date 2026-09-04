"""Actor resolver for the engineering task entity.

The packet names ``user-role-registry`` as ``available``; the slice
imports that resolution through a single function so the entity never
depends on the registry module directly. Tests pass a known set of
users (``tests/conftest.py``); the stub here reads them from the
``users`` table that the test fixture populates, falling back to a
header-driven identity for the integration tests.

Identity is a tiny value object carrying the actor id, the role and
whether the actor is a US-person (ITAR-relevant).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.db import get_engine


@dataclass
class Identity:
    actor: str
    role: str
    us_person: bool


def resolve(actor_id: Optional[str]) -> Optional[Identity]:
    """Look up an actor by id.

    Returns ``None`` if the actor is unknown. The T-1 / T-2 / T-3 / T-4
    routes call this and refuse on ``None``; reads return an empty list
    when the actor is unknown.
    """
    if not actor_id:
        return None
    row = get_engine().execute(
        "SELECT id, role, us_person FROM users WHERE id = ?", (actor_id,)
    ).fetchone()
    if not row:
        return None
    return Identity(actor=row["id"], role=row["role"], us_person=bool(row["us_person"]))


def from_request(request) -> Identity:
    """Build an Identity from a request, header-driven for HTTP tests.

    Production code would resolve the actor from a session cookie or
    an OAuth token; for this slice the actor is passed in
    ``X-Actor`` and the US-person flag in ``X-Us-Person`` (``true`` /
    ``false``). If the headers are absent, the request is treated as
    anonymous and the routes refuse.
    """
    actor_id = request.headers.get("X-Actor") or request.headers.get("x-actor")
    us = request.headers.get("X-Us-Person") or request.headers.get("x-us-person")
    if actor_id:
        ident = resolve(actor_id)
        if ident is not None:
            return ident
    # Header fallback: build a synthetic identity for test convenience.
    return Identity(
        actor=actor_id or "anonymous",
        role="unknown",
        us_person=(us or "true").lower() in ("1", "true", "yes"),
    )


__all__ = ["Identity", "resolve", "from_request"]
