"""AC-A11Y-01..04 — contrast, non-color status, 44px targets, reduced-motion.

These are static checks against the design tokens and the rendered HTML.
The slice's "$0 incremental" rule keeps these checks in pure Python —
no axe-core, no headless browser — and the assertions are the same
ones a human reviewer would make on the rendered page.
"""
from __future__ import annotations

import os
import re

from tests.conftest import TestCase


_TOKENS_CSS = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "slices", "tokens.css")
)
_BASE_HTML = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), "..", "app", "templates", "base.html"
    )
)


def _hex_to_rgb(s: str):
    s = s.lstrip("#")
    return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))


def _relative_luminance(rgb) -> float:
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(a: str, b: str) -> float:
    la, lb = _relative_luminance(_hex_to_rgb(a)), _relative_luminance(_hex_to_rgb(b))
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


class TestAccessibility(TestCase):
    """AC-A11Y-01..04: accessibility checks."""

    def test_ac_a11y_01_contrast(self) -> None:
        """AC-A11Y-01: WCAG 2.2 AA contrast for body and accent pairs."""
        with open(_TOKENS_CSS, "r") as fh:
            css = fh.read()

        def find(name):
            m = re.search(rf"--{name}\s*:\s*(#[0-9a-fA-F]{{6}})", css)
            return m.group(1) if m else None

        ink = find("ink")
        surface = find("surface")
        accent = find("accent")
        accent_ink = find("accent-ink")
        muted = find("muted")
        stop = find("stop")
        ok = find("ok")
        warn = find("warn")
        for label, fg, bg, ratio in [
            ("body", ink, surface, _contrast(ink, surface)),
            ("accent", accent_ink, accent, _contrast(accent_ink, accent)),
            ("muted", muted, surface, _contrast(muted, surface)),
            ("stop text", stop, surface, _contrast(stop, surface)),
            ("ok text", ok, surface, _contrast(ok, surface)),
            ("warn text", warn, surface, _contrast(warn, surface)),
        ]:
            self.assertGreaterEqual(
                ratio, 4.5,
                msg=f"contrast {label}: {fg} on {bg} = {ratio:.2f}",
            )

    def test_ac_a11y_02_state_icon_and_label(self) -> None:
        """AC-A11Y-02: state conveyed by icon+label, overdue flagged non-color."""
        with open(_BASE_HTML, "r") as fh:
            base = fh.read()
        # State classes (state-open, state-in_progress, ...) live in
        # the screen CSS in base.html.
        self.assertIn("state-open", base)
        self.assertIn("state-in_progress", base)
        self.assertIn("state-blocked", base)
        self.assertIn("state-done", base)
        self.assertIn("state-cancelled", base)
        # Render the list with a past-due task so the overdue flag
        # actually appears, and check the HTML for the icon+label
        # pattern and the overdue text+aria-label.
        self.create_default_open(due_date="2020-01-01")
        s, body = self.get("/engineering/tasks/list")
        self.assertEqual(s, 200)
        self.assertIsInstance(body, str)
        # Each state badge has a dot (icon) and a lbl (label).
        self.assertIn("class=\"dot\"", body)
        self.assertIn("class=\"lbl\"", body)
        # The overdue flag is text + aria-label, not color-only.
        self.assertIn("overdue", body)
        self.assertIn("aria-label=\"overdue\"", body)

    def test_ac_a11y_03_44px_targets(self) -> None:
        """AC-A11Y-03: every interactive control is at least 44px tall."""
        with open(_TOKENS_CSS, "r") as fh:
            css = fh.read()
        m = re.search(r"--control-min-h\s*:\s*(\d+)px", css)
        self.assertIsNotNone(m, "tokens.css must declare --control-min-h")
        self.assertGreaterEqual(int(m.group(1)), 44)
        # base.html applies it to inputs / buttons / selects.
        with open(_BASE_HTML, "r") as fh:
            base_css = fh.read()
        self.assertIn("min-height:var(--control-min-h)", base_css)

    def test_ac_a11y_04_reduced_motion(self) -> None:
        """AC-A11Y-04: a prefers-reduced-motion: reduce block disables motion."""
        with open(_TOKENS_CSS, "r") as fh:
            css = fh.read()
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("transition: none", css)
        self.assertIn("animation: none", css)
