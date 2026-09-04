"""SQLite connection helpers for the engineering task entity.

Uses the stdlib ``sqlite3`` module. Two helpers:

* ``get_engine()`` returns a shared ``Engine`` (lightweight wrapper over the
  connection). The engine is configured per-test via ``set_engine()`` so each
  test gets a fresh in-memory database.
* ``session()`` returns a ``Session`` for the current request. Sessions bind
  to a single connection so a transaction spans the whole unit of work.

The schema (tables, constraints, append-only audit trigger) is installed by
``migrations/versions/0001_engineering_task.py`` and
``migrations/versions/0002_engineering_task_audit.py``. Tests that want a
clean schema should call ``create_all()`` instead of running the migrations
manually.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from typing import Iterator, Optional

# ---------------------------------------------------------------------------
# Schema DDL — mirrors migrations/versions/0001 and 0002 verbatim. Kept in
# sync by a test (test_schema.py) that compares the constants against the
# migration files. This is the single source of truth for tests; the
# migration files are the source of truth for the live database.
# ---------------------------------------------------------------------------

SCHEMA_DDL = r"""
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

-- Append-only trigger: raise on UPDATE/DELETE of an audit row.
-- See migrations/versions/0002_engineering_task_audit.py.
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

-- Idempotency table for create-task (T-1). Stores client_request_id and the
-- task_id returned the first time. Additive — no other module reads it.
CREATE TABLE IF NOT EXISTS engineering_task_idempotency (
    client_request_id TEXT PRIMARY KEY,
    task_id           TEXT NOT NULL,
    at                TEXT NOT NULL,
    request_hash      TEXT
);

-- Idempotency table for T-2 / T-3 / T-4. Stores composite keys
-- (task_id, owner/to_state/field, at-second) so a repeat call in the
-- same second is a no-op. Additive — no other module reads it.
CREATE TABLE IF NOT EXISTS engineering_task_idempotency_keys (
    "key" TEXT PRIMARY KEY,
    at    TEXT NOT NULL
);

-- Ledger counter used by AC-NOPOST-01. The slice writes no rows to it; the
-- test asserts ``SELECT COUNT(*) FROM engineering_task_ledger`` is 0 after
-- every transaction. A real ledger is a downstream slice's concern; this
-- stub table exists only so the assertion is meaningful.
CREATE TABLE IF NOT EXISTS engineering_task_ledger (
    ledger_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    note      TEXT
);
"""


# ---------------------------------------------------------------------------
# Engine and session — minimal, no ORM.
# ---------------------------------------------------------------------------


class Engine:
    """A thin wrapper around a sqlite3 connection plus its DDL.

    The same connection is shared by every session in a given test run, so
    ``session()`` callers see each other's writes. Tests that want isolation
    should call ``set_engine(make_engine(":memory:"))`` in their setUp.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.lock = threading.RLock()

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, params)
            return cur

    def executescript(self, sql: str) -> None:
        with self.lock:
            self.conn.executescript(sql)
            self.conn.commit()

    def commit(self) -> None:
        with self.lock:
            self.conn.commit()

    def rollback(self) -> None:
        with self.lock:
            self.conn.rollback()


_engine: Optional[Engine] = None
_engine_lock = threading.Lock()


def make_engine(url: str = ":memory:") -> Engine:
    """Create a fresh engine.

    ``url`` is the sqlite3 URL; default is in-memory. Pass ``":memory:"`` for
    tests (each engine gets its own private database) or a file path for
    production-like use.
    """
    if url == ":memory:":
        conn = sqlite3.connect(":memory:", check_same_thread=False)
    else:
        conn = sqlite3.connect(url, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    engine = Engine(conn)
    engine.executescript(SCHEMA_DDL)
    return engine


def set_engine(engine: Engine) -> None:
    """Install the engine used by the rest of the slice for the current process."""
    global _engine
    with _engine_lock:
        _engine = engine


def get_engine() -> Engine:
    """Return the currently-installed engine.

    If no engine has been installed, a fresh in-memory one is created and
    installed. This is the convenience path for one-off scripts; tests
    should always call ``set_engine()`` in setUp so they get isolation.
    """
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = make_engine(
                os.environ.get("ENGINEERING_TASK_DB", ":memory:")
            )
        return _engine


class Session:
    """A session wraps a transaction on the engine's connection.

    ``session.begin()`` opens a transaction; ``session.commit()`` closes it
    and applies the writes; ``session.rollback()`` discards them. The
    audit writer, guards and routes all use this so a refusal and a write
    either both apply or neither does.
    """

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.in_tx = False

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        return self.engine.execute(sql, params)

    def begin(self) -> None:
        if not self.in_tx:
            self.engine.execute("BEGIN")
            self.in_tx = True

    def commit(self) -> None:
        if self.in_tx:
            self.engine.commit()
            self.in_tx = False

    def rollback(self) -> None:
        if self.in_tx:
            self.engine.rollback()
            self.in_tx = False


def session() -> Session:
    """Return a session bound to the current engine.

    Callers are responsible for ``begin()`` / ``commit()`` / ``rollback()``.
    """
    return Session(get_engine())
