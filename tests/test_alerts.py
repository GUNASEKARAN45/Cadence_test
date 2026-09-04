"""AL-ETASK-01..03 — the alert evaluators fire on the right conditions."""
from __future__ import annotations

from datetime import date

from app.models.engineering_task import EngineeringTask
from app.services.alerts import (
    AL_01_ESCALATION_DAYS,
    AL_02_THRESHOLD_DAYS,
    AL_03_THRESHOLD_DAYS,
    evaluate_alerts,
)
from tests.conftest import TestCase


def _task(**overrides) -> EngineeringTask:
    base = dict(
        task_id="T-X",
        title="t",
        description=None,
        task_type="drawing-review",
        part_ref="PART-A1",
        work_order_ref=None,
        project_ref=None,
        owner="re-1",
        state="open",
        due_date="2026-10-02",
        capacity_estimate=None,
        source="manual",
        proposal_ref=None,
        blocked_reason=None,
        cancelled_reason=None,
        created_at="2026-09-01T00:00:00Z",
        created_by="mgr-1",
        updated_at="2026-09-01T00:00:00Z",
        completed_at=None,
    )
    base.update(overrides)
    return EngineeringTask(**base)


class TestAlerts(TestCase):
    """AL-ETASK-01..03: alert evaluation."""

    def test_al_01_overdue_fires(self) -> None:
        today = date(2026, 10, 10)  # 8 days overdue
        task = _task(state="open", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        ids = [a.id for a in alerts]
        self.assertIn("AL-ETASK-01", ids)
        overdue = next(a for a in alerts if a.id == "AL-ETASK-01")
        # 8 days overdue >= 2 day escalation threshold.
        self.assertTrue(overdue.escalation_immediate)

    def test_al_01_overdue_below_escalation(self) -> None:
        today = date(2026, 10, 3)  # 1 day overdue
        task = _task(state="open", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        overdue = next(a for a in alerts if a.id == "AL-ETASK-01")
        self.assertFalse(overdue.escalation_immediate)

    def test_al_01_overdue_skipped_for_done(self) -> None:
        """A done task does not raise an overdue alert."""
        today = date(2026, 10, 10)
        task = _task(state="done", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        self.assertEqual([a.id for a in alerts], [])

    def test_al_02_blocked_fires(self) -> None:
        today = date(2026, 10, 10)
        task = _task(state="blocked", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        ids = [a.id for a in alerts]
        self.assertIn("AL-ETASK-02", ids)

    def test_al_02_blocked_escalation_immediate_past_2x(self) -> None:
        today = date(2026, 10, 20)  # 18 days blocked → >= 2x5 = 10
        task = _task(state="blocked", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        blocked = next(a for a in alerts if a.id == "AL-ETASK-02")
        self.assertTrue(blocked.escalation_immediate)

    def test_al_02_blocked_below_threshold_quiet(self) -> None:
        today = date(2026, 10, 3)
        task = _task(state="blocked", due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        ids = [a.id for a in alerts]
        self.assertNotIn("AL-ETASK-02", ids)

    def test_al_03_unassigned_fires(self) -> None:
        today = date(2026, 10, 10)
        task = _task(owner=None, due_date="2026-10-02")
        alerts = evaluate_alerts([task], today)
        ids = [a.id for a in alerts]
        self.assertIn("AL-ETASK-03", ids)
        unassigned = next(a for a in alerts if a.id == "AL-ETASK-03")
        self.assertEqual(unassigned.recipient_role, "role:engineering-manager")

    def test_thresholds_documented(self) -> None:
        """The thresholds match SPEC §7 (1d / 2x)."""
        self.assertEqual(AL_01_ESCALATION_DAYS, 2)
        self.assertEqual(AL_02_THRESHOLD_DAYS, 5)
        self.assertEqual(AL_03_THRESHOLD_DAYS, 5)
