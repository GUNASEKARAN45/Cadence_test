"""T-2 assign-task tests — AC-ASSIGN-01.

AC-ASSIGN-01: assign owner → owner set + assign audit row.
"""
from __future__ import annotations

from tests.conftest import TestCase


class TestAssignTask(TestCase):
    """The T-2 transaction tests."""

    def test_ac_assign_01(self) -> None:
        """AC-ASSIGN-01: assign an owner to an open task."""
        task = self.create_default_open(owner=None)
        s, t = self.post(
            f"/engineering/tasks/{task['task_id']}/assign",
            body={"owner": "re-1"},
            actor="mgr-1",
        )
        self.assertEqual(s, 200, msg=t)
        self.assertEqual(t["owner"], "re-1")
        s, detail = self.get(f"/engineering/tasks/{task['task_id']}")
        assigns = [a for a in detail["audit"] if a["action"] == "assign"]
        self.assertEqual(len(assigns), 1)
        self.assertEqual(assigns[0]["actor"], "mgr-1")
        self.assertEqual(assigns[0]["new_value"], "re-1")
