"""Smoke tests for the S-1 / S-2 HTML screens."""
from __future__ import annotations

from tests.conftest import TestCase


class TestScreens(TestCase):
    """S-1 / S-2 render the right HTML."""

    def test_root_index(self) -> None:
        s, body = self.get("/")
        self.assertEqual(s, 200)
        self.assertIsInstance(body, str)
        self.assertIn("Task list", body)
        self.assertIn("New task", body)

    def test_s2_task_list(self) -> None:
        self.create_default_open()
        s, body = self.get("/engineering/tasks/list")
        self.assertEqual(s, 200)
        self.assertIsInstance(body, str)
        self.assertIn("Review drawing", body)
        # State badge with icon + label.
        self.assertIn("state-open", body)
        self.assertIn("class=\"dot\"", body)
        self.assertIn("class=\"lbl\"", body)

    def test_s1_task_detail(self) -> None:
        task = self.create_default_open()
        s, body = self.get(f"/engineering/tasks/{task['task_id']}/detail")
        self.assertEqual(s, 200)
        self.assertIsInstance(body, str)
        self.assertIn("Review drawing", body)
        # Lifecycle block offers only valid transitions.
        self.assertIn("Lifecycle", body)
        # Audit block present.
        self.assertIn("Audit trail", body)
        # Help topic ids.
        self.assertIn("HT-ETASK-01", body)

    def test_s1_redacted_for_non_us(self) -> None:
        task_body = {
            "title": "Controlled",
            "task_type": "drawing-review",
            "part_ref": "PART-C9",
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
        }
        s, t = self.create_task(task_body, actor="mgr-1")
        self.assertEqual(s, 201, msg=t)
        s, body = self.get(
            f"/engineering/tasks/{t['task_id']}/detail",
            actor="read-1", us_person=False,
        )
        self.assertEqual(s, 200)
        self.assertIsInstance(body, str)
        # The detail page shows the redacted state; no title or part.
        self.assertNotIn("Controlled", body)
        self.assertNotIn("PART-C9", body)
