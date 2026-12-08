"""Tests for Issue #65: MR provenance propagation, metadata setup, and report remark fields."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestProcurementMRProvenanceStatic(unittest.TestCase):
    """Static and logic tests runnable without a live Frappe bench."""

    def test_procurement_picker_service_parses_and_propagates_mr_provenance(self):
        src = (PKG / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        ast.parse(src)
        self.assertIn("def _build_existing_row_lookup(", src)
        self.assertIn("def _pop_existing_row(", src)
        self.assertIn("def _resolve_mr_provenance_for_pr_item(", src)
        self.assertIn("def _resolve_mr_provenance_for_pi_item(", src)
        self.assertIn("COALESCE(poi.material_request, '') AS material_request", src)
        self.assertIn("COALESCE(poi.material_request_item, '') AS material_request_item", src)
        self.assertIn(
            "COALESCE(NULLIF(pri.material_request, ''), NULLIF(poi.material_request, ''), '') AS material_request",
            src,
        )
        self.assertIn(
            "COALESCE(NULLIF(pri.material_request_item, ''), NULLIF(poi.material_request_item, ''), '') AS material_request_item",
            src,
        )

    def test_reports_prefer_custom_line_remark(self):
        reports_dir = PKG / "business_center" / "reports"
        for fname in (
            "supplier_statement.py",
            "account_report.py",
            "purchase_invoice_export.py",
            "reimbursement_report.py",
        ):
            text = (reports_dir / fname).read_text(encoding="utf-8")
            ast.parse(text)
            self.assertIn("custom_line_remark", text, f"{fname} should read custom_line_remark")

    def test_setup_and_patch_define_custom_line_remark_and_readonly_depends_on(self):
        setup_src = (PKG / "setup.py").read_text(encoding="utf-8")
        patch_src = (
            PKG / "patches" / "v2_5" / "ensure_procurement_line_remark_metadata_and_backfill.py"
        ).read_text(encoding="utf-8")
        patches_txt = (PKG / "patches.txt").read_text(encoding="utf-8")
        ast.parse(setup_src)
        ast.parse(patch_src)

        self.assertIn("def setup_procurement_line_remark_metadata(", setup_src)
        self.assertIn("eval:doc.material_request || doc.material_request_item", setup_src)
        self.assertIn("ashan_cn_procurement.patches.v2_5.ensure_procurement_line_remark_metadata_and_backfill", patches_txt)


try:
    import frappe
    from frappe.tests.utils import FrappeTestCase
    from ashan_cn_procurement.services import procurement_picker_service as pps
    HAS_FRAPPE = True
except Exception:
    HAS_FRAPPE = False


if HAS_FRAPPE:
    class TestProcurementMRProvenanceRuntime(FrappeTestCase):
        """Runtime helper tests inside Frappe bench."""

        def test_duplicate_item_code_lookup_preserves_distinct_rows(self):
            row1 = SimpleNamespace(name="POI-1", item_code="ITEM-A", material_request="MR-1", material_request_item="MRI-1")
            row2 = SimpleNamespace(name="POI-2", item_code="ITEM-A", material_request="MR-2", material_request_item="MRI-2")
            by_name, by_code = pps._build_existing_row_lookup([row1, row2])

            matched_second = pps._pop_existing_row({"name": "POI-2", "item_code": "ITEM-A"}, by_name, by_code)
            self.assertEqual(matched_second.material_request_item, "MRI-2")

            matched_first = pps._pop_existing_row({"item_code": "ITEM-A"}, by_name, by_code)
            self.assertEqual(matched_first.material_request_item, "MRI-1")

        def test_resolve_mr_provenance_for_pi_item_walks_pr_then_po(self):
            pi_row = SimpleNamespace(material_request=None, material_request_item=None, pr_detail="PRI-1", po_detail=None)
            with patch.object(pps.frappe.db, "exists", return_value=True), patch.object(
                pps.frappe.db,
                "get_value",
                side_effect=[
                    (None, None, "POI-1"),
                    ("MR-100", "MRI-100"),
                ],
            ):
                mr, mri = pps._resolve_mr_provenance_for_pi_item(pi_row)
            self.assertEqual((mr, mri), ("MR-100", "MRI-100"))
