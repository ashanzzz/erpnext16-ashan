"""Contract tests for Issue #62: Payroll & billing CSS height overrides and lifecycle refresh."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestPayrollBillingLifecycle(unittest.TestCase):
    """Verify Issue #62 fixes across domain CSS and payroll/billing workbenches."""

    def test_domain_css_respects_dynamic_height_variables(self):
        css_src = (PKG / "public" / "css" / "ashan_domain_refactor.css").read_text(encoding="utf-8")
        self.assertIn("var(--qifu-active-table-height, clamp(420px, 62vh, 720px));", css_src)
        self.assertIn("var(--jz-active-table-height, clamp(420px, 62vh, 720px));", css_src)
        self.assertNotIn("max-height: clamp(420px, 62vh, 720px) !important;", css_src)

    def test_qifu_jizhong_payroll_and_billing_lifecycle_fixes(self):
        qifu_src = (
            PKG / "ashan_cn_procurement" / "page" / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn("setTimeout(adjust_active_table_height, 50)", qifu_src)
        self.assertIn("stop_recalc_poll", qifu_src)
        self.assertIn("on_page_hide", qifu_src)
        self.assertIn("wrapper.__qifu_initialized = true", qifu_src)

        jz_src = (
            PKG / "ashan_cn_procurement" / "page" / "jizhong_hr_salary_workbench" / "jizhong_hr_salary_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn("window.requestAnimationFrame(() => sync_active_table_footer(activeBox))", jz_src)

        ps_src = (
            PKG / "ashan_cn_procurement" / "page" / "payroll_settlement_workbench" / "payroll_settlement_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn("load_payroll", ps_src)
        self.assertIn("frappe.payroll_workbench.load_data()", ps_src)

        qf_bill = (
            PKG / "ashan_cn_procurement" / "page" / "qifu_billing_workbench" / "qifu_billing_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertIn("frappe.pages['qifu-billing-workbench'].on_page_show", qf_bill)

        jz_bill = (
            PKG / "ashan_cn_procurement" / "page" / "jizhong_billing_workbench" / "jizhong_billing_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertIn("frappe.pages['jizhong-billing-workbench'].on_page_show", jz_bill)
