"""T-4 edit-task tests — AC-EDIT-01, AC-EDIT-02.

AC-EDIT-01: edits write field-level audit rows.
AC-EDIT-02: terminal task edit refused.
"""
from __future__ import annotations

from tests.conftest import TestCase


class TestEditTask(TestCase):
    """The T-4 transaction tests."""

    def test_ac_edit_01_field_level_audit(self) -> None:
        """AC-EDIT-01: editing the title and due date writes two audit rows."""
        task = self.create_default_open()
        s, t = self.put(
            f"/engineering/tasks/{task['task_id']}",
            body={"title": "Revised title", "due_date": "2026-11-15"},
            actor="re-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["title"], "Revised title")
        self.assertEqual(t["due_date"], "2026-11-15")
        s, detail = self.get(f"/engineering/tasks/{task['task_id']}")
        edits = [a for a in detail["audit"] if a["action"] == "edit"]
        self.assertEqual(len(edits), 2)
        fields = {a["field_changed"] for a in edits}
        self.assertEqual(fields, {"title", "due_date"})

    def test_ac_edit_02_terminal_done_refused(self) -> None:
        """AC-EDIT-02: editing a done task is refused."""
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "done"}, actor="re-1")
        s, r = self.put(
            f"/engineering/tasks/{task['task_id']}",
            body={"title": "Should fail"},
            actor="re-1",
        )
        self.assertEqual(s, 409, msg=r)
        self.assertEqual(r["guard"], "G-ETASK-TERMINAL")

    def test_ac_edit_02_terminal_cancelled_refused(self) -> None:
        """AC-EDIT-02: editing a cancelled task is refused."""
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "cancelled", "reason": "duplicate"},
                  actor="mgr-1")
        s, r = self.put(
            f"/engineering/tasks/{task['task_id']}",
            body={"title": "Should fail"},
            actor="re-1",
        )
        self.assertEqual(s, 409, msg=r)
        self.assertEqual(r["guard"], "G-ETASK-TERMINAL")

    def test_edit_clearing_due_date_refused(self) -> None:
        """Clearing the due date on edit fires G-ETASK-02 again."""
        task = self.create_default_open()
        s, r = self.put(
            f"/engineering/tasks/{task['task_id']}",
            body={"due_date": ""},
            actor="re-1",
        )
        self.assertRefusal(s, r, "G-ETASK-02")
