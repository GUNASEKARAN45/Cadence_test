"""The engineering task lifecycle state machine (SPEC §3).

The transition table is the single source of truth for "what state can
follow what". The S-1 screen calls ``reasons_for(state)`` to render only
the buttons that are valid from the current state; the T-3 route calls
``can_transition`` to evaluate a requested transition.

The state machine is deliberately a tiny module — it has no I/O and no
dependency on the database. All the actual guard reasons (G-ETASK-03/04/05
and the reason-required rule) live in ``app.services.guards`` so they can
be tested in isolation. This module just answers "is this transition
listed at all?".
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from app.services.guards import (
    ALLOWED,
    NEEDS_OWNER,
    NEEDS_REASON,
    STATES,
)


# Allowed transitions, mirrored from guards.ALLOWED for callers that want
# to reason about the table without depending on the guard module.
TRANSITIONS = {key: {} for key in ALLOWED}


def can_transition(from_state: str, to_state: str) -> bool:
    """Return True iff ``(from_state, to_state)`` is in the table."""
    return (from_state, to_state) in TRANSITIONS


def needs_owner(from_state: str, to_state: str) -> bool:
    return (from_state, to_state) in NEEDS_OWNER


def needs_reason(from_state: str, to_state: str) -> bool:
    return (from_state, to_state) in NEEDS_REASON


def reasons_for(state: str) -> List[Tuple[str, str]]:
    """Return ``[(to_state, label), ...]`` for the valid moves from ``state``.

    The S-1 screen renders only the buttons this returns — the prototype
    title says "only valid moves are offered", and SPEC §6 reiterates:
    "Must NOT offer a transition not valid from the current state".
    """
    out: List[Tuple[str, str]] = []
    for (frm, to) in TRANSITIONS:
        if frm != state:
            continue
        if to == "in_progress":
            label = "Unblock" if state == "blocked" else "Start"
        elif to == "done":
            label = "Complete"
        elif to == "blocked":
            label = "Block"
        elif to == "cancelled":
            label = "Cancel"
        else:
            label = to
        out.append((to, label))
    return out


__all__ = [
    "STATES",
    "TRANSITIONS",
    "can_transition",
    "needs_owner",
    "needs_reason",
    "reasons_for",
]
