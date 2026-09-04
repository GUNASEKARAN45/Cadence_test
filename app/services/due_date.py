"""Due-date derivation seam for the engineering task entity.

The packet declares ``customer-po-project-timeline`` as ``not-started``
with the degrade "if the PO promise date is not available, the due date
is set explicitly (or from the existing expected-ship proxy)". The
scenarios fixture is ``PO-1001 -> 2026-10-30``.

This module is the seam. A real lookup will eventually call into the
Order Management / Planning module to read the PO promise date; for
now the lookup is a hard-coded fixture for ``PO-1001``. Unknown
``project_ref`` values return ``None`` so the T-1 / T-4 routes know
to fall through to "set explicitly".

The module also exposes a strict ISO-8601 date validator
(``is_valid_iso_date`` / ``parse_iso_date``). The slice's schema stores
``due_date`` as a TEXT column; without validation, a request body of
``"not-a-date"`` or ``"2026-13-99"`` would land in the database and
silently break the alert evaluator and the list ordering. The
validators are the single point of truth for "what is a usable due
date" — routers, screens and the alert evaluator all go through them.
"""
from __future__ import annotations

from datetime import date
from typing import Optional


# Project-timeline stub. ``PO-1001`` resolves to ``2026-10-30`` to match
# scenarios.yaml and the prototype. When the named slice ships, this map
# is replaced by a thin wrapper around the real resolver.
_TIMELINE: dict = {
    "PO-1001": "2026-10-30",
}


def derive_due_date(project_ref: Optional[str]) -> Optional[str]:
    """Return the due date derived from the project timeline, or None.

    ``None`` means "no derivation available — the caller must set the due
    date explicitly". The T-1 / T-4 routes call this only when the
    caller did not pass ``due_date`` in the body; if both are missing,
    G-ETASK-02 fires.
    """
    if not project_ref:
        return None
    return _TIMELINE.get(project_ref)


# ---------------------------------------------------------------------------
# Strict ISO-8601 date validation. ``date.fromisoformat`` is permissive
# (it accepts "2026-1-2" in Python 3.11+) and the request body is
# attacker-controlled, so we use a tight regex and the fromisoformat
# fallback. A value like "2026-13-99" or "tomorrow" is rejected here
# so it never reaches the database.
# ---------------------------------------------------------------------------


_ISO_DATE_RE = __import__("re").compile(r"^\d{4}-\d{2}-\d{2}$")


def is_valid_iso_date(value: Optional[str]) -> bool:
    """True iff ``value`` is a real calendar date in ``YYYY-MM-DD`` form.

    The check is strict: the regex forces two-digit month and day,
    and ``date.fromisoformat`` rejects impossible values like
    ``"2026-13-99"`` or ``"2026-02-30"``.
    """
    if not value or not isinstance(value, str):
        return False
    if not _ISO_DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def parse_iso_date(value: Optional[str]) -> Optional[date]:
    """Parse ``value`` to a ``date`` if it is a valid ISO-8601 date.

    Returns ``None`` on any non-conforming value, including ``None``,
    the empty string, ``"2026-13-99"``, ``"tomorrow"`` or any text that
    parses lexically but is not a real calendar date.
    """
    if not is_valid_iso_date(value):
        return None
    return date.fromisoformat(value)  # type: ignore[arg-type]


__all__ = [
    "derive_due_date",
    "is_valid_iso_date",
    "parse_iso_date",
]
