"""Append-only audit writer for the engineering task entity.

The audit trail is the record of truth (SPEC §2). This module exposes a
single entry point, ``write_audit``, which inserts a row inside the
caller's transaction. The session must already be in a transaction
(``sess.in_tx``); if it isn't, the writer raises so a misuse cannot
silently leave the audit and the task out of sync.

The schema-level append-only enforcement lives in
``migrations/versions/0002_engineering_task_audit.py`` (SQLite triggers
raising on UPDATE/DELETE of audit rows). A test exercises those triggers
in ``tests/test_audit.py`` to confirm the no-UPDATE/no-DELETE path
(AC-AUDIT-01).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.models.engineering_task import (
    AUDIT_COLUMNS,
    EngineeringTaskAudit,
)


def _now() -> str:
    """Return the current UTC timestamp in ISO-8601 form with 'Z' suffix.

    The audit table is a string-typed timestamp; using ISO-8601 keeps the
    sort order matching the temporal order. The 'Z' suffix makes the UTC
    basis explicit, which matters for AC-AUDIT-01's "reconstruct the full
    state history in order" assertion.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _require_tx(sess) -> None:
    if not getattr(sess, "in_tx", False):
        raise RuntimeError(
            "write_audit must be called inside a transaction; "
            "the audit and the task mutation must commit together"
        )


def write_audit(
    sess,
    task_id: str,
    actor: str,
    action: str,
    *,
    from_state: Optional[str] = None,
    to_state: Optional[str] = None,
    field_changed: Optional[str] = None,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    reason: Optional[str] = None,
    at: Optional[str] = None,
) -> EngineeringTaskAudit:
    """Insert one audit row.

    All fields except ``audit_id``, ``task_id``, ``actor``, ``action`` and
    ``at`` are nullable. The defaults are all ``None``; the caller fills in
    only the columns the action cares about.
    """
    _require_tx(sess)
    row = EngineeringTaskAudit(
        audit_id=str(uuid.uuid4()),
        task_id=task_id,
        actor=actor,
        at=at or _now(),
        action=action,
        from_state=from_state,
        to_state=to_state,
        field_changed=field_changed,
        old_value=old_value,
        new_value=new_value,
        reason=reason,
    )
    cols = AUDIT_COLUMNS
    placeholders = ", ".join(["?"] * len(cols))
    sql = f"INSERT INTO engineering_task_audit ({', '.join(cols)}) VALUES ({placeholders})"
    sess.execute(sql, tuple(getattr(row, c) for c in cols))
    return row


def write_create_audit(sess, task_id: str, actor: str) -> EngineeringTaskAudit:
    """Convenience wrapper for the create action."""
    return write_audit(sess, task_id, actor, "create", to_state="open")


def write_assign_audit(sess, task_id: str, actor: str, owner: str) -> EngineeringTaskAudit:
    """Convenience wrapper for the assign action."""
    return write_audit(
        sess,
        task_id,
        actor,
        "assign",
        field_changed="owner",
        new_value=owner,
    )


def write_transition_audit(
    sess,
    task_id: str,
    actor: str,
    from_state: str,
    to_state: str,
    reason: Optional[str] = None,
) -> EngineeringTaskAudit:
    """Convenience wrapper for the transition action."""
    return write_audit(
        sess,
        task_id,
        actor,
        "transition",
        from_state=from_state,
        to_state=to_state,
        reason=reason,
    )


def write_edit_audit(
    sess,
    task_id: str,
    actor: str,
    field: str,
    old_value: Optional[str],
    new_value: Optional[str],
) -> EngineeringTaskAudit:
    """Convenience wrapper for the edit action (one row per changed field)."""
    return write_audit(
        sess,
        task_id,
        actor,
        "edit",
        field_changed=field,
        old_value=_stringify(old_value),
        new_value=_stringify(new_value),
    )


def _stringify(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, str):
        return v
    return str(v)


__all__ = [
    "write_audit",
    "write_create_audit",
    "write_assign_audit",
    "write_transition_audit",
    "write_edit_audit",
]
