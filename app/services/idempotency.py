"""Idempotency keys for the engineering task transactions (SPEC §2).

T-1: idempotent by ``client_request_id`` (header or body field). The
     first call inserts and stores the resulting ``task_id`` keyed by
     the client_request_id; later calls with the same id return the
     original task. This is the standard create-or-return pattern from
     the spec — a duplicate create does not produce a duplicate task.

T-2: idempotent by ``(task_id, owner, at-second)``. The first assign
     in a given second wins; the next call returns the current owner.

T-3: idempotent by ``(task_id, to_state, at-second)``. A second
     transition with the same target in the same second is a no-op
     and returns the current state.

T-4: idempotent by ``(task_id, field, at-second)``. Editing the same
     field twice in a single second is a no-op.

For T-1, the client_request_id is stored in a small in-DB table
introduced in this slice only (additive). For T-2 / T-3 / T-4, the
key is a composite string built from the call's arguments; the
helpers here just compose the key and let the caller decide whether
to short-circuit.

A test (``tests/test_idempotency.py``) exercises each path.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def current_second() -> str:
    """Return the current UTC second as a sortable string.

    Two calls in the same second share the same key. This is granular
    enough for human-in-loop traffic (one button click per second) and
    coarse enough that millisecond race conditions do not slip through.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def t1_key(client_request_id: Optional[str]) -> Optional[str]:
    """T-1 idempotency key. ``None`` means "no key, allow duplicates"."""
    return client_request_id or None


def t2_key(task_id: str, owner: str) -> str:
    return f"t2|{task_id}|{owner}|{current_second()}"


def t3_key(task_id: str, to_state: str) -> str:
    return f"t3|{task_id}|{to_state}|{current_second()}"


def t4_key(task_id: str, field: str) -> str:
    return f"t4|{task_id}|{field}|{current_second()}"


def lookup_create_idempotency(sess, client_request_id: str) -> Optional[str]:
    """Return the task_id previously created with this key, or None."""
    if not client_request_id:
        return None
    row = sess.execute(
        "SELECT task_id FROM engineering_task_idempotency WHERE client_request_id = ?",
        (client_request_id,),
    ).fetchone()
    return row["task_id"] if row else None


def remember_create_idempotency(sess, client_request_id: str, task_id: str) -> None:
    """Store the client_request_id -> task_id mapping for T-1 idempotency.

    Must be called inside the same transaction as the create (so a
    failure rolls back the mapping along with the task).
    """
    if not client_request_id:
        return
    sess.execute(
        "INSERT OR IGNORE INTO engineering_task_idempotency "
        "(client_request_id, task_id, at) VALUES (?, ?, ?)",
        (client_request_id, task_id, current_second()),
    )


__all__ = [
    "current_second",
    "t1_key",
    "t2_key",
    "t3_key",
    "t4_key",
    "lookup_create_idempotency",
    "remember_create_idempotency",
]
