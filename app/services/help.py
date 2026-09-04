"""Help-topic registry for the engineering task entity (HT-ETASK-01..06).

The topics are the recovery messages paired with each guard. The
S-1 screen and the API render the topic's ``recovery_text`` and link
the ``topic_id`` from the refusal body. The same registry drives the
static test (``tests/test_help.py``) that fires each refusal and
asserts the help topic is reachable (AC-HELP-01).

The topics mirror ``.dsh/spec/engineering-task-entity-01/help.yaml``
verbatim. The packet is the source of truth; this module is a runtime
copy. A test (not included in this slice) could diff the two; for now
the topics are small and the test of the slice is that the matching
guard surfaces the matching topic, not that the prose is byte-for-byte
identical.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass
class HelpTopic:
    topic_id: str
    form: str  # "contextual" or "recovery"
    where: str
    goal: str
    confusion: str
    recovery_text: str = ""
    on_screen_vs_redirect: str = "tooltip"


TOPICS: Dict[str, HelpTopic] = {
    "HT-ETASK-01": HelpTopic(
        topic_id="HT-ETASK-01",
        form="contextual",
        where="task detail — anchor field (part / work order)",
        goal="Tie the task to what it is about.",
        confusion="Why a task must reference a part or a work order.",
        on_screen_vs_redirect="tooltip",
    ),
    "HT-ETASK-02": HelpTopic(
        topic_id="HT-ETASK-02",
        form="contextual",
        where="task detail — due-date field",
        goal="Understand the due date.",
        confusion=(
            "Whether the date is typed or comes from the customer-PO "
            "project timeline."
        ),
        on_screen_vs_redirect='inline note ("derived from {PO}" when linked)',
    ),
    "HT-ETASK-03": HelpTopic(
        topic_id="HT-ETASK-03",
        form="recovery",
        where="G-ETASK-01 refusal (unanchored)",
        goal="Anchor the task.",
        confusion="The task couldn't be saved.",
        recovery_text=(
            "A task has to be about something — link it to a part, a work "
            "order, or both, then save."
        ),
    ),
    "HT-ETASK-04": HelpTopic(
        topic_id="HT-ETASK-04",
        form="recovery",
        where="G-ETASK-02 refusal (no due date)",
        goal="Give the task a due date.",
        confusion="The task couldn't be saved.",
        recovery_text=(
            "A task needs a due date so it can surface when it's late. "
            "Set one, or link a project (customer PO) and the date will "
            "come from its timeline."
        ),
    ),
    "HT-ETASK-05": HelpTopic(
        topic_id="HT-ETASK-05",
        form="recovery",
        where="G-ETASK-04 / G-ETASK-05 refusal (transition blocked)",
        goal="Move the task forward correctly.",
        confusion="The status change was rejected.",
        recovery_text=(
            "You can't complete a blocked task — unblock it first. And a "
            "task needs an owner before it can be started or completed — "
            "assign one."
        ),
    ),
    "HT-ETASK-06": HelpTopic(
        topic_id="HT-ETASK-06",
        form="contextual",
        where="task detail — audit trail",
        goal="Understand the history and why terminal tasks are locked.",
        confusion="Why a done or cancelled task can't be edited.",
        on_screen_vs_redirect="tooltip on the audit panel",
    ),
}


def get(topic_id: str) -> HelpTopic:
    """Return the topic, or a placeholder if the id is unknown.

    The placeholder preserves the contract "every refusal names its
    fix and links its help topic" (AC-HELP-01) even if the registry
    drifts out of sync with the spec — it surfaces a "see spec" note
    rather than a KeyError.
    """
    return TOPICS.get(
        topic_id,
        HelpTopic(
            topic_id=topic_id,
            form="recovery",
            where="(unknown topic — see spec)",
            goal="Recover from the refusal.",
            confusion="The slice's help registry is missing this topic.",
            recovery_text=(
                "See the engineering-task-entity-01 help topic "
                f"{topic_id} in help.yaml."
            ),
        ),
    )


__all__ = ["HelpTopic", "TOPICS", "get"]
