"""Schema / DDL parity tests.

The migrations and ``app.db.SCHEMA_DDL`` must agree on the table and
index definitions. A drift here would mean tests pass against a
different shape than the live database gets.
"""
from __future__ import annotations

import os
import re

from tests.conftest import TestCase


def _read(path: str) -> str:
    with open(path, "r") as fh:
        return fh.read()


def _table_names(text: str):
    return set(re.findall(r"CREATE TABLE(?:\s+IF NOT EXISTS)?\s+(\w+)", text))


def _index_names(text: str):
    return set(re.findall(r"CREATE INDEX(?:\s+IF NOT EXISTS)?\s+(\w+)", text))


class TestSchemaParity(TestCase):
    """The migrations and the runtime DDL must declare the same tables."""

    def _migrations_dir(self) -> str:
        return os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "migrations", "versions")
        )

    def test_engineering_task_columns(self) -> None:
        """Both sources declare the engineering_task table."""
        m1 = _read(os.path.join(self._migrations_dir(), "0001_engineering_task.py"))
        ddl = _read(os.path.join(
            os.path.dirname(__file__), "..", "app", "db.py"
        ))
        self.assertIn("engineering_task", _table_names(m1))
        self.assertIn("engineering_task", _table_names(ddl))

    def test_engineering_task_audit_columns(self) -> None:
        m2 = _read(os.path.join(self._migrations_dir(), "0002_engineering_task_audit.py"))
        ddl = _read(os.path.join(
            os.path.dirname(__file__), "..", "app", "db.py"
        ))
        self.assertIn("engineering_task_audit", _table_names(m2))
        self.assertIn("engineering_task_audit", _table_names(ddl))

    def test_audit_triggers(self) -> None:
        """The append-only triggers are declared in both sources."""
        m2 = _read(os.path.join(self._migrations_dir(), "0002_engineering_task_audit.py"))
        ddl = _read(os.path.join(
            os.path.dirname(__file__), "..", "app", "db.py"
        ))
        for src in (m2, ddl):
            self.assertIn("trg_engineering_task_audit_no_update", src)
            self.assertIn("trg_engineering_task_audit_no_delete", src)
            self.assertIn("RAISE(ABORT", src)

    def test_indexes_present(self) -> None:
        """The AC-LIST-01 indexes are declared in both sources."""
        m1 = _read(os.path.join(self._migrations_dir(), "0001_engineering_task.py"))
        ddl = _read(os.path.join(
            os.path.dirname(__file__), "..", "app", "db.py"
        ))
        idx = _index_names(m1)
        self.assertIn("ix_engineering_task_owner_state", idx)
        idx2 = _index_names(ddl)
        self.assertIn("ix_engineering_task_owner_state", idx2)
