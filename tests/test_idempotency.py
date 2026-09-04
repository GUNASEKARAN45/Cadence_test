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
        k = t2_key("T-1", "re-1")
        self.assertIn("T-1", k)
        self.assertIn("re-1", k)
        # Same second → same key.
        self.assertEqual(k, t2_key("T-1", "re-1"))

    def test_t3_key(self) -> None:
        k = t3_key("T-1", "done")
        self.assertIn("done", k)

    def test_t4_key(self) -> None:
        k = t4_key("T-1", "title")
        self.assertIn("title", k)

    def test_current_second_format(self) -> None:
        s = current_second()
        # YYYY-MM-DDTHH:MM:SS
        self.assertEqual(len(s), 19)
