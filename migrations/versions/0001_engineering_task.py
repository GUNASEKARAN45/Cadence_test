"""0001 — create the ``engineering_task`` table (protected path).

This is the first additive migration for the engineering-task-entity-01
slice. It is the only place that defines the live ``engineering_task``
table; the same DDL is mirrored in ``app.db.SCHEMA_DDL`` so that tests
can spin up a fresh in-memory database without running the migration.

The table satisfies every guard from the packet:
* G-ETASK-01 (anchor) — ``CHECK (part_ref IS NOT NULL OR work_order_ref
  IS NOT NULL)``.
* G-ETASK-02 (due date) — ``due_date TEXT NOT NULL`` (a null due date
  is rejected at insert time).

The indexes on (owner, state), (part_ref), (work_order_ref), (project_ref)
and (state, due_date) support AC-LIST-01 (indexed filter by owner + state).
"""
from __future__ import annotations

# This file is documentation + a runnable module. Running it applies the
# DDL against the database URL in ENGINEERING_TASK_DB (default :memory:).
# Tests use ``app.db.create_all`` instead.

DDL = r"""
CREATE TABLE IF NOT EXISTS engineering_task (
    task_id          TEXT PRIMARY KEY,
    title            TEXT NOT NULL,
    description      TEXT,
    task_type        TEXT NOT NULL,
    part_ref         TEXT,
    work_order_ref   TEXT,
    project_ref      TEXT,
    owner            TEXT,
    state            TEXT NOT NULL DEFAULT 'open',
    due_date         TEXT NOT NULL,
    capacity_estimate REAL,
    source           TEXT NOT NULL,
    proposal_ref     TEXT,
    blocked_reason   TEXT,
    cancelled_reason TEXT,
    created_at       TEXT NOT NULL,
    created_by       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    completed_at     TEXT,
    CHECK (part_ref IS NOT NULL OR work_order_ref IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS ix_engineering_task_owner_state
    ON engineering_task (owner, state);
CREATE INDEX IF NOT EXISTS ix_engineering_task_part
    ON engineering_task (part_ref);
CREATE INDEX IF NOT EXISTS ix_engineering_task_wo
    ON engineering_task (work_order_ref);
CREATE INDEX IF NOT EXISTS ix_engineering_task_project
    ON engineering_task (project_ref);
CREATE INDEX IF NOT EXISTS ix_engineering_task_state_due
    ON engineering_task (state, due_date);
"""


def upgrade(conn) -> None:  # pragma: no cover - exercised by apply() below
    conn.executescript(DDL)
    conn.commit()


def apply(url: str = ":memory:") -> None:  # pragma: no cover
    """Apply the DDL against ``url`` and commit. Used by ops scripts only."""
    import sqlite3
    conn = sqlite3.connect(url)
    upgrade(conn)


if __name__ == "__main__":  # pragma: no cover
    import os
    apply(os.environ.get("ENGINEERING_TASK_DB", ":memory:"))
