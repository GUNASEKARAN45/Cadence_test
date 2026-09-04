"""HTTP routers for the engineering task entity.

Two routers live here:

* ``engineering.py`` — the JSON API: T-1, T-2, T-3, T-4, plus the list
  and detail reads. The routes return JSON on success and on refusal.
* ``screens.py`` — the HTML screens: S-1 task detail, S-2 task list.
  The screens render with Jinja2 from the templates in
  ``app/templates/``.

Both routers are mounted by ``app.main.make_app()``; tests call the
shared ``make_app()`` and hit it with ``http.client`` to keep the test
runtime free of pytest/httpx.
"""
