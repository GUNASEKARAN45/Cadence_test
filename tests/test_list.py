"""AC-LIST-01 — the indexed owner+state filter returns the right set."""
from __future__ import annotations

from tests.conftest import TestCase


class TestList(TestCase):
    """AC-LIST-01: filter by owner+state uses the index."""

    def test_ac_list_01_owner_state(self) -> None:
        # Three tasks: re-1 in_progress, re-1 open, mgr-1 in_progress.
        t1 = self.create_default_open()  # re-1, open
        t2 = self.create_default_open()  # re-1, open (second)
        self.post(f"/engineering/tasks/{t1['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="re-1")
        # A different owner
        t3 = self.create_default_open(owner="mgr-1")
        self.post(f"/engineering/tasks/{t3['task_id']}/transition",
                  body={"to_state": "in_progress"}, actor="mgr-1")

        s, body = self.get("/engineering/tasks?owner=re-1&state=in_progress")
        self.assertEqual(s, 200)
        ids = [t["task_id"] for t in body["tasks"]]
        self.assertEqual(ids, [t1["task_id"]])

        s, body = self.get("/engineering/tasks?owner=re-1&state=open")
        ids = [t["task_id"] for t in body["tasks"]]
        self.assertEqual(set(ids), {t2["task_id"]})

        s, body = self.get("/engineering/tasks?state=in_progress")
        ids = {t["task_id"] for t in body["tasks"]}
        self.assertEqual(ids, {t1["task_id"], t3["task_id"]})
