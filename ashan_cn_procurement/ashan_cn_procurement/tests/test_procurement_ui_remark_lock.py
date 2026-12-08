"""Tests for Issue #67: Procurement workbench and native form MR remark readonly locking."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestProcurementUIRemarkLock(unittest.TestCase):
    """Static contract verification for Issue #67."""

    def test_hooks_registers_purchase_order_doctype_js(self):
        hooks_src = (PKG / "hooks.py").read_text(encoding="utf-8")
        self.assertIn('"Purchase Order": "public/js/purchase_invoice_tax_calculator.js"', hooks_src)
        self.assertIn('"Purchase Receipt": "public/js/purchase_invoice_tax_calculator.js"', hooks_src)
        self.assertIn('"Purchase Invoice": "public/js/purchase_invoice_tax_calculator.js"', hooks_src)

    def test_native_form_js_locks_mr_origin_line_remarks(self):
        calc_js = (PKG / "public" / "js" / "purchase_invoice_tax_calculator.js").read_text(encoding="utf-8")
        self.assertIn("ashan.tax.lock_mr_origin_line_remarks", calc_js)
        self.assertIn('frappe.ui.form.on("Purchase Order"', calc_js)
        self.assertIn('frappe.ui.form.on("Purchase Order Item"', calc_js)
        self.assertIn('frappe.ui.form.on("Purchase Receipt Item"', calc_js)
        self.assertIn('toggle_editable("custom_line_remark", !locked)', calc_js)

    def test_workbench_dialogs_lock_mr_remarks_and_drop_dead_add_row_buttons(self):
        wb_js = (PKG / "public" / "js" / "procurement_workbench.js").read_text(encoding="utf-8")
        self.assertNotIn('id="btn-add-new-row"', wb_js)
        self.assertNotIn("+ 添加收货行", wb_js)
        self.assertNotIn("+ 添加发票行", wb_js)
        self.assertIn("源自购买申请的明细备注已锁定不可修改", wb_js)
        self.assertNotIn("description: r.description", wb_js)
