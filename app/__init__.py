"""Engineering task entity — slice 1 of Engineering Task Management.

This slice creates the first-class ERP record of a piece of engineering work,
per ADR 0013. A task is tied to a part and/or a work order, has an owner, a due
date, a capacity estimate, a governed lifecycle, and an immutable audit trail.
The ERP is the system of record — no Odoo shadow. A task posts nothing to the
ledger and requires no e-signature.
"""
