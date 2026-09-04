"""Additive migration files for the engineering task entity.

These files are the schema source of truth for the live database. The
``app.db`` module mirrors them as a string constant for tests so a fresh
in-memory engine can be created without running the migrations.

There is intentionally no migration runner in this slice — the packet
specifies "additive migrations" and the on-prem, $0-USD ceiling rules out
introducing a migration framework. ``app.db.create_all()`` applies the
combined DDL; the migration files are the human-readable, auditable form.
"""
