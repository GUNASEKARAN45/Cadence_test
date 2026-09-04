"""Unit tests for the guards service (G-ETASK-01..06) and the state machine."""
from __future__ import annotations

from app.services.guards import (
    ALLOWED,
    NEEDS_OWNER,
    NEEDS_REASON,
    STATES,
    check_anchor,
    check_due_date,
    check_itar_writable,
    check_terminal_immutable,
    check_transition,
    is_redacted,
)
from app.services.state_machine import (
    can_transition,
    needs_owner,
    needs_reason,
    reasons_for,
)
from tests.conftest import TestCase


class TestGuards(TestCase):
    """Pure-function tests for the guards and state machine."""

    def test_g01_anchor_passes_when_anchored(self) -> None:
        self.assertIsNone(check_anchor("PART-A1", None))
        self.assertIsNone(check_anchor(None, "WO-1"))
        self.assertIsNone(check_anchor("PART-A1", "WO-1"))

    def test_g01_anchor_refuses_when_floating(self) -> None:
        refusal = check_anchor(None, None)
        self.assertIsNotNone(refusal)
        self.assertEqual(refusal.guard, "G-ETASK-01")

    def test_g02_due_date_required(self) -> None:
        self.assertIsNone(check_due_date("2026-10-02"))
        for bad in (None, ""):
            r = check_due_date(bad)
            self.assertIsNotNone(r)
            self.assertEqual(r.guard, "G-ETASK-02")

    def test_g03_forbidden_transition(self) -> None:
        # done -> in_progress is not in the table.
        r = check_transition("done", "in_progress", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-03")

    def test_g04_blocked_to_done(self) -> None:
        r = check_transition("blocked", "done", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-04")

    def test_g05_no_owner(self) -> None:
        r = check_transition("open", "in_progress", has_owner=False, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-05")
        r = check_transition("open", "done", has_owner=False, reason=None)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-05")

    def test_reason_required_for_block(self) -> None:
        r = check_transition("in_progress", "blocked", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertIn("reason", r.message.lower())

    def test_reason_required_for_cancel(self) -> None:
        r = check_transition("in_progress", "cancelled", has_owner=True, reason=None)
        self.assertIsNotNone(r)
        self.assertIn("reason", r.message.lower())

    def test_g06_itar_write_refused_for_non_us(self) -> None:
        r = check_itar_writable(actor_us_person=False, part_itar_controlled=True)
        self.assertIsNotNone(r)
        self.assertEqual(r.guard, "G-ETASK-06")
        self.assertEqual(r.http_status, 403)

    def test_g06_itar_write_allowed_for_us(self) -> None:
        self.assertIsNone(
            check_itar_writable(actor_us_person=True, part_itar_controlled=True)
        )
        self.assertIsNone(
            check_itar_writable(actor_us_person=False, part_itar_controlled=False)
        )

    def test_terminal_immutable(self) -> None:
        self.assertIsNotNone(check_terminal_immutable("done"))
        self.assertIsNotNone(check_terminal_immutable("cancelled"))
        self.assertIsNone(check_terminal_immutable("open"))
        self.assertIsNone(check_terminal_immutable("in_progress"))
        self.assertIsNone(check_terminal_immutable("blocked"))

    def test_redaction(self) -> None:
        self.assertTrue(is_redacted(False, True))
        self.assertFalse(is_redacted(True, True))
        self.assertFalse(is_redacted(False, False))

    def test_state_machine_table(self) -> None:
        # Every entry in NEEDS_OWNER and NEEDS_REASON must be in ALLOWED.
        self.assertTrue(NEEDS_OWNER.issubset(ALLOWED))
        self.assertTrue(NEEDS_REASON.issubset(ALLOWED))
        # States are the five named in SPEC §3.
        self.assertEqual(
            STATES, frozenset({"open", "in_progress", "blocked", "done", "cancelled"})
        )
        # can_transition is consistent with the table.
        self.assertTrue(can_transition("open", "in_progress"))
        self.assertTrue(can_transition("blocked", "in_progress"))
        self.assertFalse(can_transition("done", "in_progress"))
        self.assertFalse(can_transition("cancelled", "open"))

    def test_reasons_for(self) -> None:
        rs = reasons_for("open")
        # open can go to in_progress, done, cancelled.
        targets = {r[0] for r in rs}
        self.assertEqual(targets, {"in_progress", "done", "cancelled"})
        # Unblock is labelled differently from Start.
        rs = reasons_for("blocked")
        labels = dict(rs)
        self.assertEqual(labels.get("in_progress"), "Unblock")
        rs = reasons_for("open")
        labels = dict(rs)
        self.assertEqual(labels.get("in_progress"), "Start")
