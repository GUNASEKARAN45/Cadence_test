"""Tests for the idempotency service (T-1..T-4 idempotency keys)."""
from __future__ import annotations

from app.services.idempotency import (
    current_second,
    t1_key,
    t2_key,
    t3_key,
    t4_key,
)
from tests.conftest import TestCase


class TestIdempotency(TestCase):
    """T-1..T-4 idempotency key composition."""

    def test_t1_key_is_client_request_id(self) -> None:
        self.assertEqual(t1_key("REQ-1"), "REQ-1")
        self.assertIsNone(t1_key(None))
        self.assertIsNone(t1_key(""))

    def test_t2_key(self) -> None:
        k = t2_key("T-1", "re-1", "IK-1")
        self.assertIn("T-1", k)
        self.assertIn("re-1", k)
        self.assertIn("IK-1", k)
        # Same key inputs in the same second → same key.
        self.assertEqual(k, t2_key("T-1", "re-1", "IK-1"))

    def test_t3_key(self) -> None:
        k = t3_key("T-1", "done", "IK-1")
        self.assertIn("done", k)
        self.assertIn("IK-1", k)
        # Same to_state + same client_key in the same second → same key.
        self.assertEqual(
            t3_key("T-1", "in_progress", "IK-1"),
            t3_key("T-1", "in_progress", "IK-1"),
        )
        # Different client_key → different key.
        self.assertNotEqual(
            t3_key("T-1", "in_progress", "IK-1"),
            t3_key("T-1", "in_progress", "IK-2"),
        )
        # Different to_state → different key.
        self.assertNotEqual(
            t3_key("T-1", "in_progress", "IK-1"),
            t3_key("T-1", "done", "IK-1"),
        )

    def test_t4_key(self) -> None:
        k = t4_key("T-1", "title", "IK-1")
        self.assertIn("title", k)
        self.assertIn("IK-1", k)

    def test_current_second_format(self) -> None:
        s = current_second()
        # YYYY-MM-DDTHH:MM:SS
        self.assertEqual(len(s), 19)
