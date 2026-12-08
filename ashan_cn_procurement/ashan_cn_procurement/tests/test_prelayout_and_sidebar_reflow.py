"""Contract tests for Issue #61: Pre-layout zero-width guard & sidebar resize reflow."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestPrelayoutAndSidebarReflow(unittest.TestCase):
    """Verify hidden pre-layout guards and sidebar/container resize reflow hooks."""

    def test_ui_kit_guards_zero_width_and_uses_resize_observer(self):
        js_src = (PKG / "public" / "js" / "ashan_ui_kit.js").read_text(encoding="utf-8")
        self.assertIn("containerWidth <= 0", js_src)
        self.assertIn("ashanPendingColgroup", js_src)
        self.assertIn("ashanPendingSticky", js_src)
        self.assertIn("ensureContainerResizeObserver", js_src)
        self.assertIn("new window.ResizeObserver", js_src)
        self.assertIn("ashan-layout-resize", js_src)

    def test_sidebar_and_tax_invoice_center_emit_and_bind_reflow(self):
        sidebar_src = (PKG / "public" / "js" / "ashan_cn_sidebar_v2.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(sidebar_src.count("ashan-layout-resize"), 2)
        tax_src = (PKG / "ashan_cn_procurement" / "page" / "tax_invoice_center" / "tax_invoice_center.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("runtime.bindResize()", tax_src)
