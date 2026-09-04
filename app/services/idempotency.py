"""Idempotency keys for the engineering task transactions (SPEC §2).

T-1: idempotent by ``client_request_id`` (header or body field). The
     first call inserts and stores the resulting ``task_id`` keyed by
     the client_request_id; later calls with the same id return the
     original task. This is the standard create-or-return pattern from
     the spec — a duplicate create does not produce a duplicate task.

T-2: idempotent by ``(task_id, owner, at-second)``. The first assign
     in a given second wins; the next call returns the current owner
     without writing a new audit row or changing the owner again.

T-3: idempotent by ``(task_id, to_state, at-second)``. A second
     transition with the same target in the same second is a no-op
     and returns the current state.

T-4: idempotent by ``(task_id, field, at-second)``. Editing the same
     field twice in a single second is a no-op; the original value
     wins and a second audit row is not written.

For all four transactions the idempotency state is stored in a small
in-DB table introduced in this slice only (additive). The composite
keys for T-2 / T-3 / T-4 are built from the call's arguments by the
``t2_key`` / ``t3_key`` / ``t4_key`` helpers; the routers short-circuit
on a hit and otherwise insert the key inside the same transaction as
the mutation, so a refusal and a write either both apply or neither
does.

A test (``tests/test_idempotency.py``) exercises each path.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Key composition
# ---------------------------------------------------------------------------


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


def t2_key(task_id: str, owner: str, client_key: str) -> str:
    return f"t2|{task_id}|{owner}|{client_key}|{current_second()}"


def t3_key(task_id: str, to_state: str, client_key: str) -> str:
    """T-3 idempotency key.

    The composite is ``(task_id, to_state, client_key, at-second)`` —
    the SPEC's ``(task_id, to_state, at)`` with the caller's
    Idempotency-Key inlined. ``from_state`` is intentionally NOT in
    the key: an open→in_progress call (which succeeds) followed by
    a blocked→in_progress call is a different call (different
    Idempotency-Key from the caller's perspective), not a duplicate.
    A repeat of the SAME call within the same second — same
    Idempotency-Key, same target — is a no-op.
    """
    return f"t3|{task_id}|{to_state}|{client_key}|{current_second()}"


def t4_key(task_id: str, field: str, client_key: str) -> str:
    return f"t4|{task_id}|{field}|{client_key}|{current_second()}"


# ---------------------------------------------------------------------------
# T-1 — already a slice-flavoured idempotency table.
# ---------------------------------------------------------------------------


def lookup_create_idempotency(sess, client_request_id: str) -> Optional[str]:
    """Return the task_id previously created with this key, or None.

    If the mapped task has been deleted (no DELETE path exists in the
    slice, but the code is defensive), the stale mapping is removed
    and ``None`` is returned so the caller can create a new task.
    """
    if not client_request_id:
        return None
    row = sess.execute(
        "SELECT task_id FROM engineering_task_idempotency WHERE client_request_id = ?",
        (client_request_id,),
    ).fetchone()
    if not row:
        return None
    task_row = sess.execute(
        "SELECT task_id FROM engineering_task WHERE task_id = ?",
        (row["task_id"],),
    ).fetchone()
    if task_row is None:
        # Stale mapping — the original task is gone. Drop it so the
        # caller can create a fresh task and a future repeat of the
        # same key does not silently fail.
        sess.execute(
            "DELETE FROM engineering_task_idempotency WHERE client_request_id = ?",
            (client_request_id,),
        )
        return None
    return row["task_id"]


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


def hash_request_body(body: Any) -> str:
    """Stable hash of a request body for T-1 idempotency-mismatch detection.

    A repeat ``client_request_id`` with a different body is a client
    error, not a duplicate — the slice refuses with a 409 so the
    client knows the second submission was rejected. The hash is
    computed over the canonical JSON form (sorted keys, no extra
    whitespace) so semantically-equal bodies hash equal regardless of
    the wire form.
    """
    import hashlib
    import json

    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# T-2 / T-3 / T-4 — single shared idempotency table.
# ---------------------------------------------------------------------------


def _idempotency_seen(sess, key: str) -> bool:
    """Return True if ``key`` has already been seen in this engine's lifetime."""
    row = sess.execute(
        "SELECT 1 FROM engineering_task_idempotency_keys WHERE key = ?",
        (key,),
    ).fetchone()
    return row is not None


def _idempotency_remember(sess, key: str) -> bool:
    """Record ``key`` as seen. Returns True on a fresh insert, False on a hit.

    The router passes the result of the first call as "we already
    processed this — short-circuit"; the second as "this is a new
    key, continue".
    """
    if not key:
        return True
    try:
        sess.execute(
            "INSERT INTO engineering_task_idempotency_keys (key, at) VALUES (?, ?)",
            (key, current_second()),
        )
        return True
    except Exception:
        # An integrity error means the key is already present.
        sess.rollback()
        return False


def assign_seen(sess, key: str) -> bool:
    """Return True if the T-2 (task_id, owner, second) key is new.

    False means: this assign is a repeat of one already applied in the
    same second; the router should short-circuit and return the
    current task.
    """
    if not key:
        return True
    if _idempotency_seen(sess, key):
        return False
    return _idempotency_remember(sess, key)


def transition_seen(sess, key: str) -> bool:
    """Return True if the T-3 (task_id, to_state, second) key is new."""
    if not key:
        return True
    if _idempotency_seen(sess, key):
        return False
    return _idempotency_remember(sess, key)


def edit_seen(sess, key: str) -> bool:
    """Return True if the T-4 (task_id, field, second) key is new.

    A per-field key means a single T-4 PUT that changes three fields
    in the same second writes three audit rows on the first call, and
    zero on a repeat (each field is its own key).
    """
    if not key:
        return True
    if _idempotency_seen(sess, key):
        return False
    return _idempotency_remember(sess, key)


__all__ = [
    "current_second",
    "t1_key",
    "t2_key",
    "t3_key",
    "t4_key",
    "lookup_create_idempotency",
    "remember_create_idempotency",
    "hash_request_body",
    "assign_seen",
    "transition_seen",
    "edit_seen",
]
