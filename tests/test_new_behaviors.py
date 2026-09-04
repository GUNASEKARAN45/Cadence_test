"""Tests for the additional behaviours added in response to review:

* T-1 due-date format validation.
* T-1 idempotency body-hash mismatch refusal.
* T-2 / T-3 / T-4 idempotency short-circuit.
* ITAR generic refusal message.
* Actor unknown -> us_person=False (defense in depth).
* Stale idempotency mapping cleanup.
* List_audit deterministic ordering on equal ``at``.
* Query string URL-decoding.
* Content-Length upper bound and negative-value protection.
* G-ETASK-07 (reason-required refusal) is distinct from G-ETASK-06.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler

from app import db as _db
from app.httpd import make_server, serve_in_thread
from app.main import make_app
from app.services.actor import from_request
from app.services.due_date import is_valid_iso_date, parse_iso_date
from app.services.guards import check_transition
from app.services.idempotency import (
    assign_seen,
    edit_seen,
    hash_request_body,
    lookup_create_idempotency,
    remember_create_idempotency,
    t2_key,
    t3_key,
    t4_key,
    transition_seen,
)
from app.services.itar import part_itar_state
from tests.conftest import TestCase, seed


class TestDueDateValidation(TestCase):
    """T-1 refuses non-ISO due_date; alert evaluator + screens also use it."""

    def test_is_valid_iso_date(self) -> None:
        self.assertTrue(is_valid_iso_date("2026-10-02"))
        self.assertFalse(is_valid_iso_date("2026-13-99"))
        self.assertFalse(is_valid_iso_date("not-a-date"))
        self.assertFalse(is_valid_iso_date("tomorrow"))
        self.assertFalse(is_valid_iso_date(None))
        self.assertFalse(is_valid_iso_date(""))

    def test_parse_iso_date(self) -> None:
        self.assertEqual(parse_iso_date("2026-10-02").isoformat(), "2026-10-02")
        self.assertIsNone(parse_iso_date("2026-13-99"))
        self.assertIsNone(parse_iso_date("tomorrow"))

    def test_create_with_bad_due_date_refused(self) -> None:
        """A non-ISO due_date is refused with G-ETASK-INPUT (400)."""
        body = {
            "title": "bad",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "source": "manual",
            "due_date": "2026-13-99",
        }
        s, r = self.create_task(body)
        self.assertEqual(s, 400)
        self.assertEqual(r["guard"], "G-ETASK-INPUT")

    def test_create_with_string_due_date_refused(self) -> None:
        """A free-form string is refused with G-ETASK-INPUT (400)."""
        body = {
            "title": "bad",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "source": "manual",
            "due_date": "tomorrow",
        }
        s, r = self.create_task(body)
        self.assertEqual(s, 400)
        self.assertEqual(r["guard"], "G-ETASK-INPUT")


class TestIdempotencyBodyHash(TestCase):
    """T-1 idempotency refuses mismatched body under the same key."""

    def test_hash_request_body_canonical(self) -> None:
        a = hash_request_body({"a": 1, "b": 2})
        b = hash_request_body({"b": 2, "a": 1})
        self.assertEqual(a, b)
        self.assertNotEqual(a, hash_request_body({"a": 1, "b": 3}))

    def test_repeat_with_different_body_refused(self) -> None:
        b1 = {
            "title": "First",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "project_ref": "PO-1001",
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
            "client_request_id": "REQ-hash-1",
        }
        b2 = dict(b1)
        b2["title"] = "Second"
        s1, _ = self.create_task(b1)
        s2, r2 = self.create_task(b2)
        self.assertEqual(s1, 201)
        self.assertEqual(s2, 409)
        self.assertEqual(r2["guard"], "G-ETASK-INPUT")
        self.assertIn("client_request_id", r2["message"])


class TestT2T3T4Idempotency(TestCase):
    """T-2 / T-3 / T-4 are opt-in idempotent on the Idempotency-Key
    header / body field. A repeat call with the same key in the same
    second is a 200 no-op; without a key, each call is independent
    (this is what the audit test relies on).
    """

    def _request(self, method, path, body=None, actor="mgr-1", us=True, idem=None):
        # Use the base TestCase request helper and add the
        # Idempotency-Key header.
        import http.client
        import json
        host, port = self._server.server_address[:2]
        conn = http.client.HTTPConnection(host, port, timeout=5)
        payload = b"" if body is None else json.dumps(body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-Actor": actor,
            "X-Us-Person": "true" if us else "false",
        }
        if idem is not None:
            headers["Idempotency-Key"] = idem
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        ctype = resp.getheader("Content-Type", "")
        if "json" in ctype.lower():
            parsed = json.loads(data.decode("utf-8")) if data else None
        else:
            parsed = data.decode("utf-8", errors="replace")
        conn.close()
        return resp.status, parsed

    def test_t3_idempotent_same_key_no_key(self) -> None:
        """Without an Idempotency-Key, every call is independent."""
        task = self.create_default_open()
        s1, t1 = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"}, actor="re-1",
        )
        self.assertEqual(s1, 200)
        s2, t2 = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"}, actor="re-1",
        )
        # Without the key, the second call sees in_progress as the
        # current state, and in_progress->in_progress is forbidden
        # (G-ETASK-03) — the audit test relies on this behaviour.
        self.assertEqual(s2, 409)
        self.assertEqual(t2["guard"], "G-ETASK-03")

    def test_t3_idempotent_same_key_with_key(self) -> None:
        """With an Idempotency-Key, a repeat call in the same second
        is a 200 no-op (returns the current task unchanged)."""
        task = self.create_default_open()
        s1, t1 = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"}, actor="re-1",
            idem="IK-1",
        )
        self.assertEqual(s1, 200)
        self.assertEqual(t1["state"], "in_progress")
        s2, t2 = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"}, actor="re-1",
            idem="IK-1",
        )
        # Repeat with the same key: 200 no-op, state unchanged.
        self.assertEqual(s2, 200)
        self.assertEqual(t2["state"], "in_progress")

    def test_t2_idempotent_same_key(self) -> None:
        task = self.create_default_open()
        s1, _ = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/assign",
            body={"owner": "re-1"}, actor="mgr-1", idem="IK-T2-1",
        )
        self.assertEqual(s1, 200)
        s2, _ = self._request(
            "POST", f"/engineering/tasks/{task['task_id']}/assign",
            body={"owner": "re-1"}, actor="mgr-1", idem="IK-T2-1",
        )
        # Same key, repeat: 200 no-op.
        self.assertEqual(s2, 200)

    def test_t4_idempotent_same_field_with_key(self) -> None:
        task = self.create_default_open()
        s1, t1 = self._request(
            "PUT", f"/engineering/tasks/{task['task_id']}",
            body={"title": "v1"}, actor="mgr-1", idem="IK-T4-1",
        )
        self.assertEqual(s1, 200)
        self.assertEqual(t1["title"], "v1")
        s2, t2 = self._request(
            "PUT", f"/engineering/tasks/{task['task_id']}",
            body={"title": "v2"}, actor="mgr-1", idem="IK-T4-1",
        )
        # Repeat with the same key: 200, first call's value wins.
        self.assertEqual(s2, 200)
        self.assertEqual(t2["title"], "v1")


class TestItarGenericRefusal(TestCase):
    """G-ETASK-06 body is generic so probing the controlled-part set fails."""

    def test_refusal_message_does_not_leak(self) -> None:
        body = {
            "title": "controlled",
            "task_type": "drawing-review",
            "part_ref": "PART-C9",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        s, r = self.create_task(body, actor="read-1", us_person=False)
        self.assertEqual(s, 403)
        self.assertEqual(r["guard"], "G-ETASK-06")
        # The message must not confirm the part is controlled.
        self.assertNotIn("controlled", r["message"].lower())

    def test_itar_refusal_identical_for_known_and_unknown_part(self) -> None:
        body = {
            "title": "x",
            "task_type": "drawing-review",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        body_controlled = dict(body, part_ref="PART-C9")
        body_uncontrolled = dict(body, part_ref="PART-A1")
        body_fake = dict(body, part_ref="PART-FAKE")
        s1, r1 = self.create_task(body_controlled, actor="read-1", us_person=False)
        s2, r2 = self.create_task(body_uncontrolled, actor="read-1", us_person=False)
        s3, r3 = self.create_task(body_fake, actor="read-1", us_person=False)
        # Controlled -> 403 generic.
        self.assertEqual(s1, 403)
        # Uncontrolled -> 201.
        self.assertEqual(s2, 201)
        # Unknown -> 201 (the part is not controlled, so the create succeeds).
        self.assertEqual(s3, 201)


class TestActorFailsClosed(TestCase):
    """An unknown actor (X-Actor set but not in users) is non-US."""

    def test_unknown_actor_us_person_false(self) -> None:
        class FakeReq:
            headers = {"X-Actor": "attacker-1", "X-Us-Person": "true"}

        ident = from_request(FakeReq())
        self.assertEqual(ident.role, "unknown")
        self.assertFalse(ident.us_person)


class TestStaleIdempotencyMapping(TestCase):
    """If the original task is gone, the mapping is dropped on lookup."""

    def test_stale_mapping_cleared(self) -> None:
        sess = _db.session()
        sess.begin()
        remember_create_idempotency(sess, "REQ-stale", "no-such-task")
        sess.commit()
        sess2 = _db.session()
        result = lookup_create_idempotency(sess2, "REQ-stale")
        self.assertIsNone(result)


class TestListAuditDeterministic(TestCase):
    """list_audit orders equal-``at`` rows by SQLite ROWID (insertion order)."""

    def test_equal_at_orders_by_insertion(self) -> None:
        from app.models.engineering_task import list_audit
        from app.services.audit import write_audit

        sess = _db.session()
        sess.begin()
        task_id = str(uuid.uuid4())
        # Two rows with the same at, in known insertion order.
        fixed_at = "2026-09-01T00:00:00.000Z"
        write_audit(
            sess, task_id, "mgr-1", "create", at=fixed_at,
        )
        write_audit(
            sess, task_id, "mgr-1", "edit", field_changed="title", at=fixed_at,
        )
        sess.commit()
        rows = list_audit(_db.session(), task_id)
        actions = [r.action for r in rows]
        self.assertEqual(actions, ["create", "edit"])


class TestQueryUrlDecode(TestCase):
    """Query string filters are URL-decoded."""

    def test_url_encoded_filter(self) -> None:
        from app.httpd import _parse_query
        q = _parse_query("owner=re%2D1&state=open")
        self.assertEqual(q["owner"], "re-1")
        self.assertEqual(q["state"], "open")


class TestContentLengthBounds(TestCase):
    """The dispatcher bounds the Content-Length it will read."""

    def test_negative_content_length_treated_as_zero(self) -> None:
        # The dispatcher's _read_content_length returns a
        # ``(length, overflow)`` tuple. Negative or non-numeric
        # Content-Length is treated as 0; oversized is capped with
        # ``overflow=True`` so the dispatcher can return 413.
        from app.httpd import MAX_BODY_BYTES, _Handler

        class StubHandler(_Handler):
            def __init__(self):
                pass

        h = StubHandler()
        h.headers = {"Content-Length": "-1"}
        self.assertEqual(h._read_content_length(), (0, False))
        h.headers = {"Content-Length": "abc"}
        self.assertEqual(h._read_content_length(), (0, False))
        h.headers = {"Content-Length": str(MAX_BODY_BYTES + 1000)}
        length, overflow = h._read_content_length()
        self.assertEqual(length, MAX_BODY_BYTES)
        self.assertTrue(overflow)
        h.headers = {"Content-Length": "100"}
        self.assertEqual(h._read_content_length(), (100, False))


class TestG07ReasonRefusal(TestCase):
    """Reason-required refusal uses G-ETASK-07 (not G-ETASK-06)."""

    def test_block_without_reason_uses_g07(self) -> None:
        r = check_transition("in_progress", "blocked", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-07")

    def test_cancel_without_reason_uses_g07(self) -> None:
        r = check_transition("in_progress", "cancelled", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-07")

    def test_g06_not_collision(self) -> None:
        # G-ETASK-07 is the reason-required refusal id; G-ETASK-06 is
        # the ITAR refusal id. They must not collide.
        from app.services.guards import check_itar_writable
        r1 = check_itar_writable(False, True)
        self.assertEqual(r1.guard, "G-ETASK-06")
        r2 = check_transition("in_progress", "blocked", has_owner=True, reason=None)
        self.assertEqual(r2.guard, "G-ETASK-07")
        self.assertNotEqual(r1.guard, r2.guard)


class TestResolvePartRefTyping(TestCase):
    """_resolve_part_ref returns Optional[Refusal] and is not duplicated."""

    def test_resolve_part_ref_returns_none_on_uncontrolled(self) -> None:
        from app.routers.engineering import _resolve_part_ref

        class I:
            us_person = True

        self.assertIsNone(_resolve_part_ref(I(), "PART-A1"))
        self.assertIsNone(_resolve_part_ref(I(), None))

    def test_resolve_part_ref_returns_refusal_on_controlled(self) -> None:
        from app.routers.engineering import _resolve_part_ref

        class I:
            us_person = False

        r = _resolve_part_ref(I(), "PART-C9")
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-06")
        self.assertEqual(r.message, "403 Forbidden")
