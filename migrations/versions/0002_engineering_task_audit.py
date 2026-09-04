"""0002 — create the append-only ``engineering_task_audit`` table (protected path).

The audit table is the record of truth for what happened to a task. SPEC §2
mandates it is append-only: there is no UPDATE or DELETE path. SQLite
enforces that at the database level via two BEFORE triggers that raise on
UPDATE or DELETE. A test (``test_audit.py``) exercises the triggers by
issuing raw UPDATE/DELETE statements and asserting each is rejected.

The audit table also carries an index on (task_id, at) so AC-AUDIT-01's
"reconstruct the full state history" assertion can be answered with a
single sorted scan.
"""
from __future__ import annotations

DDL = r"""
CREATE TABLE IF NOT EXISTS engineering_task_audit (
    audit_id      TEXT PRIMARY KEY,
    task_id       TEXT NOT NULL,
    actor         TEXT NOT NULL,
    at            TEXT NOT NULL,
    action        TEXT NOT NULL,
    from_state    TEXT,
    to_state      TEXT,
    field_changed TEXT,
    old_value     TEXT,
    new_value     TEXT,
    reason        TEXT
);

CREATE INDEX IF NOT EXISTS ix_engineering_task_audit_task
    ON engineering_task_audit (task_id, at);

CREATE TRIGGER IF NOT EXISTS trg_engineering_task_audit_no_update
BEFORE UPDATE ON engineering_task_audit
BEGIN
    SELECT RAISE(ABORT, 'engineering_task_audit is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_engineering_task_audit_no_delete
BEFORE DELETE ON engineering_task_audit
BEGIN
    SELECT RAISE(ABORT, 'engineering_task_audit is append-only');
END;
"""


def upgrade(conn) -> None:  # pragma: no cover
    conn.executescript(DDL)
    conn.commit()


def apply(url: str = ":memory:") -> None:  # pragma: no cover
    import os
    import sqlite3
    conn = sqlite3.connect(os.environ.get("ENGINEERING_TASK_DB", url))
    upgrade(conn)


if __name__ == "__main__":  # pragma: no cover
    apply()
