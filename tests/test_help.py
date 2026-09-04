"""AC-HELP-01 — every expected refusal surfaces its remediation link (HT-ETASK-03/04/05)."""
from __future__ import annotations

from tests.conftest import TestCase


class TestHelp(TestCase):
    """AC-HELP-01: every refusal names its fix and links its help topic."""

    def test_ac_help_01_anchor_refusal(self) -> None:
        """G-ETASK-01 refusal carries HT-ETASK-03."""
        body = {
            "title": "Floating",
            "task_type": "drawing-review",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        s, r = self.create_task(body)
        self.assertRefusal(s, r, "G-ETASK-01")
        self.assertEqual(r["help_topic"], "HT-ETASK-03")

    def test_ac_help_01_due_date_refusal(self) -> None:
        """G-ETASK-02 refusal carries HT-ETASK-04."""
        body = {
            "title": "Floating",
            "task_type": "drawing-review",
            "part_ref": "PART-A1",
            "source": "manual",
        }
        s, r = self.create_task(body)
        self.assertRefusal(s, r, "G-ETASK-02")
        self.assertEqual(r["help_topic"], "HT-ETASK-04")

    def test_ac_help_04_blocked_complete_refusal(self) -> None:
        """G-ETASK-04 refusal carries HT-ETASK-05 (the recovery topic)."""
        task = self.create_default_open()
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        self.post(f"/engineering/tasks/{task['task_id']}/transition",
                  body={"to_state": "blocked", "reason": "stuck"}, actor="re-1")
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "done"}, actor="re-1")
        self.assertRefusal(s, r, "G-ETASK-04")
        self.assertEqual(r["help_topic"], "HT-ETASK-05")

    def test_ac_help_05_no_owner_refusal(self) -> None:
        """G-ETASK-05 refusal carries HT-ETASK-05."""
        task = self.create_default_open(owner=None)
        s, r = self.post(f"/engineering/tasks/{task['task_id']}/transition",
                         body={"to_state": "in_progress"}, actor="re-1")
        self.assertRefusal(s, r, "G-ETASK-05")
        self.assertEqual(r["help_topic"], "HT-ETASK-05")

    def test_help_topics_on_detail_page(self) -> None:
        """The S-1 detail page surfaces the help topic ids (HT-ETASK-01/02/06)."""
        task = self.create_default_open()
        s, body = self.get(f"/engineering/tasks/{task['task_id']}/detail")
        self.assertEqual(s, 200)
        self.assertIn("HT-ETASK-01", body)
        self.assertIn("HT-ETASK-02", body)
        self.assertIn("HT-ETASK-06", body)
