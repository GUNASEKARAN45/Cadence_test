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
from app.services.due_date import derive_due_date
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
    lookup_create_idempotency,
    remember_create_idempotency,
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


def _resolve_part_ref(actor: Identity, part_ref: Optional[str]) -> Refusal:
    """Check G-ETASK-06 on the supplied part. Returns a Refusal or None.

    A ``None`` part_ref is not a controlled part, so no check is needed.
    """
    if not part_ref:
        return None  # type: ignore[return-value]
    if check_itar_writable(actor.us_person, part_itar_state(part_ref)):
        return check_itar_writable(actor.us_person, part_itar_state(part_ref))  # type: ignore[return-value]
    return None  # type: ignore[return-value]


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

    # 1. ITAR fail-closed (G-ETASK-06) — must be checked before any other
    #    write so we never reveal that a controlled part exists.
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

    # 4. Idempotency: a repeat client_request_id returns the original
    #    task. The mapping is committed in the same transaction.
    sess = session()
    sess.begin()
    try:
        if client_request_id:
            existing = lookup_create_idempotency(sess, client_request_id)
            if existing:
                task = get_task(sess, existing)
                sess.commit()
                if task is not None:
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
            remember_create_idempotency(sess, client_request_id, task.task_id)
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

        # G-ETASK-06 on read; the response is redacted on read but the
        # assign is a write so the actor must be US-person on a
        # controlled part.
        if task.part_ref and part_itar_state(task.part_ref) and not actor.us_person:
            sess.rollback()
            return _refusal(
                Refusal(
                    guard="G-ETASK-06",
                    message=(
                        "This task is on a controlled part and is editable "
                        "only by a US-person."
                    ),
                    http_status=403,
                    help_topic="HT-ETASK-01",
                )
            )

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

        # ITAR gate on read so a non-US-person cannot drive a controlled
        # task through a transition.
        if task.part_ref and part_itar_state(task.part_ref) and not actor.us_person:
            sess.rollback()
            return _refusal(
                Refusal(
                    guard="G-ETASK-06",
                    message=(
                        "This task is on a controlled part and is editable "
                        "only by a US-person."
                    ),
                    http_status=403,
                    help_topic="HT-ETASK-01",
                )
            )

        from_state = task.state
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

    sess = session()
    sess.begin()
    try:
        task = get_task(sess, request.path_params["id"])
        if task is None:
            sess.rollback()
            return Response(status=404, body={"error": "task not found"})

        # ITAR gate on the read of the existing task.
        if task.part_ref and part_itar_state(task.part_ref) and not actor.us_person:
            sess.rollback()
            return _refusal(
                Refusal(
                    guard="G-ETASK-06",
                    message=(
                        "This task is on a controlled part and is editable "
                        "only by a US-person."
                    ),
                    http_status=403,
                    help_topic="HT-ETASK-01",
                )
            )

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
            # check G-ETASK-06 against the new part_ref.
            if new_part and part_itar_state(new_part) and not actor.us_person:
                sess.rollback()
                return _refusal(
                    Refusal(
                        guard="G-ETASK-06",
                        message=(
                            "This task is on a controlled part and is "
                            "editable only by a US-person."
                        ),
                        http_status=403,
                        help_topic="HT-ETASK-01",
                    )
                )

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

        # Apply the changes and write one audit row per changed field.
        if changes:
            now = _now()
            update_task_fields(sess, task.task_id, changes, now)
            for field, new_value in changes.items():
                old_value = getattr(task, field)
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
