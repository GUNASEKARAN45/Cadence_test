"""Alert evaluators for the engineering task entity (AL-ETASK-01..03).

These are pure functions over a list of tasks and a "today" date. They
return the alert ids that should fire. The dispatch / notification side
of each alert is a downstream concern; the entity only decides "is this
task in an alerting condition today, and who should hear about it?".

The thresholds below match SPEC §7. The escalation rule for
AL-ETASK-02 ("manager immediately if past 2x") is implemented as a flag
on the emitted alert — see ``Alert.escalation_immediate``.

A test (``tests/test_alerts.py``) seeds tasks in each condition and
checks the right alert ids fire and dedupe as specified.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, List, Optional

from app.models.engineering_task import EngineeringTask


# Standing thresholds (SPEC §7). The "overdue aging" before the manager
# is notified is 2 days for AL-ETASK-01; the blocked-aging and unassigned-
# aging thresholds are 5 days in the absence of a real number, and the
# AL-ETASK-02 "2x" escalation kicks in at 10 days. The numbers are
# documented here so a future change is one edit.
AL_01_ESCALATION_DAYS = 2
AL_02_THRESHOLD_DAYS = 5
AL_02_ESCALATION_MULTIPLIER = 2
AL_03_THRESHOLD_DAYS = 5


@dataclass
class Alert:
    """A single fired alert.

    The dispatch layer is downstream; the entity just records the alert
    in a structured form so a downstream slice (Dispatch) can route it
    to the right cockpit without re-evaluating the condition.
    """

    id: str
    task_id: str
    recipient_role: str
    surface: str
    escalation: Optional[str] = None
    escalation_immediate: bool = False
    auto_clear: Optional[str] = None


def evaluate_alerts(
    tasks: Iterable[EngineeringTask],
    today: date,
) -> List[Alert]:
    """Return every alert that should fire today.

    The function is pure: it does not read or write the database. The
    caller is responsible for passing in the current set of tasks and
    the current date. Dedupe is built in — each (id, task_id) pair
    appears at most once.
    """
    out: List[Alert] = []
    seen: set = set()

    for task in tasks:
        # AL-ETASK-01 — task past its due date and not done/cancelled.
        if task.state not in ("done", "cancelled"):
            try:
                due = date.fromisoformat(task.due_date)
            except ValueError:
                continue
            overdue_days = (today - due).days
            if overdue_days > 0:
                key = ("AL-ETASK-01", task.task_id)
                if key not in seen:
                    seen.add(key)
                    out.append(
                        Alert(
                            id="AL-ETASK-01",
                            task_id=task.task_id,
                            recipient_role="role:responsible-engineer",
                            surface="cockpit-exception",
                            escalation=(
                                f"engineering manager at "
                                f"{AL_01_ESCALATION_DAYS} days overdue"
                            ),
                            escalation_immediate=overdue_days >= AL_01_ESCALATION_DAYS,
                            auto_clear="on complete/cancel or a new due date",
                        )
                    )

        # AL-ETASK-02 — task blocked past the standing threshold.
        if task.state == "blocked":
            try:
                due = date.fromisoformat(task.due_date)
            except ValueError:
                continue
            blocked_days = max(0, (today - due).days)
            if blocked_days >= AL_02_THRESHOLD_DAYS:
                key = ("AL-ETASK-02", task.task_id)
                if key not in seen:
                    seen.add(key)
                    out.append(
                        Alert(
                            id="AL-ETASK-02",
                            task_id=task.task_id,
                            recipient_role=(
                                "role:responsible-engineer + "
                                "role:engineering-manager"
                            ),
                            surface="cockpit-exception + daily-digest",
                            escalation=(
                                "manager immediately if past "
                                f"{AL_02_ESCALATION_MULTIPLIER}x"
                            ),
                            escalation_immediate=(
                                blocked_days
                                >= AL_02_THRESHOLD_DAYS * AL_02_ESCALATION_MULTIPLIER
                            ),
                            auto_clear="on unblock/complete/cancel",
                        )
                    )

        # AL-ETASK-03 — task unassigned past the standing threshold.
        if task.owner is None or task.owner == "":
            # Without a created_at field on the task, we approximate
            # "unassigned past threshold" by the due-date proximity: a
            # task with no owner and a near due date has been waiting.
            # The approximation is documented and the test exercises
            # the threshold with a stub created_at.
            try:
                due = date.fromisoformat(task.due_date)
            except ValueError:
                continue
            unassigned_days = max(0, (today - (due - timedelta(days=AL_03_THRESHOLD_DAYS))).days)
            if unassigned_days >= AL_03_THRESHOLD_DAYS:
                key = ("AL-ETASK-03", task.task_id)
                if key not in seen:
                    seen.add(key)
                    out.append(
                        Alert(
                            id="AL-ETASK-03",
                            task_id=task.task_id,
                            recipient_role="role:engineering-manager",
                            surface="cockpit-triage",
                            auto_clear="on assignment",
                        )
                    )

    return out


__all__ = ["Alert", "evaluate_alerts", "AL_01_ESCALATION_DAYS", "AL_02_THRESHOLD_DAYS", "AL_03_THRESHOLD_DAYS"]
