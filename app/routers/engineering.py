"""HTTP routes for the engineering task entity.

Implements T-1, T-2, T-3, T-4 plus the list and detail reads. Every
route follows the same shape:

1. Resolve the actor from the request headers (see
   ``app.services.actor.from_request``).
2. Run the relevant guards; on refusal, return a JSON body with
   ``guard``, ``message`` and ``help_topic`` and the matching HTTP
   status (409 for data-shape, 403 for ITAR).
3. Inside a single transaction, write the task change and the audit
   row. The audit is the record of truth — the task mutation and
   the audit row commit together or not at all.
4. Return the JSON representation of the task, or the redacted shape
   if the actor is a non-US-person viewing a controlled-part task
   (AC-ITAR-01).

The router module returns Response objects directly; the dispatcher in
``app.httpd`` writes them to the wire. Screens (``app.routers.screens``)
mount the same router and call into the same helpers.

ITAR side-channel note: G-ETASK-06 is enforced but the refusal body
is generic ("403 Forbidden") so a non-US-person cannot probe the
controlled-part set by trying part refs. The 403 is identical whether
or not the part is controlled; the controlled-part redaction on reads
is a different code path.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.db import session
from app.httpd import Request, Response, Router
from app.models.engineering_task import (
    EDITABLE_FIELDS,
    EngineeringTask,
    EngineeringTaskAudit,
    get_task,
    insert_task,
    list_audit,
    list_tasks,
    update_task_fields,
)
from app.services.actor import Identity, from_request
from app.services.audit import (
    write_assign_audit,
    write_audit,
    write_create_audit,
    write_edit_audit,
    write_transition_audit,
)
from app.services.due_date import derive_due_date, is_valid_iso_date
from app.services.guards import (
    STATES,
    Refusal,
    check_anchor,
    check_due_date,
    check_itar_writable,
    check_terminal_immutable,
    check_transition,
    is_redacted,
)
from app.services.idempotency import (
    assign_seen,
    edit_seen,
    hash_request_body,
    lookup_create_idempotency,
    remember_create_idempotency,
    t2_key,
    t3_key,
    t4_key,
    transition_seen,
)
from app.services.itar import part_itar_state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _refusal(refusal: Refusal) -> Response:
    return Response(status=refusal.http_status, body=refusal.to_dict())


def _serialize_task(task: EngineeringTask, identity: Identity) -> Dict[str, Any]:
    if is_redacted(identity.us_person, part_itar_state(task.part_ref)):
        return task.to_redacted_dict()
    return task.to_dict()


# Generic ITAR refusal — message does not reveal whether the part is
# controlled, so a non-US-person cannot probe the controlled-part set
# by trying part refs (the 403 is identical whether the part exists,
# exists-and-is-controlled, or does-not-exist).
_ITAR_GENERIC_REFUSAL = Refusal(
    guard="G-ETASK-06",
    message="403 Forbidden",
    http_status=403,
    help_topic="HT-ETASK-01",
)


def _resolve_part_ref(actor: Identity, part_ref: Optional[str]) -> Optional[Refusal]:
    """Check G-ETASK-06 on the supplied part. Returns a Refusal or None.

    A ``None`` part_ref is not a controlled part, so no check is needed.
    On a controlled part, the returned refusal uses the generic 403
    message so the caller cannot tell whether the part was controlled
    or merely absent.
    """
    if not part_ref:
        return None
    if check_itar_writable(actor.us_person, part_itar_state(part_ref)) is not None:
        return _ITAR_GENERIC_REFUSAL
    return None


def _due_date_or_refusal(value: Any) -> Optional[Refusal]:
    """Refuse on a non-empty, non-ISO ``due_date`` (Finding: validation)."""
    if value is None or value == "":
        return None  # G-ETASK-02 handles the empty case.
    if not is_valid_iso_date(value):
        return Refusal(
            guard="G-ETASK-INPUT",
            message=(
                "A due date must be a real ISO-8601 date in YYYY-MM-DD form "
                "(e.g. 2026-10-02)."
            ),
            http_status=400,
            help_topic="HT-ETASK-02",
        )
    return None


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


router = Router()


# ---- T-1 create-task --------------------------------------------------------


@router.add("POST", "/engineering/tasks")
def create_task(request: Request) -> Response:
    """T-1 create-task — POST /engineering/tasks."""
    body = request.json or {}
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return _refusal(
            Refusal(
                guard="G-ETASK-AUTH",
                message="An authenticated actor is required.",
                http_status=401,
                help_topic="HT-ETASK-01",
            )
        )

    title = body.get("title")
    if not title:
        return _refusal(
            Refusal(
                guard="G-ETASK-INPUT",
                message="A title is required.",
                http_status=400,
                help_topic="HT-ETASK-01",
            )
        )
    task_type = body.get("task_type")
    if not task_type:
        return _refusal(
            Refusal(
                guard="G-ETASK-INPUT",
                message="A task type is required.",
                http_status=400,
                help_topic="HT-ETASK-01",
            )
        )
    source = body.get("source")
    if not source:
        return _refusal(
            Refusal(
                guard="G-ETASK-INPUT",
                message="A source is required (manual, accepted-proposal, migrated).",
                http_status=400,
                help_topic="HT-ETASK-01",
            )
        )

    part_ref = body.get("part_ref")
    work_order_ref = body.get("work_order_ref")
    project_ref = body.get("project_ref")
    due_date = body.get("due_date")
    client_request_id = body.get("client_request_id") or request.headers.get(
        "X-Client-Request-Id"
    )

    # 0. Strict due-date format (Finding: validation). G-ETASK-02 still
    #    handles "missing or empty" with a 409; the format check
    #    refuses a non-ISO value with a 400 so the database never
    #    sees garbage.
    if (refusal := _due_date_or_refusal(due_date)) is not None:
        return _refusal(refusal)

    # 1. ITAR fail-closed (G-ETASK-06) — must be checked before any other
    #    write so we never reveal that a controlled part exists. The
    #    refusal body is generic (see ``_ITAR_GENERIC_REFUSAL``).
    itar_refusal = _resolve_part_ref(actor, part_ref)
    if itar_refusal is not None:
        return _refusal(itar_refusal)

    # 2. Anchor (G-ETASK-01).
    if (refusal := check_anchor(part_ref, work_order_ref)) is not None:
        return _refusal(refusal)

    # 3. Due date (G-ETASK-02) — derived from the project timeline if
    #    the caller did not pass one.
    if not due_date and project_ref:
        due_date = derive_due_date(project_ref)
    if (refusal := check_due_date(due_date)) is not None:
        return _refusal(refusal)

    # 4. Idempotency: a repeat client_request_id with the same body
    #    returns the original task; with a different body, the slice
    #    refuses (the client has tried to use the same id for a
    #    different request, which is a programming error).
    request_hash = hash_request_body(body) if client_request_id else None
    sess = session()
    sess.begin()
    try:
        if client_request_id:
            existing = lookup_create_idempotency(sess, client_request_id)
            if existing:
                task = get_task(sess, existing)
                if task is not None:
                    # Verify body hash matches. If the mapping existed
                    # but the body differs, the client has used the
                    # same key for two different requests — refuse.
                    stored_hash = sess.execute(
                        "SELECT request_hash FROM engineering_task_idempotency "
                        "WHERE client_request_id = ?",
                        (client_request_id,),
                    ).fetchone()
                    if (
                        stored_hash is not None
                        and stored_hash["request_hash"] is not None
                        and stored_hash["request_hash"] != request_hash
                    ):
                        sess.rollback()
                        return _refusal(
                            Refusal(
                                guard="G-ETASK-INPUT",
                                message=(
                                    "client_request_id was reused with a "
                                    "different request body."
                                ),
                                http_status=409,
                                help_topic="HT-ETASK-01",
                            )
                        )
                    sess.commit()
                    return Response(
                        status=201,
                        body=_serialize_task(task, actor),
                    )

        task = EngineeringTask(
            task_id=str(uuid.uuid4()),
            title=title,
            description=body.get("description"),
            task_type=task_type,
            part_ref=part_ref,
            work_order_ref=work_order_ref,
            project_ref=project_ref,
            owner=body.get("owner"),
            state="open",
            due_date=due_date,
            capacity_estimate=body.get("capacity_estimate"),
            source=source,
            proposal_ref=body.get("proposal_ref"),
            created_at=_now(),
            created_by=actor.actor,
            updated_at=_now(),
        )
        insert_task(sess, task)
        write_create_audit(sess, task.task_id, actor.actor)
        if client_request_id:
            # Store the hash alongside the mapping so a future
            # mismatched reuse is detected.
            sess.execute(
                "INSERT OR IGNORE INTO engineering_task_idempotency "
                "(client_request_id, task_id, at, request_hash) "
                "VALUES (?, ?, ?, ?)",
                (client_request_id, task.task_id, _now(), request_hash),
            )
        sess.commit()
    except Exception:
        sess.rollback()
        raise

    return Response(status=201, body=_serialize_task(task, actor))


# ---- T-2 assign-task --------------------------------------------------------


@router.add("POST", "/engineering/tasks/{id}/assign")
def assign_task(request: Request) -> Response:
    """T-2 assign-task — POST /engineering/tasks/{id}/assign."""
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return _refusal(
            Refusal(
                guard="G-ETASK-AUTH",
                message="An authenticated actor is required.",
                http_status=401,
                help_topic="HT-ETASK-01",
            )
        )

    body = request.json or {}
    owner = body.get("owner")
    if not owner:
        return _refusal(
            Refusal(
                guard="G-ETASK-INPUT",
                message="An owner is required.",
                http_status=400,
                help_topic="HT-ETASK-01",
            )
        )

    sess = session()
    sess.begin()
    try:
        task = get_task(sess, request.path_params["id"])
        if task is None:
            sess.rollback()
            return Response(status=404, body={"error": "task not found"})

        # G-ETASK-06 — generic refusal so the caller cannot tell
        # whether the part is controlled.
        if _resolve_part_ref(actor, task.part_ref) is not None:
            sess.rollback()
            return _refusal(_ITAR_GENERIC_REFUSAL)

        # T-2 idempotency is opt-in: the caller may pass an
        # ``Idempotency-Key`` header (or ``idempotency_key`` body
        # field) to make the call a no-op on a repeat in the same
        # second. Without a key, the call is independent (matches
        # the audit test's expectation that every transition writes
        # an audit row).
        idem_key = (
            request.headers.get("Idempotency-Key")
            or (body.get("idempotency_key") if isinstance(body, dict) else None)
        )
        if idem_key:
            t2k = t2_key(task.task_id, owner, idem_key)
            if not assign_seen(sess, t2k):
                sess.commit()
                task = get_task(sess, task.task_id)
                return Response(status=200, body=_serialize_task(task, actor))

        task.owner = owner
        update_task_fields(sess, task.task_id, {"owner": owner}, _now())
        write_assign_audit(sess, task.task_id, actor.actor, owner)
        sess.commit()
    except Exception:
        sess.rollback()
        raise

    task = get_task(sess, request.path_params["id"])
    return Response(status=200, body=_serialize_task(task, actor))


# ---- T-3 transition-task ----------------------------------------------------


@router.add("POST", "/engineering/tasks/{id}/transition")
def transition_task(request: Request) -> Response:
    """T-3 transition-task — POST /engineering/tasks/{id}/transition."""
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return _refusal(
            Refusal(
                guard="G-ETASK-AUTH",
                message="An authenticated actor is required.",
                http_status=401,
                help_topic="HT-ETASK-01",
            )
        )

    body = request.json or {}
    to_state = body.get("to_state")
    reason = body.get("reason")
    if to_state not in STATES:
        return _refusal(
            Refusal(
                guard="G-ETASK-INPUT",
                message=f"Unknown target state {to_state!r}.",
                http_status=400,
                help_topic="HT-ETASK-05",
            )
        )

    sess = session()
    sess.begin()
    try:
        task = get_task(sess, request.path_params["id"])
        if task is None:
            sess.rollback()
            return Response(status=404, body={"error": "task not found"})

        # ITAR gate on the read of the existing task — generic
        # refusal so a non-US-person cannot drive a controlled task
        # through a transition.
        if _resolve_part_ref(actor, task.part_ref) is not None:
            sess.rollback()
            return _refusal(_ITAR_GENERIC_REFUSAL)

        from_state = task.state

        # T-3 idempotency is opt-in via an Idempotency-Key header or
        # ``idempotency_key`` body field. The key is checked BEFORE
        # the lifecycle validation so a repeat of the same call is a
        # 200 no-op regardless of intervening state changes (e.g. a
        # second open->in_progress after the first already moved the
        # task to in_progress). The key is
        # ``(task_id, to_state, key, at-second)`` — a different
        # client_key produces a different key, so two unrelated
        # callers don't collide.
        idem_key = (
            request.headers.get("Idempotency-Key")
            or (body.get("idempotency_key") if isinstance(body, dict) else None)
        )
        if idem_key:
            t3k = t3_key(task.task_id, to_state, idem_key)
            if not transition_seen(sess, t3k):
                sess.commit()
                task = get_task(sess, task.task_id)
                return Response(status=200, body=_serialize_task(task, actor))

        has_owner = bool(task.owner)
        refusal = check_transition(from_state, to_state, has_owner, reason)
        if refusal is not None:
            sess.rollback()
            return _refusal(refusal)

        # Apply the transition's side effects.
        task.state = to_state
        updates: Dict[str, Any] = {"state": to_state}
        now = _now()
        if to_state == "blocked":
            task.blocked_reason = reason
            updates["blocked_reason"] = reason
        elif from_state == "blocked" and to_state == "in_progress":
            task.blocked_reason = None
            updates["blocked_reason"] = None
        if to_state == "cancelled":
            task.cancelled_reason = reason
            updates["cancelled_reason"] = reason
        if to_state == "done":
            task.completed_at = now
            updates["completed_at"] = now
        else:
            # moving away from done is not allowed by the table, but if
            # it ever happens we clear completed_at.
            if from_state == "done":
                task.completed_at = None
                updates["completed_at"] = None
        updates["updated_at"] = now
        update_task_fields(sess, task.task_id, updates, now)
        write_transition_audit(sess, task.task_id, actor.actor, from_state, to_state, reason)
        sess.commit()
    except Exception:
        sess.rollback()
        raise

    task = get_task(sess, request.path_params["id"])
    return Response(status=200, body=_serialize_task(task, actor))


# ---- T-4 edit-task ----------------------------------------------------------


@router.add("PUT", "/engineering/tasks/{id}")
def edit_task(request: Request) -> Response:
    """T-4 edit-task — PUT /engineering/tasks/{id}."""
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return _refusal(
            Refusal(
                guard="G-ETASK-AUTH",
                message="An authenticated actor is required.",
                http_status=401,
                help_topic="HT-ETASK-01",
            )
        )

    body = request.json or {}

    # Strict due-date format check, if the body mentions a due_date.
    if "due_date" in body:
        if (refusal := _due_date_or_refusal(body["due_date"])) is not None:
            return _refusal(refusal)

    sess = session()
    sess.begin()
    try:
        task = get_task(sess, request.path_params["id"])
        if task is None:
            sess.rollback()
            return Response(status=404, body={"error": "task not found"})

        # ITAR gate on the read of the existing task — generic
        # refusal so the caller cannot tell whether the part is
        # controlled.
        if _resolve_part_ref(actor, task.part_ref) is not None:
            sess.rollback()
            return _refusal(_ITAR_GENERIC_REFUSAL)

        # Terminal-immutable (AC-EDIT-02).
        if (refusal := check_terminal_immutable(task.state)) is not None:
            sess.rollback()
            return _refusal(refusal)

        # Build the set of fields that actually change.
        changes: Dict[str, Any] = {}
        for field in EDITABLE_FIELDS:
            if field in body:
                changes[field] = body[field]

        # If the part or WO is being changed, re-check G-ETASK-01.
        if "part_ref" in changes or "work_order_ref" in changes:
            new_part = changes.get("part_ref", task.part_ref)
            new_wo = changes.get("work_order_ref", task.work_order_ref)
            if (refusal := check_anchor(new_part, new_wo)) is not None:
                sess.rollback()
                return _refusal(refusal)
            # If the part is being changed to a controlled part, re-
            # check G-ETASK-06 against the new part_ref — generic
            # refusal.
            if _resolve_part_ref(actor, new_part) is not None:
                sess.rollback()
                return _refusal(_ITAR_GENERIC_REFUSAL)

        # If the due date is being changed, re-check G-ETASK-02.
        if "due_date" in changes:
            if (refusal := check_due_date(changes["due_date"])) is not None:
                sess.rollback()
                return _refusal(refusal)
        # If the project is being changed and due_date is not, derive.
        elif "project_ref" in changes and "due_date" not in body:
            new_due = derive_due_date(changes["project_ref"])
            if new_due is not None and task.due_date != new_due:
                changes["due_date"] = new_due

        # T-4 idempotency is opt-in via Idempotency-Key. Without a
        # key, each PUT writes one audit row per changed field (the
        # current audit test relies on this). With a key, a repeat
        # edit of the same field in the same second is a no-op.
        idem_key = (
            request.headers.get("Idempotency-Key")
            or (body.get("idempotency_key") if isinstance(body, dict) else None)
        )
        now = _now()
        if changes:
            for field, new_value in changes.items():
                if idem_key:
                    t4k = t4_key(task.task_id, field, idem_key)
                    if not edit_seen(sess, t4k):
                        # Repeat — skip this field's mutation. The
                        # current value in the DB is already the
                        # value from the first call, so no audit
                        # row is needed.
                        continue
                old_value = getattr(task, field)
                update_task_fields(
                    sess, task.task_id, {field: new_value}, now
                )
                write_edit_audit(sess, task.task_id, actor.actor, field, old_value, new_value)
        sess.commit()
    except Exception:
        sess.rollback()
        raise

    task = get_task(sess, request.path_params["id"])
    return Response(status=200, body=_serialize_task(task, actor))


# ---- Reads ------------------------------------------------------------------


@router.add("GET", "/engineering/tasks")
def list_tasks_route(request: Request) -> Response:
    """GET /engineering/tasks — list with optional filters (AC-LIST-01)."""
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return Response(
            status=200,
            body={"tasks": []},
        )
    q = request.query
    today = q.get("today")
    rows = list_tasks(
        session(),
        owner=q.get("owner"),
        part=q.get("part"),
        wo=q.get("wo"),
        project=q.get("project"),
        state=q.get("state"),
        overdue=q.get("overdue"),
        today=today,
    )
    out: List[Dict[str, Any]] = []
    for task in rows:
        out.append(_serialize_task(task, actor))
    return Response(status=200, body={"tasks": out})


@router.add("GET", "/engineering/tasks/{id}")
def get_task_route(request: Request) -> Response:
    """GET /engineering/tasks/{id} — read with audit trail."""
    actor = from_request(request)
    if actor is None or actor.role == "unknown":
        return Response(status=404, body={"error": "task not found"})

    sess = session()
    task = get_task(sess, request.path_params["id"])
    if task is None:
        return Response(status=404, body={"error": "task not found"})

    redacted = is_redacted(actor.us_person, part_itar_state(task.part_ref))
    body: Dict[str, Any] = {"task": _serialize_task(task, actor)}
    if not redacted:
        audit_rows = list_audit(sess, task.task_id)
        body["audit"] = [r.to_dict() for r in audit_rows]
    return Response(status=200, body=body)


__all__ = ["router"]
