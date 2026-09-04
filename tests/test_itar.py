"""AC-ITAR-01 — a task on a controlled part is redacted for a non-US-person
and refuses writes.

G-ETASK-06 fires on T-1, T-2, T-4 and all reads. The refusal HTTP status
is 403 (not 409, which is reserved for data-shape guards).
"""
from __future__ import annotations

from tests.conftest import TestCase


class TestItar(TestCase):
    """AC-ITAR-01: ITAR fail-closed on controlled parts."""

    def _create_controlled(self, actor: str = "mgr-1", us_person: bool = True) -> dict:
        body = {
            "title": "Controlled task",
            "task_type": "drawing-review",
            "part_ref": "PART-C9",
            "project_ref": None,
            "owner": "re-1",
            "due_date": "2026-10-02",
            "source": "manual",
        }
        s, t = self.create_task(body, actor=actor, us_person=us_person)
        self.assertEqual(s, 201, msg=t)
        return t

    def test_read_redacted(self) -> None:
        """A non-US-person sees a redacted shape (no title, no part)."""
        task = self._create_controlled()
        s, body = self.get(
            f"/engineering/tasks/{task['task_id']}",
            actor="read-1", us_person=False,
        )
        self.assertEqual(s, 200, msg=body)
        self.assertTrue(body["task"].get("redacted"))
        # Redacted shape omits descriptive / controlled fields.
        self.assertNotIn("title", body["task"])
        self.assertNotIn("part_ref", body["task"])
        self.assertNotIn("description", body["task"])
        # No audit trail for a redacted read.
        self.assertNotIn("audit", body)

    def test_list_redacted(self) -> None:
        """A non-US-person sees a redacted shape in the list too."""
        self._create_controlled()
        s, body = self.get(
            "/engineering/tasks?state=open",
            actor="read-1", us_person=False,
        )
        self.assertEqual(s, 200, msg=body)
        for t in body["tasks"]:
            self.assertTrue(t.get("redacted"))
            self.assertNotIn("title", t)
            self.assertNotIn("part_ref", t)

    def test_write_refused_t1(self) -> None:
        """Creating a controlled-part task as a non-US-person is refused."""
        body = {
            "title": "Controlled",
            "task_type": "drawing-review",
            "part_ref": "PART-C9",
            "source": "manual",
            "due_date": "2026-10-02",
        }
        s, r = self.create_task(body, actor="read-1", us_person=False)
        self.assertRefusal(s, r, "G-ETASK-06")

    def test_write_refused_t2(self) -> None:
        """Assigning a controlled-part task as a non-US-person is refused."""
        task = self._create_controlled()
        s, r = self.post(
            f"/engineering/tasks/{task['task_id']}/assign",
            body={"owner": "me-1"},
            actor="read-1", us_person=False,
        )
        self.assertRefusal(s, r, "G-ETASK-06")

    def test_write_refused_t4(self) -> None:
        """Editing a controlled-part task as a non-US-person is refused."""
        task = self._create_controlled()
        s, r = self.put(
            f"/engineering/tasks/{task['task_id']}",
            body={"title": "Should fail"},
            actor="read-1", us_person=False,
        )
        self.assertRefusal(s, r, "G-ETASK-06")

    def test_write_refused_t3(self) -> None:
        """Transitioning a controlled-part task as a non-US-person is refused."""
        task = self._create_controlled()
        s, r = self.post(
            f"/engineering/tasks/{task['task_id']}/transition",
            body={"to_state": "in_progress"},
            actor="read-1", us_person=False,
        )
        self.assertRefusal(s, r, "G-ETASK-06")
