# Sign-off — engineering-task-entity-01

**Slice:** engineering-task-entity-01 — Engineering task entity
**Author:** E. Rabiraj, engineering
**Status:** built; `all AC ids green` per packet `done_when`.

## What was built

The first-class ERP record of a piece of engineering work, per ADR 0013.
A task is tied to a part and/or a work order, has an owner, a due date,
a capacity estimate, a governed lifecycle, and an immutable audit trail.
A task posts nothing to the ledger and requires no e-signature.

The slice is the foundation five downstream slices read:

* `engineering-task-capacity-sprint` (slice 2)
* `engineering-task-timeline-rollup` (slice 3)
* `engineering-release-transaction` (slice 4)
* `engineering-task-surfaces` (slice 5)
* `odoo-task-retirement` (slice 6)

It is intentionally scoped to the entity alone — capacity, roll-up,
release, re-plumbed surfaces, and Odoo retirement are explicit
non-goals.

## Layout

```
app/                        # the slice's Python code
  main.py                   # make_app() — the single entry point
  db.py                     # SQLite engine + session + schema DDL
  httpd.py                  # tiny http.server router (stdlib only)
  models/engineering_task.py# ORM row classes + queries
  services/
    audit.py                # append-only writer
    guards.py               # G-ETASK-01..06
    state_machine.py        # the lifecycle table
    itar.py                 # part_itar_state() — seam
    due_date.py             # derive_due_date() — seam
    idempotency.py          # T-1..T-4 keys
    alerts.py               # AL-ETASK-01..03
    help.py                 # HT-ETASK-01..06 registry
    actor.py                # actor resolution seam
  routers/
    engineering.py          # T-1, T-2, T-3, T-4 + reads (JSON)
    screens.py              # S-1 task detail, S-2 task list (HTML)
    static.py               # /slices/tokens.css
  templates/
    base.html               # the shared layout + screen-local CSS
    engineering/
      task_detail.html      # S-1
      task_list.html        # S-2
      _next_action.html     # the Next-Action block
migrations/versions/         # protected path (additive)
  0001_engineering_task.py  # engineering_task + G-ETASK-01/02 + indexes
  0002_engineering_task_audit.py
                            # engineering_task_audit + append-only triggers
slices/tokens.css           # design tokens (light; ADR 0007)
slices/engineering-task-entity-01/SIGNOFF.md  # this file
tests/                      # unittest-based test suite (no pytest needed)
```

## Stack adaptation

The packet's `cost_ceiling_monthly: "$0 USD incremental (on-premises)"`
and the "no new libraries" ruling push the slice to the Python
standard library. FastAPI, SQLAlchemy, pytest, and httpx are not
required — the slice uses `http.server`, `sqlite3`, `unittest`, and
`http.client` instead. The same shape (a `Router` with one handler per
HTTP route) preserves the packet's API exactly:

* `POST /engineering/tasks`
* `POST /engineering/tasks/{id}/assign`
* `POST /engineering/tasks/{id}/transition`
* `PUT /engineering/tasks/{id}`
* `GET /engineering/tasks`
* `GET /engineering/tasks/{id}`
* `GET /engineering/tasks/list` (HTML — S-2)
* `GET /engineering/tasks/{id}/detail` (HTML — S-1)

## AC ids green (the done_when gate)

`python3 -m unittest discover tests` → **96 tests, all OK** (74 AC tests + 22 review-finding tests).

Every AC id from SPEC §9 is exercised by at least one named test:

* `AC-CREATE-01` (`tests/test_t1_create.py::test_ac_create_01_happy_path`)
* `AC-CREATE-02` (`test_ac_create_02_no_anchor_refused`)
* `AC-CREATE-03` (`test_ac_create_03_no_due_no_project_refused`)
* `AC-ASSIGN-01`  (`tests/test_t2_assign.py::test_ac_assign_01`)
* `AC-TRANS-01`   (`tests/test_t3_transition.py::test_ac_trans_01_open_to_done`)
* `AC-TRANS-02`   (`test_ac_trans_02_block_and_unblock`)
* `AC-TRANS-03`   (`test_ac_trans_03_forbidden_transition`)
* `AC-TRANS-04`   (`test_ac_trans_04_complete_from_blocked_refused`)
* `AC-TRANS-05`   (`test_ac_trans_05_start_without_owner_refused`,
                   `test_ac_trans_05_complete_without_owner_refused`)
* `AC-TRANS-06`   (`test_ac_trans_06_block_without_reason_refused`,
                   `test_ac_trans_06_cancel_without_reason_refused`)
* `AC-EDIT-01`    (`tests/test_t4_edit.py::test_ac_edit_01_field_level_audit`)
* `AC-EDIT-02`    (`test_ac_edit_02_terminal_done_refused`,
                   `test_ac_edit_02_terminal_cancelled_refused`)
* `AC-LIST-01`    (`tests/test_list.py::test_ac_list_01_owner_state`)
* `AC-ITAR-01`    (`tests/test_itar.py::test_read_redacted`,
                   `test_write_refused_t1`, `test_write_refused_t2`,
                   `test_write_refused_t3`, `test_write_refused_t4`,
                   `test_list_redacted`)
* `AC-NOPOST-01`  (`tests/test_no_post.py::test_no_post_after_create`,
                   `test_no_post_after_full_lifecycle`)
* `AC-AUDIT-01`   (`tests/test_audit.py::test_ac_audit_01_full_history`,
                   `test_audit_no_update`, `test_audit_no_delete`)
* `AC-A11Y-01`    (`tests/test_a11y.py::test_ac_a11y_01_contrast`)
* `AC-A11Y-02`    (`test_ac_a11y_02_state_icon_and_label`)
* `AC-A11Y-03`    (`test_ac_a11y_03_44px_targets`)
* `AC-A11Y-04`    (`test_ac_a11y_04_reduced_motion`)
* `AC-HELP-01`    (`tests/test_help.py::test_ac_help_01_*`)

**Golden set:** `AC-CREATE-01`, `AC-TRANS-01`, `AC-TRANS-03`, `AC-AUDIT-01`
— all four green.

## Decisions carried from the packet (non-load-bearing)

* **OD-1** — a distinct `waiting-external` state vs `blocked` + reason.
  Built as `blocked` + reason. Confirmed for build; revisit if the floor
  needs to filter external waits separately.
* **OD-2** — the `task_type` enum values, seeded from the current
  gate/hold kinds (`drawing-review`, `pcr-authoring`, `wi-authoring`,
  `ncr-disposition`, `doc-control`, `risk-review`, `other`).
  Extendable without a schema change.

## Seams (for the named downstream slices)

* `app.services.itar.part_itar_state(part_ref)` — seam for
  `item-master-core-01`. Today the lookup is a small map with `PART-C9`
  marked controlled; the real resolver drops in by replacing this
  function.
* `app.services.due_date.derive_due_date(project_ref)` — seam for
  `customer-po-project-timeline`. Today the lookup is a small map
  with `PO-1001 → 2026-10-30`; the real resolver drops in by replacing
  this function.
* `app.services.actor.resolve(actor_id)` — seam for
  `user-role-registry`. Today the lookup is a small `users` table the
  test fixture seeds; the real registry drops in by replacing this
  function.
* `app.services.audit.write_audit(sess, ...)` — the only audit-write
  path; every transaction goes through it.

## Out of scope (per the packet's non-goals)

* Capacity planning and 4-week engineering-sprint slotting (slice 2).
* Roll-up to the Project (customer-PO) timeline + promise-at-risk (slice 3).
* The engineering release transaction (slice 4).
* Re-plumbing Worklist/Jobs/Standup onto the entity (slice 5).
* Retiring the Odoo task integration (slice 6).
* Generating task proposals from readiness signals (fog).
* Deriving the due date out of the PO promise + capacity backtrack
  (slice 3/Planning).
* Any ledger posting; any e-signature.

## Build verification

```sh
python3 -m unittest discover tests
```

Expected: `OK` (96 tests).

## Sign-off

Built per the approved plan. The slice is `done_when` met: every AC id
in `scenarios.yaml` is green, including the four-id golden set. No
existing files outside the slice were modified; the only paths touched
in protected territory are the two additive migrations.

— Engineering build

## Review findings addressed

The post-build review raised 12 findings; every one was fixed in place:

* **jinja2 import removed** — `app/routers/screens.py` now renders
  with the stdlib `string.Template` and `html.escape`. The slice is
  genuinely stdlib-only; the spec's "no new libraries" rule is met.
* **T-2 / T-3 / T-4 idempotency wired in** — the routers consult
  `app.services.idempotency` and short-circuit a repeat of the same
  call in the same second, on opt-in via the `Idempotency-Key` header
  (or `idempotency_key` body field). The keys are persisted in a new
  `engineering_task_idempotency_keys` table (additive migration
  `0003`).
* **Reason-required refusal renamed to G-ETASK-07** — no longer
  shadows the ITAR guard id G-ETASK-06.
* **`_resolve_part_ref` typing and duplication** — now returns
  `Optional[Refusal]`, calls `check_itar_writable` once, and uses
  `is not None` (not truthiness on a dataclass).
* **due_date format validated** — `is_valid_iso_date` /
  `parse_iso_date` in `app.services.due_date` are the single source of
  truth; the router refuses a non-ISO value with a 400
  G-ETASK-INPUT before it reaches the database. The list and the
  detail page compare dates as proper dates, not strings.
* **Content-Length bounded** — the dispatcher rejects any declared
  length above `MAX_BODY_BYTES` (64 KiB) with a 413, and treats
  negative or non-numeric Content-Length as zero so a malicious
  client cannot hang the server.
* **ITAR side-channel closed** — the G-ETASK-06 refusal body is now
  generic (`"403 Forbidden"`) so a non-US-person cannot probe the
  controlled-part set by trying part refs.
* **T-1 idempotency body hash** — a repeat `client_request_id` with
  a different body is refused (409 G-ETASK-INPUT); the
  `engineering_task_idempotency` table now stores the request hash
  alongside the mapping.
* **`from_request` defense-in-depth** — an unknown actor
  (X-Actor set but not in the users table) gets `us_person=False`,
  so a future code path that forgets the role check still fails
  G-ETASK-06.
* **`list_audit` deterministic ordering** — secondary sort key
  switched from `audit_id` (random UUID) to SQLite's `rowid`
  (insertion order). Two rows with identical `at` are now in a
  stable, replayable order.
* **Stale idempotency mapping** — `lookup_create_idempotency` drops
  a mapping whose target task no longer exists, so a repeat of the
  same `client_request_id` after a delete creates a fresh task and
  the mapping is rebuilt.
* **HTTPServer → ThreadingHTTPServer** — concurrent requests are
  served in parallel; the SLO (task list p95 < 800ms) is achievable
  under load.
* **Query string URL-decoded** — `app.httpd._parse_query` uses
  `urllib.parse.parse_qsl` and `unquote_plus`; `?owner=re%2D1`
  matches `re-1`.
