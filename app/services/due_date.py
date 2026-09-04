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
"""
from __future__ import annotations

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


__all__ = ["derive_due_date"]
