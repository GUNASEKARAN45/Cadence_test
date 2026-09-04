"""Guards for the engineering task entity (G-ETASK-01..06).

Each guard is a small, pure function that returns either ``None`` (the
guard is satisfied) or a ``Refusal`` carrying the guard id, a human-
readable message, the HTTP status, and the help-topic id to surface.

Guards are pure functions — they do not touch the database. The router
loads the task, runs the relevant guards, and either proceeds with the
mutation or returns the refusal. This keeps the guards trivially
testable (``tests/test_guards.py``) and easy to extend.

The refusal messages match the prose in SPEC §2 / §3 so the rendered
help text is consistent between the JSON API and the HTML screens.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class Refusal:
    """A guard-driven refusal.

    ``guard`` is the guard id (e.g. ``"G-ETASK-01"``). ``message`` is a
    one-sentence reason, the same text used in both the API JSON body
    and the S-1 screen. ``http_status`` is 409 for data-shape guards and
    403 for the ITAR guard (G-ETASK-06) — see AC-ITAR-01. ``help_topic``
    is the HT-ETASK-0X id that the screen / API surface as a recovery
    link (AC-HELP-01).
    """

    guard: str
    message: str
    http_status: int
    help_topic: str

    def to_dict(self) -> dict:
        return {
            "guard": self.guard,
            "message": self.message,
            "help_topic": self.help_topic,
        }


# ---------------------------------------------------------------------------
# G-ETASK-01 — a task must be anchored to at least one of a part or a WO.
# Applies to T-1 (create) and T-4 (edit).
# ---------------------------------------------------------------------------


def check_anchor(part_ref: Optional[str], work_order_ref: Optional[str]) -> Optional[Refusal]:
    if part_ref or work_order_ref:
        return None
    return Refusal(
        guard="G-ETASK-01",
        message="A task must be tied to a part or a work order.",
        http_status=409,
        help_topic="HT-ETASK-03",
    )


# ---------------------------------------------------------------------------
# G-ETASK-02 — a task must carry a due date. Derived from the linked
# project timeline when available (seam: app.services.due_date.derive),
# else set explicitly. Null due date is refused (never silently open-
# ended). Applies to T-1 and T-4.
# ---------------------------------------------------------------------------


def check_due_date(due_date: Optional[str]) -> Optional[Refusal]:
    if due_date is None or due_date == "":
        return Refusal(
            guard="G-ETASK-02",
            message=(
                "A task needs a due date — set one, or link a project "
                "so it can be derived."
            ),
            http_status=409,
            help_topic="HT-ETASK-04",
        )
    return None


# ---------------------------------------------------------------------------
# G-ETASK-03 / G-ETASK-04 / G-ETASK-05 — transition guards.
# The state machine module owns the transition table; this module evaluates
# the specific guard reasons a refused transition can fail for.
# ---------------------------------------------------------------------------


# Set of all valid states, kept here so the routers can validate input
# without depending on the state_machine module (and so the guards stay
# pure functions).
STATES = frozenset({"open", "in_progress", "blocked", "done", "cancelled"})

# Transitions that need an owner to fire. Any other transition ignores
# the owner (cancel can be done by a manager, block can be self-imposed).
NEEDS_OWNER: frozenset = frozenset(
    {
        ("open", "in_progress"),
        ("open", "done"),
        ("in_progress", "done"),
    }
)

# Transitions that need a reason.
NEEDS_REASON: frozenset = frozenset(
    {
        ("in_progress", "blocked"),
        ("open", "cancelled"),
        ("in_progress", "cancelled"),
        ("blocked", "cancelled"),
    }
)

# Transitions that are always allowed (no guard beyond G-ETASK-03).
ALLOWED: frozenset = frozenset(
    {
        ("open", "in_progress"),
        ("open", "done"),
        ("in_progress", "blocked"),
        ("blocked", "in_progress"),
        ("in_progress", "done"),
        ("open", "cancelled"),
        ("in_progress", "cancelled"),
        ("blocked", "cancelled"),
    }
)


def check_transition(
    from_state: str,
    to_state: str,
    has_owner: bool,
    reason: Optional[str],
) -> Optional[Refusal]:
    """Return the matching Refusal or None if the transition is allowed.

    Order matters: G-ETASK-03 first (is the transition in the table at
    all?), then G-ETASK-05 (start/complete need an owner), then
    G-ETASK-04 (cannot complete from blocked; rejected by the table but
    also surfaced as its own guard for clarity), then reason-required
    (no formal guard id, but the SPEC §3 says reasons are required for
    block and cancel).
    """
    if from_state not in STATES or to_state not in STATES:
        return Refusal(
            guard="G-ETASK-03",
            message=f"Unknown state in transition {from_state!r} -> {to_state!r}.",
            http_status=409,
            help_topic="HT-ETASK-05",
        )

    key = (from_state, to_state)

    # G-ETASK-04 — special-case: blocked -> done is forbidden even
    # though "complete" is allowed in general. Surfacing it as its own
    # guard id makes the recovery message specific ("unblock first").
    if from_state == "blocked" and to_state == "done":
        return Refusal(
            guard="G-ETASK-04",
            message="A blocked task cannot be completed directly — unblock it first.",
            http_status=409,
            help_topic="HT-ETASK-05",
        )

    if key not in ALLOWED:
        return Refusal(
            guard="G-ETASK-03",
            message=(
                f"Transition {from_state!r} -> {to_state!r} is not allowed "
                "by the lifecycle."
            ),
            http_status=409,
            help_topic="HT-ETASK-05",
        )

    if key in NEEDS_OWNER and not has_owner:
        return Refusal(
            guard="G-ETASK-05",
            message="An owner is required to start or complete a task.",
            http_status=409,
            help_topic="HT-ETASK-05",
        )

    if key in NEEDS_REASON and not (reason and reason.strip()):
        return Refusal(
            guard="G-ETASK-07",  # reason-required refusal; distinct from G-ETASK-06 (ITAR)
            message=(
                f"A reason is required to {'block' if to_state == 'blocked' else 'cancel'} "
                "this task."
            ),
            http_status=409,
            help_topic="HT-ETASK-05",
        )

    return None


def check_terminal_immutable(state: str) -> Optional[Refusal]:
    """A terminal task cannot be edited (AC-EDIT-02).

    The packet does not assign this a guard id of its own; it lives in
    the help topic HT-ETASK-06 ("why a done or cancelled task can't be
    edited"). We surface the help topic from the refusal and use a
    descriptive ``guard`` label so the API consumer can pattern-match.
    """
    if state in ("done", "cancelled"):
        return Refusal(
            guard="G-ETASK-TERMINAL",
            message="A terminal task is immutable — open a new task instead.",
            http_status=409,
            help_topic="HT-ETASK-06",
        )
    return None


# ---------------------------------------------------------------------------
# G-ETASK-06 — ITAR fail-closed. A task on a controlled part is visible
# and editable only to a US-person; to others the task is redacted,
# never shown. Applies to T-1, T-2, T-4 and all reads.
# ---------------------------------------------------------------------------


def check_itar_writable(
    actor_us_person: bool,
    part_itar_controlled: bool,
) -> Optional[Refusal]:
    """A non-US-person must not write a task on a controlled part."""
    if part_itar_controlled and not actor_us_person:
        return Refusal(
            guard="G-ETASK-06",
            message=(
                "This task is on a controlled part and is editable only "
                "by a US-person."
            ),
            http_status=403,
            help_topic="HT-ETASK-01",
        )
    return None


def is_redacted(actor_us_person: bool, part_itar_controlled: bool) -> bool:
    """A read of a controlled-part task by a non-US-person is redacted."""
    return part_itar_controlled and not actor_us_person


__all__ = [
    "Refusal",
    "STATES",
    "ALLOWED",
    "NEEDS_OWNER",
    "NEEDS_REASON",
    "check_anchor",
    "check_due_date",
    "check_transition",
    "check_terminal_immutable",
    "check_itar_writable",
    "is_redacted",
]
