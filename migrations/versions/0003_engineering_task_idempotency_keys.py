"""0003 — add the ``engineering_task_idempotency_keys`` table (protected path).

This migration is additive: it adds a single table that the T-2 / T-3 / T-4
routers consult to short-circuit repeat calls within the same UTC second.
The keys are composite strings built by ``app.services.idempotency.t2_key`` /
``t3_key`` / ``t4_key`` and have no meaning outside the slice.

The table is mirrored in ``app.db.SCHEMA_DDL`` so the in-memory test engine
matches the live database shape. A test (``test_schema.py``) asserts the
table is declared in both places.
"""
from __future__ import annotations


DDL = r"""
CREATE TABLE IF NOT EXISTS engineering_task_idempotency_keys (
    "key" TEXT PRIMARY KEY,
    at    TEXT NOT NULL
);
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
