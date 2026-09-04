"""Shared test fixtures for the engineering task entity.

Tests are written against ``unittest`` (stdlib) rather than pytest —
the sandbox does not have pytest available, and the slice's
"no new libraries" rule rules out adding it. The helpers in this
module give every test a fresh in-memory database, the same seeded
users and parts as the spec, and a small HTTP client wired to a
local server.

Typical use::

    from tests.conftest import TestCase
    class T(TestCase):
        def test_thing(self):
            self.create_task({"title": "x", "task_type": "drawing-review", ...})
            self.assertEqual(...)

``TestCase`` is a thin ``unittest.TestCase`` subclass. The HTTP client
is available as ``self.client``; the engine is available as
``self.engine``; the seeded fixtures are available as ``self.fx``.
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import unittest

# Make the project root importable so ``app.*`` resolves from the
# test files. The tests are typically invoked from the project root
# with ``python3 -m unittest discover tests``; this guard covers the
# case where they are invoked from inside ``tests/``.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app import db as _db  # noqa: E402
from app.httpd import make_server, serve_in_thread  # noqa: E402
from app.main import make_app  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture data — mirrors the packet's scenarios.yaml.
# ---------------------------------------------------------------------------


USERS = [
    # (id, role, us_person)
    ("mgr-1", "engineering-manager", True),
    ("re-1", "responsible-engineer", True),
    ("me-1", "manufacturing-engineer", True),
    ("pln-1", "planner", True),
    ("read-1", "read_all", False),
]

PARTS = [
    # (part_ref, itar_controlled, project_ref)
    ("PART-A1", False, "PO-1001"),
    ("PART-C9", True, None),
]


def seed(engine) -> None:
    """Create the ``users`` and ``parts`` tables and seed them.

    These tables are not part of the engineering task entity — they
    are stubs for the dependencies the packet names as
    ``item-master-core-01`` and ``user-role-registry``. The slice
    reads them via small resolvers (see ``app.services.itar`` and
    ``app.services.actor``) so the test can be self-contained.
    """
    engine.executescript(
        r"""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            role TEXT NOT NULL,
            us_person INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS parts (
            part_ref TEXT PRIMARY KEY,
            itar_controlled INTEGER NOT NULL,
            project_ref TEXT
        );
        """
    )
    for uid, role, usp in USERS:
        engine.execute(
            "INSERT OR REPLACE INTO users (id, role, us_person) VALUES (?, ?, ?)",
            (uid, role, 1 if usp else 0),
        )
    for pref, ctrl, proj in PARTS:
        engine.execute(
            "INSERT OR REPLACE INTO parts (part_ref, itar_controlled, project_ref) VALUES (?, ?, ?)",
            (pref, 1 if ctrl else 0, proj),
        )
    engine.commit()


# ---------------------------------------------------------------------------
# Test case base
# ---------------------------------------------------------------------------


class TestCase(unittest.TestCase):
    """A ``unittest.TestCase`` with a fresh in-memory database and HTTP client."""

    def setUp(self) -> None:  # noqa: D401 — unittest protocol
        self.engine = _db.make_engine(":memory:")
        seed(self.engine)
        _db.set_engine(self.engine)
        # Spin up a local server bound to a free port.
        self._server, self.base_url = make_server(make_app(), host="127.0.0.1", port=0)
        self._thread = serve_in_thread(self._server)
        self.fx = {
            "mgr-1": {"role": "engineering-manager", "us_person": True},
            "re-1": {"role": "responsible-engineer", "us_person": True},
            "me-1": {"role": "manufacturing-engineer", "us_person": True},
            "pln-1": {"role": "planner", "us_person": True},
            "read-1": {"role": "read_all", "us_person": False},
        }

    def tearDown(self) -> None:  # noqa: D401
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    # -- HTTP client helpers -------------------------------------------------

    def _conn(self) -> http.client.HTTPConnection:
        host, port = self._server.server_address[:2]
        return http.client.HTTPConnection(host, port, timeout=5)

    def request(
        self,
        method: str,
        path: str,
        body: dict = None,
        actor: str = "mgr-1",
        us_person: bool = True,
    ):
        """Send a JSON request and return ``(status, body)``."""
        conn = self._conn()
        try:
            payload = b"" if body is None else json.dumps(body).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "X-Actor": actor,
                "X-Us-Person": "true" if us_person else "false",
            }
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            ctype = resp.getheader("Content-Type", "")
            if "json" in ctype.lower():
                parsed = json.loads(data.decode("utf-8")) if data else None
            else:
                parsed = data.decode("utf-8", errors="replace")
            return resp.status, parsed
        finally:
            conn.close()

    def get(self, path: str, actor: str = "mgr-1", us_person: bool = True):
        return self.request("GET", path, actor=actor, us_person=us_person)

    def post(self, path: str, body: dict = None, actor: str = "mgr-1", us_person: bool = True):
        return self.request("POST", path, body=body, actor=actor, us_person=us_person)

    def put(self, path: str, body: dict = None, actor: str = "mgr-1", us_person: bool = True):
        return self.request("PUT", path, body=body, actor=actor, us_person=us_person)

    # -- High-level helpers used by the AC tests ----------------------------

    def create_task(
        self,
        body: dict,
        actor: str = "mgr-1",
        us_person: bool = True,
    ):
        """POST /engineering/tasks with ``body`` and return ``(status, body)``."""
        return self.post("/engineering/tasks", body=body, actor=actor, us_person=us_person)

    def create_default_open(self, actor: str = "mgr-1", **overrides) -> dict:
        """Create the packet's seed task and return the task body."""
        body = {
            "title": "Review drawing rev C for clearance",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "project_ref": "PO-1001",
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
        }
        body.update(overrides)
        status, task = self.create_task(body, actor=actor)
        self.assertEqual(status, 201, msg=f"create failed: {task}")
        return task

    def assertRefusal(
        self,
        status: int,
        body: dict,
        guard: str,
        expected_status: int = None,
    ) -> None:
        """Assert the response is a refusal with the named guard id.

        ``expected_status`` defaults to 409 (data-shape guards). The ITAR
        guard (G-ETASK-06) returns 403 — the caller passes that explicitly.
        """
        if expected_status is None:
            expected_status = 403 if guard == "G-ETASK-06" else 409
        self.assertEqual(status, expected_status, msg=body)
        self.assertEqual(body.get("guard"), guard)
        self.assertIn("message", body)
        self.assertIn("help_topic", body)
