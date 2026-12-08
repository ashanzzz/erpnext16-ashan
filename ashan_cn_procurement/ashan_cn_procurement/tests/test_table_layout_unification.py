"""Contract tests for Issue #60: Single-pipeline table layout unification."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestTableLayoutUnification(unittest.TestCase):
    """Verify dual-engine 80ms race and double colgroup conflicts are eliminated."""

    def test_ui_kit_js_removes_80ms_race_dead_selector_and_double_colgroup(self):
        js_src = (PKG / "public" / "js" / "ashan_ui_kit.js").read_text(encoding="utf-8")
        self.assertNotIn("#salary-data-table", js_src)
        self.assertNotIn("setTimeout(scan, 80)", js_src)
        self.assertIn("window.AshanUI._syncTableCustomLayout", js_src)
        self.assertIn(':scope > colgroup:not(.ashan-layout-colgroup)', js_src)
        self.assertIn(':scope > colgroup:not(.ashan-canonical-colgroup)', js_src)

    def test_ui_kit_css_removes_max_content_and_hardcoded_sticky2_left(self):
        css_src = (PKG / "public" / "css" / "ashan_ui_kit.css").read_text(encoding="utf-8")
        idx = css_src.find(".ashan-layout-managed {")
        self.assertNotEqual(idx, -1)
        block = css_src[idx : idx + 900]
        self.assertNotIn("width: max-content !important;", block)
        self.assertNotIn("left: 44px !important;", block)
        self.assertNotIn("width: 40px !important;", block)
