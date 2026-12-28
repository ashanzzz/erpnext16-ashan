"""Contract tests for Issue #64: Page lifecycle, layout polish, timers, and emoji cleanup."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestPageLifecycleAndPolish(unittest.TestCase):
    """Verify all Issue #64 fixes across stock, closing, oil card, RR, and home hub."""

    def test_stock_closing_oil_and_rr_fixes(self):
        si_js = (PKG / "ashan_cn_procurement" / "page" / "stock_issue_workbench" / "stock_issue_workbench.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("Promise.resolve(\n        frappe.require(", si_js)

        sl_js = (
            PKG / "ashan_cn_procurement" / "page" / "stock_ledger_workbench" / "stock_ledger_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertIn("const available = Math.floor(window.innerHeight - rect.top - 24)", sl_js)
        self.assertIn("Math.max(320, available)", sl_js)
        self.assertIn("me.adjust_table_height()", sl_js)
        self.assertIn("this.sync_freeze_offsets();", sl_js)
        self.assertIn("cell.colSpan || 1", sl_js)
        self.assertIn("sc.classList.toggle('is-overflow-x', overflowing)", sl_js)

        mcc_js = (
            PKG / "ashan_cn_procurement" / "page" / "monthly_closing_center" / "monthly_closing_center.js"
        ).read_text(encoding="utf-8")
        self.assertIn("syncStickyOffsets(pendingTable)", mcc_js)
        self.assertIn("syncStickyOffsets(matrixTable)", mcc_js)
        self.assertIn("bindWheelScroll", mcc_js)
        self.assertIn("scheduleViewportHeight", mcc_js)

        mcc_css = (
            PKG / "ashan_cn_procurement" / "page" / "monthly_closing_center" / "monthly_closing_center.css"
        ).read_text(encoding="utf-8")
        self.assertNotIn("left: 48px;", mcc_css)

        oil_js = (PKG / "ashan_cn_procurement" / "page" / "oil_card_ledger" / "oil_card_ledger.js").read_text(
            encoding="utf-8"
        )
        self.assertIn('class="empty-placeholder empty-placeholder-lg" id="main-empty-placeholder"', oil_js)
        self.assertIn('class="locked-alert-banner hide" id="locked-banner"', oil_js)

        rr_js = (PKG / "public" / "js" / "reimbursement_request.js").read_text(encoding="utf-8")
        self.assertIn("border-collapse: separate; border-spacing: 0;", rr_js)
        self.assertNotIn("setTimeout(() => add_unpaid_invoice_action(frm), 700)", rr_js)

        pi_list_js = (PKG / "public" / "js" / "purchase_invoice_list.js").read_text(encoding="utf-8")
        self.assertIn("Object.assign({}, prevPiList", pi_list_js)

    def test_decorative_emojis_removed_from_four_workbenches(self):
        forbidden = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2776-\u277F]")
        allowed_status = {"🟢", "🔴", "🟡", "⛔", "🔒", "📝"}
        for page_name in (
            "lease_settlement_workbench",
            "property_settlement_workbench",
            "vehicle_toll_ledger",
            "payroll_settlement_workbench",
        ):
            src = (PKG / "ashan_cn_procurement" / "page" / page_name / f"{page_name}.js").read_text(encoding="utf-8")
            found = {ch for ch in forbidden.findall(src) if ch not in allowed_status}
            self.assertEqual(found, set(), f"Unexpected decorative emojis in {page_name}.js: {found}")
