"""HTML screens for the engineering task entity (S-1, S-2).

The screens render with Jinja2 from the templates in
``app/templates/``. They reuse the same guards, services and audit
writer as the JSON API — a refactor that changes the lifecycle
behaviour lands in one place.

* S-1 task detail — ``GET /engineering/tasks/{id}/detail`` (HTML).
  Renders the task with the Next-Action block, only-valid transition
  buttons (via ``state_machine.reasons_for``), the audit trail, and
  the help-topic links for any guard message on the page.
* S-2 task list — ``GET /engineering/tasks/list`` (HTML). Renders the
  same filters the JSON API accepts; the overdue flag is set with an
  icon and ``aria-label="overdue"`` so the screen is not color-only.
"""
from __future__ import annotations

import os
from datetime import date
from typing import Any, Dict, List, Optional

import jinja2

from app.db import session
from app.httpd import Request, Response, Router
from app.models.engineering_task import (
    EngineeringTask,
    get_task,
    list_audit,
    list_tasks,
)
from app.services.actor import from_request
from app.services.guards import is_redacted
from app.services.help import get as get_help_topic
from app.services.itar import part_itar_state
from app.services.state_machine import reasons_for


# ---------------------------------------------------------------------------
# Jinja2 environment
# ---------------------------------------------------------------------------


_TEMPLATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates"
)

_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(_TEMPLATE_DIR),
    autoescape=jinja2.select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _render(template_name: str, **context: Any) -> str:
    template = _jinja_env.get_template(template_name)
    return template.render(**context)


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


router = Router()


@router.add("GET", "/engineering/tasks/list")
def task_list(request: Request) -> Response:
    """S-2 task list."""
    actor = from_request(request)
    q = request.query
    today = q.get("today") or date.today().isoformat()
    rows = list_tasks(
        session(),
        owner=q.get("owner") or None,
        part=q.get("part") or None,
        wo=q.get("wo") or None,
        project=q.get("project") or None,
        state=q.get("state") or None,
        overdue=q.get("overdue") or None,
        today=today,
    )
    out: List[Dict[str, Any]] = []
    for task in rows:
        if is_redacted(actor.us_person, part_itar_state(task.part_ref)):
            out.append({"task": task.to_redacted_dict(), "redacted": True})
        else:
            out.append({"task": task.to_dict(), "redacted": False})
    html = _render(
        "engineering/task_list.html",
        actor=actor,
        rows=out,
        today=today,
        q=q,
    )
    return Response(status=200, body=html)


@router.add("GET", "/engineering/tasks/{id}/detail")
def task_detail(request: Request) -> Response:
    """S-1 task detail."""
    actor = from_request(request)
    sess = session()
    task = get_task(sess, request.path_params["id"])
    if task is None:
        return Response(status=404, body="<h1>Task not found</h1>")
    redacted = is_redacted(actor.us_person, part_itar_state(task.part_ref))
    audit_rows: List[Dict[str, Any]] = []
    if not redacted:
        for r in list_audit(sess, task.task_id):
            audit_rows.append(r.to_dict())
    if redacted:
        body = task.to_redacted_dict()
    else:
        body = task.to_dict()
    help_anchor = get_help_topic("HT-ETASK-01")
    help_due = get_help_topic("HT-ETASK-02")
    help_audit = get_help_topic("HT-ETASK-06")
    reasons = reasons_for(task.state)
    html = _render(
        "engineering/task_detail.html",
        actor=actor,
        task=body,
        redacted=redacted,
        audit=audit_rows,
        today=date.today().isoformat(),
        reasons=reasons,
        help_anchor=help_anchor,
        help_due=help_due,
        help_audit=help_audit,
    )
    return Response(status=200, body=html)


@router.add("GET", "/")
def index(request: Request) -> Response:
    """Root — link to the task list and the new-task form."""
    return Response(
        status=200,
        body=(
            "<!doctype html><meta charset='utf-8'>"
            "<title>Engineering Task</title>"
            "<h1>Engineering Task</h1>"
            "<ul>"
            "<li><a href='/engineering/tasks/list'>Task list (S-2)</a></li>"
            "<li><a href='/engineering/tasks/new'>New task (T-1)</a></li>"
            "</ul>"
        ),
    )


@router.add("GET", "/engineering/tasks/new")
def new_task_form(request: Request) -> Response:
    """A minimal create form (POSTs to the JSON endpoint)."""
    return Response(
        status=200,
        body=(
            "<!doctype html><meta charset='utf-8'>"
            "<title>New task</title>"
            "<h1>New task</h1>"
            "<form method='post' action='/engineering/tasks' "
            "      enctype='application/json' "
            "      onsubmit='event.preventDefault(); "
            "              const f=event.target; "
            "              const body={"
            "                title:f.title.value,"
            "                task_type:f.task_type.value,"
            "                source:f.source.value,"
            "                part_ref:f.part_ref.value||null,"
            "                work_order_ref:f.work_order_ref.value||null,"
            "                project_ref:f.project_ref.value||null,"
            "                due_date:f.due_date.value||null,"
            "                owner:f.owner.value||null"
            "              };"
            "              fetch(\"/engineering/tasks\",{"
            "                method:\"POST\","
            "                headers:{\"Content-Type\":\"application/json\","
            "                         \"X-Actor\":f.actor.value,"
            "                         \"X-Us-Person\":f.us_person.value},"
            "                body:JSON.stringify(body)"
            "              }).then(r=>r.json().then(j=>"
            "                ({s:r.status, b:j})))"
            "              .then(({s,b})=>{"
            "                document.getElementById(\"out\").textContent ="
            "                  s+\" \"+JSON.stringify(b, null, 2);"
            "              });'>"
            "<label>Actor <input name='actor' value='mgr-1'></label><br>"
            "<label>US-person "
            "<select name='us_person'><option>true</option>"
            "<option>false</option></select></label><br>"
            "<label>Title <input name='title' value='Review drawing rev C'>"
            "</label><br>"
            "<label>Type <select name='task_type'>"
            "<option>drawing-review</option><option>pcr-authoring</option>"
            "<option>wi-authoring</option><option>ncr-disposition</option>"
            "<option>doc-control</option><option>risk-review</option>"
            "<option>other</option></select></label><br>"
            "<label>Part <input name='part_ref' value='PART-A1'></label><br>"
            "<label>WO <input name='work_order_ref'></label><br>"
            "<label>Project (PO) <input name='project_ref' value='PO-1001'>"
            "</label><br>"
            "<label>Due <input name='due_date' type='date' value='2026-10-02'>"
            "</label><br>"
            "<label>Owner <input name='owner' value='re-1'></label><br>"
            "<label>Source <select name='source'>"
            "<option>manual</option><option>accepted-proposal</option>"
            "<option>migrated</option></select></label><br>"
            "<button type='submit' class='primary' "
            "        style='min-height:44px'>Create</button>"
            "</form>"
            "<pre id='out' aria-live='polite'></pre>"
        ),
    )


__all__ = ["router"]
