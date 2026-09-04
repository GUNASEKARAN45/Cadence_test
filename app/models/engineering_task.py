"""Row-level accessors for the engineering task and its audit trail.

These classes are thin value objects around a sqlite3 row. They expose
attribute access for the named fields, plus a handful of helpers used by
the routers and tests (``to_dict`` for JSON, ``from_row`` to wrap a row).
They do not own persistence — that is the session's job — they only
expose the columns.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterable, List, Optional


# ---------------------------------------------------------------------------
# Column lists — single source of truth for INSERT/UPDATE statements.
# ---------------------------------------------------------------------------


TASK_COLUMNS: List[str] = [
    "task_id",
    "title",
    "description",
    "task_type",
    "part_ref",
    "work_order_ref",
    "project_ref",
    "owner",
    "state",
    "due_date",
    "capacity_estimate",
    "source",
    "proposal_ref",
    "blocked_reason",
    "cancelled_reason",
    "created_at",
    "created_by",
    "updated_at",
    "completed_at",
]

AUDIT_COLUMNS: List[str] = [
    "audit_id",
    "task_id",
    "actor",
    "at",
    "action",
    "from_state",
    "to_state",
    "field_changed",
    "old_value",
    "new_value",
    "reason",
]


# Editable fields on T-4 (edit-task). Every other field on the task is owned
# by a transaction that has its own audit row (create, assign, transition).
EDITABLE_FIELDS: List[str] = [
    "title",
    "description",
    "task_type",
    "part_ref",
    "work_order_ref",
    "project_ref",
    "due_date",
    "capacity_estimate",
]


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class EngineeringTask:
    """One row of ``engineering_task``.

    Mirrors the columns in ``migrations/versions/0001_engineering_task.py``.
    ``to_dict`` returns a JSON-safe view; ``from_row`` and ``from_dict`` are
    the two construction paths. ``to_redacted_dict`` is the ITAR redaction
    shape used by AC-ITAR-01.
    """

    task_id: str
    title: str
    description: Optional[str]
    task_type: str
    part_ref: Optional[str]
    work_order_ref: Optional[str]
    project_ref: Optional[str]
    owner: Optional[str]
    state: str
    due_date: str
    capacity_estimate: Optional[float]
    source: str
    proposal_ref: Optional[str] = None
    blocked_reason: Optional[str] = None
    cancelled_reason: Optional[str] = None
    created_at: str = ""
    created_by: str = ""
    updated_at: str = ""
    completed_at: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "EngineeringTask":
        return cls(**{c: row[c] for c in TASK_COLUMNS})

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EngineeringTask":
        return cls(**{c: d.get(c) for c in TASK_COLUMNS})

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_redacted_dict(self) -> Dict[str, Any]:
        """ITAR redaction shape (G-ETASK-06 / AC-ITAR-01).

        Strips descriptive text and any part / WO / project reference. The
        actor can still see that the task exists, when it's due, and what
        state it is in — never the controlled technical context.
        """
        return {
            "task_id": self.task_id,
            "state": self.state,
            "due_date": self.due_date,
            "owner": self.owner,
            "redacted": True,
        }


@dataclass
class EngineeringTaskAudit:
    """One row of ``engineering_task_audit``."""

    audit_id: str
    task_id: str
    actor: str
    at: str
    action: str
    from_state: Optional[str] = None
    to_state: Optional[str] = None
    field_changed: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "EngineeringTaskAudit":
        return cls(**{c: row[c] for c in AUDIT_COLUMNS})

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------


def insert_task(sess, task: EngineeringTask) -> None:
    """Insert a task row inside the caller's transaction."""
    cols = TASK_COLUMNS
    placeholders = ", ".join(["?"] * len(cols))
    sql = f"INSERT INTO engineering_task ({', '.join(cols)}) VALUES ({placeholders})"
    sess.execute(sql, tuple(getattr(task, c) for c in cols))


def update_task_fields(
    sess,
    task_id: str,
    updates: Dict[str, Any],
    updated_at: str,
) -> None:
    """Update the named editable fields. ``updated_at`` is always set."""
    sets = ", ".join(f"{c} = ?" for c in updates) + ", updated_at = ?"
    params: List[Any] = [updates[c] for c in updates] + [updated_at, task_id]
    sess.execute(f"UPDATE engineering_task SET {sets} WHERE task_id = ?", tuple(params))


def get_task(sess, task_id: str) -> Optional[EngineeringTask]:
    row = sess.execute(
        "SELECT * FROM engineering_task WHERE task_id = ?", (task_id,)
    ).fetchone()
    return EngineeringTask.from_row(row) if row else None


def list_tasks(
    sess,
    owner: Optional[str] = None,
    part: Optional[str] = None,
    wo: Optional[str] = None,
    project: Optional[str] = None,
    state: Optional[str] = None,
    overdue: Optional[str] = None,
    today: Optional[str] = None,
) -> Iterable[EngineeringTask]:
    """Filter tasks by the named criteria.

    All filters are applied to the indexed columns, satisfying AC-LIST-01.
    ``overdue`` is a sentinel ("true") meaning "due_date < today AND state
    NOT IN ('done', 'cancelled')".
    """
    clauses: List[str] = []
    params: List[Any] = []
    if owner is not None:
        clauses.append("owner = ?")
        params.append(owner)
    if part is not None:
        clauses.append("part_ref = ?")
        params.append(part)
    if wo is not None:
        clauses.append("work_order_ref = ?")
        params.append(wo)
    if project is not None:
        clauses.append("project_ref = ?")
        params.append(project)
    if state is not None:
        clauses.append("state = ?")
        params.append(state)
    if overdue == "true":
        clauses.append("due_date < ?")
        params.append(today or "1970-01-01")
        clauses.append("state NOT IN ('done', 'cancelled')")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = sess.execute(
        f"SELECT * FROM engineering_task {where} ORDER BY due_date ASC", tuple(params)
    ).fetchall()
    return [EngineeringTask.from_row(r) for r in rows]


def list_audit(sess, task_id: str) -> List[EngineeringTaskAudit]:
    # The primary key is a random UUID (audit_id), which is not
    # monotonic — a secondary sort on it is non-deterministic under
    # concurrent writes that share an at millisecond. SQLite's
    # implicit ROWID is assigned in insertion order, so ORDER BY at
    # ASC, rowid ASC is a stable, replayable ordering. AC-AUDIT-01
    # ("reconstruct the full state history in order") depends on
    # this.
    rows = sess.execute(
        "SELECT * FROM engineering_task_audit WHERE task_id = ? ORDER BY at ASC, rowid ASC",
        (task_id,),
    ).fetchall()
    return [EngineeringTaskAudit.from_row(r) for r in rows]


# Re-export for convenience.
__all__ = [
    "TASK_COLUMNS",
    "AUDIT_COLUMNS",
    "EDITABLE_FIELDS",
    "EngineeringTask",
    "EngineeringTaskAudit",
    "insert_task",
    "update_task_fields",
    "get_task",
    "list_tasks",
    "list_audit",
]
