"""ORM / row mappings for the engineering task entity.

Uses the standard library sqlite3 module (no third-party ORM). The
``engineering_task`` and ``engineering_task_audit`` row classes are thin
value objects around the rows the database returns. The migration files in
``migrations/versions/`` are the schema source of truth; this module mirrors
their column names so callers can use attribute access instead of dict
lookups.
"""
