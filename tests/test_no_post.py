"""AC-NOPOST-01 — no task transaction writes a ledger row."""
from __future__ import annotations

from tests.conftest import TestCase


class TestNoPost(TestCase):
    """AC-NOPOST-01: ledger_rows == 0 after every transaction."""

    def _ledger_count(self) -> int:
        row = self.engine.execute(
            "SELECT COUNT(*) AS c FROM engineering_task_ledger"
        ).fetchone()
        return row["c"]

    def test_no_post_after_create(self) -> None:
        self.create_default_open()
        self.assertEqual(self._ledger_count(), 0)

    def test_no_post_after_full_lifecycle(self) -> None:
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "blocked", "reason": "spec"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.put(f"/engineering/tasks/{task['task_id']}",
                 body={"description": "refreshed"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "done"}, actor="re-1")
        self.assertEqual(self._ledger_count(), 0)
