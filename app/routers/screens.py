"""HTML screens for the engineering task entity (S-1, S-2).

The screens render with the stdlib ``string.Template`` and a small
``html_escape`` helper — no third-party templating libraries, in line
with the packet's "no new libraries" rule (SPEC §5(c)). The same
guards, services and audit writer as the JSON API back the screens:
a refactor that changes the lifecycle behaviour lands in one place.

* S-1 task detail — ``GET /engineering/tasks/{id}/detail`` (HTML).
  Renders the task with the Next-Action block, only-valid transition
  buttons (via ``state_machine.reasons_for``), the audit trail, and
  the help-topic links for any guard message on the page.
* S-2 task list — ``GET /engineering/tasks/list`` (HTML). Renders the
  same filters the JSON API accepts; the overdue flag is set with an
  icon and ``aria-label="overdue"`` so the screen is not color-only.

Templates are stored on disk under ``app/templates/`` and rendered
through ``string.Template`` with ``$identifier`` placeholders. All
substituted values are HTML-escaped so user-supplied text cannot inject
markup. Where pre-rendered HTML needs to be inserted verbatim (e.g.
the row list, the redacted-task card, the audit block), the renderer
takes a key prefixed with ``_raw_`` and substitutes the value as-is.
"""
from __future__ import annotations

import os
from datetime import date
from html import escape as _html_escape
from string import Template
from typing import Any, Dict, List, Tuple

from app.db import session
from app.httpd import Request, Response, Router
from app.models.engineering_task import (
    EngineeringTask,
    get_task,
    list_audit,
    list_tasks,
)
from app.services.actor import from_request
from app.services.due_date import is_valid_iso_date, parse_iso_date
from app.services.guards import is_redacted
from app.services.help import get as get_help_topic
from app.services.itar import part_itar_state
from app.services.state_machine import reasons_for


# ---------------------------------------------------------------------------
# Template loader — stdlib string.Template, no third-party imports.
# ---------------------------------------------------------------------------


_TEMPLATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates"
)


def _load_template(rel_path: str) -> Template:
    """Read a template file from the templates dir and return a Template."""
    with open(os.path.join(_TEMPLATE_DIR, rel_path), "r", encoding="utf-8") as fh:
        return Template(fh.read())


def _render(rel_path: str, title: str, header: str, body: str) -> str:
    """Render the base layout with a body fragment.

    The base layout owns the ``$title``, ``$header`` and ``$body``
    placeholders. Screens fill the body with their inner HTML.
    """
    return _load_template("base.html").substitute(
        title=_html_escape(title),
        header=_html_escape(header),
        body=body,
    )


# ---------------------------------------------------------------------------
# Tiny template-side helpers — keep the templates declarative.
# ---------------------------------------------------------------------------


_OVERDUE_BADGE = '<span class="overdue" aria-label="overdue">overdue</span>'


def _state_badge(state: str) -> str:
    return (
        f'<span class="badge state-{_html_escape(state)}">'
        f'<span class="dot" aria-hidden="true"></span>'
        f'<span class="lbl">{_html_escape(state)}</span>'
        f'</span>'
    )


def _option(value: str, label: str, selected_value: str) -> str:
    """Render a <option> element, marking it selected when the value matches."""
    sel = " selected" if value == selected_value else ""
    return f'<option value="{_html_escape(value)}"{sel}>{_html_escape(label)}</option>'


def _is_overdue(due_date: str, today: str) -> bool:
    """Compare due date to today as proper dates, not strings.

    This is the template-side complement of the same predicate the
    JSON list / alerts use; without it a malformed ``due_date`` like
    "2026-13-99" lexically sorts before "2026-09-04" and shows up as
    "overdue". Parsing through ``parse_iso_date`` makes the comparison
    correct and refuses to mark a malformed date as overdue.
    """
    due = parse_iso_date(due_date)
    tod = parse_iso_date(today)
    if due is None or tod is None:
        return False
    return due < tod


def _audit_block_html(rows: List[Dict[str, Any]]) -> str:
    """Render the audit rows as small HTML fragments for the screen."""
    if not rows:
        return '<p class="derived">No audit rows yet.</p>'
    out: List[str] = []
    for a in rows:
        bits: List[str] = [
            f'<span>{_html_escape(str(a.get("at", "")))}</span>',
            f' <strong>{_html_escape(str(a.get("action", "")))}</strong>',
        ]
        if a.get("from_state"):
            bits.append(
                f' <span>{_html_escape(str(a["from_state"]))}'
                f' → {_html_escape(str(a.get("to_state", "")))}</span>'
            )
        if a.get("field_changed"):
            bits.append(
                f' <span>field={_html_escape(str(a["field_changed"]))}</span>'
            )
        if a.get("reason"):
            bits.append(
                f' <span>reason={_html_escape(str(a["reason"]))}</span>'
            )
        bits.append(
            f' <span>actor={_html_escape(str(a.get("actor", "")))}</span>'
        )
        out.append("<div>" + " · ".join(bits) + "</div>")
    return "\n".join(out)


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
    # Pre-compute the per-row HTML so the template stays declarative.
    rows_html: List[str] = []
    for task in rows:
        rows_html.append(_row_html(task, actor, today))
    rows_raw = "\n".join(rows_html) if rows_html else (
        '<tr><td colspan="5">No tasks match.</td></tr>'
    )
    body_html = _load_template("engineering/task_list.html").substitute(
        owner_value=_html_escape(q.get("owner") or ""),
        part_value=_html_escape(q.get("part") or ""),
        wo_value=_html_escape(q.get("wo") or ""),
        project_value=_html_escape(q.get("project") or ""),
        state_options_raw=_state_options(q.get("state") or ""),
        overdue_options_raw=_overdue_options(q.get("overdue") or ""),
        today=today,
        rows_html_raw=rows_raw,
    )
    return Response(
        status=200,
        body=_render(
            "engineering/task_list.html",
            title="Engineering Tasks",
            header="Engineering Tasks",
            body=body_html,
        ),
    )


def _state_options(selected: str) -> str:
    opts = [
        _option("", "(any)", selected),
        _option("open", "open", selected),
        _option("in_progress", "in_progress", selected),
        _option("blocked", "blocked", selected),
        _option("done", "done", selected),
        _option("cancelled", "cancelled", selected),
    ]
    return "\n".join(opts)


def _overdue_options(selected: str) -> str:
    opts = [
        _option("", "(any)", selected),
        _option("true", "overdue", selected),
    ]
    return "\n".join(opts)


def _row_html(task: EngineeringTask, actor: Any, today: str) -> str:
    redacted = is_redacted(actor.us_person, part_itar_state(task.part_ref))
    if redacted:
        cells = [
            "<td><em>(redacted — controlled part)</em></td>",
            "<td>—</td>",
            f"<td>{_html_escape(task.owner or '—')}</td>",
            f"<td>{_state_badge(task.state)}</td>",
            f"<td>{_html_escape(task.due_date)}</td>",
        ]
    else:
        overdue = _is_overdue(task.due_date, today)
        overdue_html = _OVERDUE_BADGE if overdue else ""
        anchor = (
            f"{_html_escape(task.part_ref or '')} "
            f"{_html_escape(task.work_order_ref or '')} "
            f"{_html_escape(task.project_ref or '')}"
        ).strip()
        cells = [
            (
                f"<td><a href=\"/engineering/tasks/{_html_escape(task.task_id)}/detail\">"
                f"{_html_escape(task.title)}</a></td>"
            ),
            f"<td>{anchor}</td>",
            f"<td>{_html_escape(task.owner or '—')}</td>",
            f"<td>{_state_badge(task.state)}</td>",
            f"<td>{_html_escape(task.due_date)} {overdue_html}</td>",
        ]
    return '<tr style="border-top:1px solid var(--line)">' + "".join(cells) + "</tr>"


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
    reasons_html = _reasons_buttons_html(reasons)
    audit_html = _audit_block_html(audit_rows)
    derived_from = (
        f'<span class="derived">derived from {_html_escape(task.project_ref)}</span>'
        if task.project_ref
        else ""
    )
    today_str = date.today().isoformat()
    overdue = _is_overdue(task.due_date, today_str)
    overdue_html = _OVERDUE_BADGE if overdue else ""
    capacity_html = (
        f'<div class="kv"><span class="k">Capacity (h)</span>'
        f'<span>{_html_escape(str(task.capacity_estimate))}</span></div>'
        if task.capacity_estimate is not None
        else ""
    )
    anchor_html = _anchor_html(task)
    today = today_str
    next_action_html = _next_action_html(task, redacted, reasons)

    if redacted:
        redacted_card = (
            '<p class="err">This task is on a controlled part and is hidden from non-US-persons.</p>'
            f'<div class="kv"><span class="k">State</span><span>{_html_escape(task.state)}</span></div>'
            f'<div class="kv"><span class="k">Due</span><span>{_html_escape(task.due_date)}</span></div>'
            f'<div class="kv"><span class="k">Owner</span><span>{_html_escape(task.owner or "—")}</span></div>'
        )
        lifecycle_card = ""
        audit_card = ""
    else:
        redacted_card = (
            f'<div class="kv"><span class="k">Title</span><span>{_html_escape(task.title)}</span></div>'
            f'<div class="kv"><span class="k">Type</span><span>{_html_escape(task.task_type)}</span></div>'
            f'<div class="kv"><span class="k">Anchor</span><span>{anchor_html}</span></div>'
            f'<p class="help">Why a part or work order? <a href="#{_html_escape(help_anchor.topic_id)}">{_html_escape(help_anchor.topic_id)}</a></p>'
            f'<div class="kv"><span class="k">Owner</span><span>{_html_escape(task.owner or "—")}</span></div>'
            f'<div class="kv"><span class="k">Due</span>'
            f'<span>{_html_escape(task.due_date)} {derived_from} {overdue_html}</span>'
            f'</div>'
            f'<p class="help">Where the due date comes from: <a href="#{_html_escape(help_due.topic_id)}">{_html_escape(help_due.topic_id)}</a></p>'
            f"{capacity_html}"
        )
        lifecycle_card = (
            '<div class="card">'
            '<h2>Lifecycle — only valid moves are offered</h2>'
            f'<div class="actions">{reasons_html}</div>'
            '</div>'
        )
        audit_card = (
            '<div class="card">'
            '<h2>Audit trail (append-only)</h2>'
            f'<div class="audit" aria-live="polite">{audit_html}</div>'
            f'<p class="help" id="{_html_escape(help_audit.topic_id)}">'
            f'{_html_escape(help_audit.goal)} — {_html_escape(help_audit.confusion)} ({_html_escape(help_audit.topic_id)})'
            '</p>'
            '</div>'
        )
    body_html = _load_template("engineering/task_detail.html").substitute(
        redacted_card_raw=redacted_card,
        lifecycle_card_raw=lifecycle_card,
        audit_card_raw=audit_card,
        next_action_html_raw=next_action_html,
    )
    return Response(
        status=200,
        body=_render(
            "engineering/task_detail.html",
            title=f"Engineering Task · {body.get('task_id', '')}",
            header=f'Engineering Task · <code>{_html_escape(body.get("task_id", ""))}</code> {_state_badge(body.get("state", ""))}',
            body=body_html,
        ),
    )


def _anchor_html(task: EngineeringTask) -> str:
    parts: List[str] = []
    if task.part_ref:
        parts.append(f"part: {_html_escape(task.part_ref)}")
    if task.work_order_ref:
        parts.append(f" · WO: {_html_escape(task.work_order_ref)}")
    if task.project_ref:
        parts.append(f" · PO: {_html_escape(task.project_ref)}")
    return "".join(parts) if parts else "—"


def _reasons_buttons_html(reasons: List[Tuple[str, str]]) -> str:
    if not reasons:
        return '<p class="derived">No further transitions from this state.</p>'
    bits = []
    for to_state, label in reasons:
        bits.append(
            f'<button>{_html_escape(str(label))} → {_html_escape(str(to_state))}</button>'
        )
    return "\n".join(bits)


def _next_action_html(task: EngineeringTask, redacted: bool, reasons: List[Tuple[str, str]]) -> str:
    if redacted:
        return '<p class="err">Redacted — see G-ETASK-06.</p>'
    bits = [
        f'<strong>{_html_escape(task.title)}</strong><br>',
        f'<span class="derived">state: {_html_escape(task.state)}'
        f' · due: {_html_escape(task.due_date)}</span>',
    ]
    if reasons:
        bits.append('<p class="help">Suggested next step: pick one of the valid transitions on the left.</p>')
    return '<div class="na">' + "".join(bits) + "</div>"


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
