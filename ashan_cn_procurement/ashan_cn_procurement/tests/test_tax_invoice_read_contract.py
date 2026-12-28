from __future__ import annotations

import ast
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
APP_PACKAGE = APP / "ashan_cn_procurement"


class TaxInvoiceReadContracts(unittest.TestCase):
    def test_list_reconciliation_is_in_memory_only(self):
        page = APP / "page" / "tax_invoice_center" / "tax_invoice_center.py"
        tree = ast.parse(page.read_text(encoding="utf-8"))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "get_tax_invoices")
        calls = [node for node in ast.walk(fn) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "update_tax_invoice_match_state"]
        self.assertEqual(len(calls), 1)
        self.assertTrue(any(k.arg == "persist" and isinstance(k.value, ast.Constant) and k.value.value is False for k in calls[0].keywords))
        matcher_path = ROOT / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        matcher_source = matcher_path.read_text(encoding="utf-8")
        matcher_tree = ast.parse(matcher_source)
        matcher = next(node for node in matcher_tree.body if isinstance(node, ast.FunctionDef) and node.name == "update_tax_invoice_match_state")
        save_calls = [node for node in ast.walk(matcher) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "save"]
        self.assertEqual(len(save_calls), 2)
        parents = {child: parent for parent in ast.walk(matcher) for child in ast.iter_child_nodes(parent)}
        for save in save_calls:
            current = save
            guarded = False
            while current in parents:
                current = parents[current]
                if isinstance(current, ast.If) and any(isinstance(item, ast.Name) and item.id == "persist" for item in ast.walk(current.test)):
                    guarded = True
                    break
            self.assertTrue(guarded)

    def test_matcher_filters_prefetched_matches_to_tax_invoice_company(self):
        matcher_path = ROOT / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        source = matcher_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "update_tax_invoice_match_state")
        serialized = ast.get_source_segment(source, fn) or ""
        self.assertIn('AND company = %s', serialized)
        self.assertIn('str(pi.get("company") or "").strip() == invoice_company', serialized)

    def test_global_tax_invoice_mappings_reject_company_scoped_managers(self):
        page = APP / "page" / "tax_invoice_center" / "tax_invoice_center.py"
        source = page.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "save_settings")
        body = ast.get_source_segment(source, fn) or ""
        self.assertIn('mapping_fields = {"company_mappings", "fuel_mappings"}', body)
        self.assertIn('frappe.session.user != "Administrator" and not frappe.has_role("System Manager")', body)
        self.assertLess(body.index('if mapping_fields.intersection(settings_data):'), body.index('settings = frappe.get_single("Tax Invoice Settings")'))

    def _load_matcher(self, buyer_error=False):
        frappe = types.ModuleType("frappe")
        frappe.db = types.SimpleNamespace(sql=lambda *args, **kwargs: [])
        utils = types.ModuleType("frappe.utils")
        utils.flt = lambda value, *args: float(value or 0)
        utils.now_datetime = lambda: "new-match-time"
        common = types.ModuleType("ashan_cn_procurement.parser.common")
        common.normalize_invoice_no = lambda value: str(value or "").strip()
        validation = types.ModuleType("ashan_cn_procurement.services.tax_invoice_validation")
        validation.has_buyer_validation_error = lambda warning: buyer_error
        stubs = {
            "frappe": frappe,
            "frappe.utils": utils,
            "ashan_cn_procurement.parser.common": common,
            "ashan_cn_procurement.services.tax_invoice_validation": validation,
        }
        path = ROOT / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        spec = importlib.util.spec_from_file_location("tax_invoice_matcher_company_isolation_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
        return module

    def test_same_invoice_number_in_another_company_is_not_matched_or_exposed(self):
        from types import SimpleNamespace
        module = self._load_matcher()
        doc = SimpleNamespace(
            name="TI-A", invoice_no="DUPLICATE-NO", company="Company A", parse_warning="",
            business_status="待录入", payable_total=120, invoice_grand_total=120,
            matched_at="existing-time", offset_invoice=None,
            flags=SimpleNamespace(in_insert=False), saved=0,
        )
        doc.save = lambda *args, **kwargs: setattr(doc, "saved", doc.saved + 1)
        cached_matches = [
            {"name": "PI-B", "bill_no": "DUPLICATE-NO", "company": "Company B", "docstatus": 1, "grand_total": 120},
            {"name": "PI-A", "bill_no": "DUPLICATE-NO", "company": "Company A", "docstatus": 1, "grand_total": 120},
        ]
        result = module.update_tax_invoice_match_state(doc, matched_pis=cached_matches, persist=False)
        self.assertIs(result, doc)
        self.assertEqual(doc.matched_purchase_invoice, "PI-A")
        self.assertEqual(doc.business_status, "已录入")
        self.assertEqual(doc.matched_at, "existing-time")
        self.assertEqual(doc.saved, 0)

        doc.matched_purchase_invoice = None
        doc.business_status = "待录入"
        result = module.update_tax_invoice_match_state(doc, matched_pis=cached_matches[:1], persist=False)
        self.assertIsNone(doc.matched_purchase_invoice)
        self.assertEqual(doc.business_status, "待录入")
        self.assertEqual(doc.matched_at, "existing-time")
        self.assertEqual(doc.saved, 0)

    def test_error_details_survive_generic_request_errors(self):
        js = (APP / "page" / "tax_invoice_center" / "tax_invoice_center.js").read_text(encoding="utf-8")
        start = js.index("extract_server_error_message(err)")
        end = js.index("\n    render_status_and_reminders", start)
        body = js[start:end]
        self.assertIn("const genericText =", body)
        self.assertIn("const raw =", body)
        self.assertIn("return `${genericText}\\n${serverText}`", body)

    def test_matcher_rejects_cross_company_cached_invoice_matches(self):
        matcher_path = ROOT / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        source = matcher_path.read_text(encoding="utf-8")
        fn = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == "update_tax_invoice_match_state")
        body = ast.get_source_segment(source, fn) or ""
        self.assertIn("AND company = %s", body)
        self.assertIn('str(pi.get("company") or "").strip() == invoice_company', body)

    def test_tax_mapping_changes_require_global_admin_before_loading_settings(self):
        page = APP / "page" / "tax_invoice_center" / "tax_invoice_center.py"
        source = page.read_text(encoding="utf-8")
        fn = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == "save_settings")
        body = ast.get_source_segment(source, fn) or ""
        self.assertIn('mapping_fields = {"company_mappings", "fuel_mappings"}', body)
        self.assertIn('if frappe.session.user != "Administrator" and not frappe.has_role("System Manager"):', body)
        self.assertLess(body.index("mapping_fields.intersection(settings_data)"), body.index('frappe.get_single("Tax Invoice Settings")'))

    def test_tax_table_disclosures_and_accessible_selection(self):
        js = (APP / "page" / "tax_invoice_center" / "tax_invoice_center.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(js.count("col-w-details col-tax-summary"), 2)
        self.assertNotIn("col-w-fluid col-tax-summary", js)
        self.assertIn('id="tax-check-all" aria-label="全选当前页可整算发票"', js)
        self.assertIn('aria-label="选择税局发票 ${esc(invNo)} 以生成整算单"', js)


if __name__ == "__main__":
    unittest.main()
