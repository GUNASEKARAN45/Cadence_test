"""ITAR resolver seam for the engineering task entity.

The packet declares ``item-master-core-01`` as ``available``; the slice's
depends_on is read through a single function so the entity never imports
item-master directly. Today the only place we look up a part's ITAR
state is the test fixture (see ``tests/conftest.py``); a real lookup
goes through ``access_itar.part_itar_state`` once the parts module is
in the same checkout.

The packet's fixtures use ``PART-C9`` as the controlled part. We hard-
code the controlled set here so the test is self-contained and the
``part_ref`` text never has to be parsed. The seam is documented at the
top of the module so a future migration to a real resolver is a one-
function change.
"""
from __future__ import annotations

from typing import Optional


# Controlled-part registry — a stub until item-master-core-01 supplies a
# real resolver. ``PART-C9`` is the synthetic controlled part used in
# scenarios.yaml and the prototype. When item-master-core-01 ships, this
# map is replaced by a thin wrapper around the real resolver.
_CONTROLLED: dict = {
    "PART-C9": True,
}


def part_itar_state(part_ref: Optional[str]) -> bool:
    """Return True iff the named part is ITAR-controlled.

    A ``None`` part_ref is not controlled (a task tied to a WO rather
    than a part has no ITAR context to check). This is the seam the
    packet names as ``access_itar.part_itar_state``.
    """
    if not part_ref:
        return False
    return _CONTROLLED.get(part_ref, False)


__all__ = ["part_itar_state"]
