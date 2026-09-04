"""T-3 transition-task tests — AC-TRANS-01..06.

AC-TRANS-01: open→in_progress→done; completed_at set; audit each step.
AC-TRANS-02: in_progress→blocked(reason)→in_progress; blocked_reason recorded then cleared.
AC-TRANS-03: forbidden transition refused (G-ETASK-03).
AC-TRANS-04: complete from blocked refused (G-ETASK-04).
AC-TRANS-05: start/complete with no owner refused (G-ETASK-05).
AC-TRANS-06: block/cancel with no reason refused.
"""
from __future__ import annotations

from tests.conftest import TestCase


class TestTransitionTask(TestCase):
    """The T-3 transaction tests."""

    def test_ac_trans_01_open_to_done(self) -> None:
        """AC-TRANS-01: open → in_progress → done, completed_at set."""
        task = self.create_default_open()
        s, t = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"},
            actor="re-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["state"], "in_progress")
        s, t = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "done"},
            actor="re-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["state"], "done")
        self.assertIsNotNone(t["completed_at"])
        # Audit trail has both transitions.
        s, detail = self.get(f"/engineering/tasks/{task['task_id']}")
        trans = [a for a in detail["audit"] if a["action"] == "transition"]
        self.assertEqual(len(trans), 2)
        self.assertEqual(trans[0]["from_state"], "open")
        self.assertEqual(trans[0]["to_state"], "in_progress")
        self.assertEqual(trans[1]["from_state"], "in_progress")
        self.assertEqual(trans[1]["to_state"], "done")

    def test_ac_trans_02_block_and_unblock(self) -> None:
        """AC-TRANS-02: in_progress → blocked (reason) → in_progress; reasons clear."""
        task = self.create_default_open()
        # Start.
        self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"},
            actor="re-1",
        )
        # Block with a reason.
        s, t = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "blocked", "reason": "missing spec"},
            actor="re-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["state"], "blocked")
        self.assertEqual(t["blocked_reason"], "missing spec")
        # Unblock.
        s, t = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"},
            actor="re-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["state"], "in_progress")
        self.assertIsNone(t["blocked_reason"])

    def test_ac_trans_03_forbidden_transition(self) -> None:
        """AC-TRANS-03: done→in_progress is forbidden (G-ETASK-03)."""
        task = self.create_default_open()
        # Walk to done.
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "done"}, actor="re-1")
        # Try to reopen.
        s, r = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"},
            actor="re-1",
        )
        self.assertRefusal(s, r, "G-ETASK-03")

    def test_ac_trans_04_complete_from_blocked_refused(self) -> None:
        """AC-TRANS-04: complete from blocked refused (G-ETASK-04)."""
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "blocked", "reason": "stuck"}, actor="re-1")
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "done"}, actor="re-1")
        self.assertRefusal(s, r, "G-ETASK-04")

    def test_ac_trans_05_start_without_owner_refused(self) -> None:
        """AC-TRANS-05: start with no owner refused (G-ETASK-05)."""
        task = self.create_default_open(owner=None)
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "in_progress"}, actor="re-1")
        self.assertRefusal(s, r, "G-ETASK-05")

    def test_ac_trans_05_complete_without_owner_refused(self) -> None:
        """AC-TRANS-05: complete with no owner refused (G-ETASK-05)."""
        task = self.create_default_open(owner=None)
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "done"}, actor="re-1")
        self.assertRefusal(s, r, "G-ETASK-05")

    def test_ac_trans_06_block_without_reason_refused(self) -> None:
        """AC-TRANS-06: block without a reason refused."""
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "blocked"}, actor="re-1")
        self.assertEqual(s, 409, msg=r)
        self.assertIn("reason", r["message"].lower())

    def test_ac_trans_06_cancel_without_reason_refused(self) -> None:
        """AC-TRANS-06: cancel without a reason refused."""
        task = self.create_default_open()
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "cancelled"}, actor="mgr-1")
        self.assertEqual(s, 409, msg=r)
        self.assertIn("reason", r["message"].lower())
