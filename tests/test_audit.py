"""AC-AUDIT-01 — audit reconstructs the full state history; append-only."""
from __future__ import annotations

from tests.conftest import TestCase


class TestAudit(TestCase):
    """AC-AUDIT-01: append-only audit trail reconstructs the history."""

    def test_ac_audit_01_full_history(self) -> None:
        """Walk a task through the full lifecycle and reconstruct from audit."""
        task = self.create_default_open()
        # assign (no-op, already owned by re-1 in seed; still write a row)
        # open -> in_progress
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        # in_progress -> blocked
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "blocked", "reason": "spec"}, actor="re-1")
        # blocked -> in_progress
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        # in_progress -> done
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "done"}, actor="re-1")
        # one edit
        self.put(f"/engineering/tasks/{task['task_id']}",
                 body={"title": "should fail"}, actor="re-1")  # terminal, refused

        s, body = self.get(f"/engineering/tasks/{task['task_id']}")
        self.assertEqual(s, 200)
        audit = body["audit"]
        actions = [a["action"] for a in audit]
        # create + 4 transitions
        self.assertEqual(actions, [
            "create",
            "transition",  # open->in_progress
            "transition",  # in_progress->blocked
            "transition",  # blocked->in_progress
            "transition",  # in_progress->done
        ])
        # Each transition row carries from/to and (where relevant) reason.
        blocked_row = audit[2]
        self.assertEqual(blocked_row["from_state"], "in_progress")
        self.assertEqual(blocked_row["to_state"], "blocked")
        self.assertEqual(blocked_row["reason"], "spec")
        unblock_row = audit[3]
        self.assertEqual(unblock_row["from_state"], "blocked")
        self.assertEqual(unblock_row["to_state"], "in_progress")

    def test_audit_no_update(self) -> None:
        """Raw UPDATE on the audit table is rejected by the trigger."""
        import sqlite3
        task = self.create_default_open()
        # Attempt a raw UPDATE — must raise.
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            self.engine.execute(
                "UPDATE engineering_task_audit SET action = 'tampered' "
                "WHERE task_id = ?",
                (task["task_id"],),
            )
        self.assertIn("append-only", str(ctx.exception).lower())

    def test_audit_no_delete(self) -> None:
        """Raw DELETE on the audit table is rejected by the trigger."""
        import sqlite3
        task = self.create_default_open()
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            self.engine.execute(
                "DELETE FROM engineering_task_audit WHERE task_id = ?",
                (task["task_id"],),
            )
        self.assertIn("append-only", str(ctx.exception).lower())
