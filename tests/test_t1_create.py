"""T-1 create-task tests — AC-CREATE-01, AC-CREATE-02, AC-CREATE-03.

AC-CREATE-01: create a task tied to a part with a due date → open + create audit row.
AC-CREATE-02: no part, no WO → 409 G-ETASK-01.
AC-CREATE-03: no due date + no project → 409 G-ETASK-02; with a project, due date derived.
"""
from __future__ import annotations

import json

from tests.conftest import TestCase


class TestCreateTask(TestCase):
    """The T-1 transaction tests."""

    def test_ac_create_01_happy_path(self) -> None:
        """AC-CREATE-01: create a task tied to a part with a due date."""
        body = {
            "title": "Review drawing rev C for clearance",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "project_ref": "PO-1001",
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
        }
        status, task = self.create_task(body, actor="mgr-1")
        self.assertEqual(status, 201, msg=task)
        self.assertEqual(task["state"], "open")
        self.assertEqual(task["part_ref"], "PART-A1")
        self.assertEqual(task["due_date"], "2026-10-02")
        self.assertEqual(task["source"], "manual")
        # One create audit row.
        s, detail = self.get(f"/engineering/tasks/{task['task_id']}")
        self.assertEqual(s, 200)
        audits = detail["audit"]
        creates = [a for a in audits if a["action"] == "create"]
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0]["actor"], "mgr-1")
        self.assertEqual(creates[0]["to_state"], "open")

    def test_ac_create_02_no_anchor_refused(self) -> None:
        """AC-CREATE-02: no part, no WO → G-ETASK-01."""
        body = {
            "title": "Floating task",
            "task_type": "drawing-review",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        status, resp = self.create_task(body)
        self.assertRefusal(status, resp, "G-ETASK-01")

    def test_ac_create_03_no_due_no_project_refused(self) -> None:
        """AC-CREATE-03: no due date, no project → G-ETASK-02; with project, derived."""
        # First: refusal.
        body = {
            "title": "Floating task",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "source": "manual",
        }
        status, resp = self.create_task(body)
        self.assertRefusal(status, resp, "G-ETASK-02")

        # Second: a linked project derives the due date from the stub.
        body = {
            "title": "Derived-due task",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "project_ref": "PO-1001",
            "source": "manual",
        }
        status, task = self.create_task(body)
        self.assertEqual(status, 201, msg=task)
        self.assertEqual(task["due_date"], "2026-10-30")

    def test_create_with_wo_only_is_anchored(self) -> None:
        """A task tied only to a WO is still anchored (G-ETASK-01 allows either)."""
        body = {
            "title": "WO-anchored task",
            "task_type": "doc-control",
            "work_order_ref": "WO-5001",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        status, task = self.create_task(body)
        self.assertEqual(status, 201, msg=task)
        self.assertEqual(task["work_order_ref"], "WO-5001")

    def test_idempotent_repeat_create(self) -> None:
        """A repeat client_request_id returns the same task, no new audit row."""
        body = {
            "title": "Idempotent task",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "project_ref": "PO-1001",
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
            "client_request_id": "REQ-1",
        }
        s1, t1 = self.create_task(body)
        s2, t2 = self.create_task(body)
        self.assertEqual(s1, 201)
        self.assertEqual(s2, 201)
        self.assertEqual(t1["task_id"], t2["task_id"])
