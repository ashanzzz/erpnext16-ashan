"""Regression checks for invoice table action density and live-test credential safety."""

from __future__ import annotations

import ast
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestInvoiceTableActionContract(unittest.TestCase):
    def test_purchase_invoice_rows_use_row_open_for_details_and_keep_one_action(self):
        source = (APP / "page" / "purchase_invoice_center" / "purchase_invoice_center.js").read_text(encoding="utf-8")
        self.assertIn('on("click.purchase_invoice_center", "tr.pic-data-row"', source)
        action_start = source.index("const actionBtns = [];")
        action_end = source.index("const supplierName =", action_start)
        action_block = source[action_start:action_end]
        self.assertEqual(action_block.count("actionBtns.push("), 2)
        self.assertIn("if (row.primary_rr_name)", action_block)
        self.assertIn("else if (row.can_settle)", action_block)
        self.assertIn('title="${esc(supplierName)}" aria-label="${esc(supplierName)}"', source)

    def test_tax_invoice_error_extraction_keeps_server_messages_with_generic_error(self):
        source = (APP / "page" / "tax_invoice_center" / "tax_invoice_center.js").read_text(encoding="utf-8")
        start = source.index("extract_server_error_message(err)")
        end = source.index("\n    render_status_and_reminders", start)
        body = source[start:end]
        self.assertIn("const raw =", body)
        self.assertIn("const genericText =", body)
        self.assertIn("return `${genericText}\\n${serverText}`", body)

    def test_tax_invoice_list_reconciliation_is_read_only(self):
        page_path = APP / "page" / "tax_invoice_center" / "tax_invoice_center.py"
        page_tree = ast.parse(page_path.read_text(encoding="utf-8"), filename=str(page_path))
        list_fn = next(n for n in page_tree.body if isinstance(n, ast.FunctionDef) and n.name == "get_tax_invoices")
        reconcile_calls = [
            n for n in ast.walk(list_fn)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "update_tax_invoice_match_state"
        ]
        self.assertEqual(len(reconcile_calls), 1)
        matcher = Path(ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py").read_text(encoding="utf-8")
        scheduler_tree = ast.parse(matcher)
        scheduler = next(n for n in scheduler_tree.body if isinstance(n, ast.FunctionDef) and n.name == "reconcile_tax_invoice_matches")
        invoice_fetch = next(n for n in ast.walk(scheduler) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get_all" and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "Tax Invoice")
        field_list = next(keyword.value for keyword in invoice_fetch.keywords if keyword.arg == "fields")
        self.assertIn("company", [value.value for value in field_list.elts if isinstance(value, ast.Constant)])
        self.assertTrue(
            any(kw.arg == "persist" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in reconcile_calls[0].keywords),
            "The list read model may reconcile a stale link in memory, but must not save a Tax Invoice during GET.",
        )
        matcher_path = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        matcher_source = matcher_path.read_text(encoding="utf-8")
        matcher_tree = ast.parse(matcher_source, filename=str(matcher_path))
        scheduler_fn = next(n for n in matcher_tree.body if isinstance(n, ast.FunctionDef) and n.name == "reconcile_tax_invoice_matches")
        tax_fetch = next(n for n in ast.walk(scheduler_fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get_all" and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "Tax Invoice")
        scheduler_fields = next(kw.value for kw in tax_fetch.keywords if kw.arg == "fields")
        self.assertIn("company", [item.value for item in scheduler_fields.elts if isinstance(item, ast.Constant)])
        scheduler_body = ast.get_source_segment(matcher_source, scheduler_fn) or ""
        candidate_filter = next((node for node in ast.walk(scheduler_fn) if isinstance(node, ast.ListComp) and any(isinstance(n, ast.Attribute) and n.attr == "company" and isinstance(n.value, ast.Name) and n.value.id == "ti" for n in ast.walk(node))), None)
        self.assertIsNotNone(candidate_filter, "Scheduler must filter cached PI candidates by each Tax Invoice company.")
        self.assertIn("update_tax_invoice_match_state(ti.name, matched_pis=pis)", scheduler_body)

        matcher_path = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        matcher_source = matcher_path.read_text(encoding="utf-8")
        matcher_tree = ast.parse(matcher_source, filename=str(matcher_path))
        matcher_fn = next(n for n in matcher_tree.body if isinstance(n, ast.FunctionDef) and n.name == "update_tax_invoice_match_state")
        save_calls = [n for n in ast.walk(matcher_fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "save"]
        self.assertEqual(len(save_calls), 2, "Expected both normal and validation-error save paths to remain explicit.")
        parents = {child: parent for parent in ast.walk(matcher_fn) for child in ast.iter_child_nodes(parent)}
        for save_call in save_calls:
            current = save_call
            guarded = False
            while current in parents:
                current = parents[current]
                if isinstance(current, ast.If) and any(isinstance(n, ast.Name) and n.id == "persist" for n in ast.walk(current.test)):
                    guarded = True
                    break
            self.assertTrue(guarded, "A read-only reconciliation must not persist matcher changes.")

        timestamp_writes = [
            node for node in ast.walk(matcher_fn)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == "matched_at" for target in node.targets)
            and (isinstance(node.value, ast.Call) or (isinstance(node.value, ast.Constant) and node.value.value is None))
        ]
        self.assertEqual(len(timestamp_writes), 4)
        for assignment in timestamp_writes:
            current = assignment
            guarded = False
            while current in parents:
                current = parents[current]
                if isinstance(current, ast.If) and any(isinstance(n, ast.Name) and n.id == "persist" for n in ast.walk(current.test)):
                    guarded = True
                    break
            self.assertTrue(guarded, "Read-only reconciliation must not change matched_at in its returned Doc value.")

    def _load_matcher(self, doc, buyer_error=False):
        import importlib.util
        import sys
        import types
        from unittest.mock import patch
        frappe_module = types.ModuleType("frappe")
        frappe_module.db = types.SimpleNamespace(exists=lambda doctype, name: doctype == "Tax Invoice" and name == doc.name, sql=lambda *args, **kwargs: [])
        utils = types.ModuleType("frappe.utils")
        utils.flt = lambda value, *args: float(value or 0)
        utils.now_datetime = lambda: "fresh-match-time"
        common = types.ModuleType("ashan_cn_procurement.parser.common")
        common.normalize_invoice_no = lambda value: str(value or "").strip()
        validation = types.ModuleType("ashan_cn_procurement.services.tax_invoice_validation")
        validation.has_buyer_validation_error = lambda warning: buyer_error
        stubs = {"frappe": frappe_module, "frappe.utils": utils, "ashan_cn_procurement.parser.common": common, "ashan_cn_procurement.services.tax_invoice_validation": validation}
        path = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "tax_invoice_matcher.py"
        spec = importlib.util.spec_from_file_location(f"tax_invoice_matcher_test_{doc.name}", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
        return module

    def test_read_only_reconciliation_preserves_timestamp_and_avoids_save(self):
        from types import SimpleNamespace
        doc = SimpleNamespace(name="TI-READ", invoice_no="INV-READ", company="Company A", parse_warning="", business_status="待录入", payable_total=100, invoice_grand_total=100, matched_at="original", offset_invoice=None, flags=SimpleNamespace(in_insert=False), saved=0)
        doc.save = lambda *args, **kwargs: setattr(doc, "saved", doc.saved + 1)
        module = self._load_matcher(doc)
        result = module.update_tax_invoice_match_state(doc, matched_pis=[{"name": "PI-READ", "bill_no": "INV-READ", "company": "Company A", "docstatus": 1, "grand_total": 100}], persist=False)
        self.assertIs(result, doc)
        self.assertEqual((doc.business_status, doc.matched_purchase_invoice, doc.matched_at, doc.saved), ("已录入", "PI-READ", "original", 0))

    def test_persisting_reconciliation_updates_timestamp_and_saves(self):
        from types import SimpleNamespace
        doc = SimpleNamespace(name="TI-WRITE", invoice_no="INV-WRITE", company="Company A", parse_warning="", business_status="待录入", payable_total=100, invoice_grand_total=100, matched_at="old", offset_invoice=None, flags=SimpleNamespace(in_insert=False), saved=0)
        doc.save = lambda *args, **kwargs: setattr(doc, "saved", doc.saved + 1)
        module = self._load_matcher(doc)
        module.update_tax_invoice_match_state(doc, matched_pis=[{"name": "PI-WRITE", "bill_no": "INV-WRITE", "company": "Company A", "docstatus": 1, "grand_total": 100}], persist=True)
        self.assertEqual((doc.matched_at, doc.saved), ("fresh-match-time", 1))

    def test_read_only_buyer_validation_reconciliation_preserves_timestamp(self):
        from types import SimpleNamespace
        doc = SimpleNamespace(name="TI-ERR", invoice_no="INV-ERR", parse_warning="buyer error", business_status="待录入", matched_at="original", flags=SimpleNamespace(in_insert=False), saved=0)
        doc.save = lambda *args, **kwargs: setattr(doc, "saved", doc.saved + 1)
        module = self._load_matcher(doc, buyer_error=True)
        module.update_tax_invoice_match_state(doc, persist=False)
        self.assertEqual((doc.matched_at, doc.saved), ("original", 0))

    def test_tax_invoice_rows_keep_one_contextual_action_and_disclose_full_values(self):
        source = (APP / "page" / "tax_invoice_center" / "tax_invoice_center.js").read_text(encoding="utf-8")
        self.assertIn("on('click', 'tr.tax-data-row'", source)
        self.assertNotIn("tax-btn-detail", source)
        action_start = source.index("const quickBtns = [];")
        action_end = source.index("const canSettle =", action_start)
        action_block = source[action_start:action_end]
        self.assertEqual(action_block.count("quickBtns.push("), 3)
        self.assertIn("} else if (this.can_delete_invalid_buyer_invoice(inv))", action_block)
        self.assertIn("} else if (inv.business_status === '待录入'", action_block)
        self.assertIn('title="${esc(sellerName)}" aria-label="${esc(sellerName)}"', source)
        self.assertIn('title="${esc(displaySummary)}" aria-label="${esc(displaySummary)}"', source)
        self.assertIn("aria-label=\"${esc('查看采购发票 ' + label)}\"", source)
        self.assertIn('id="tax-check-all" aria-label="全选当前页可整算发票"', source)
        self.assertIn('aria-label="选择税局发票 ${esc(invNo)} 以生成整算单"', source)
        self.assertIn('col-w-details col-tax-summary', source)
        self.assertNotIn('col-w-fluid col-tax-summary', source)
