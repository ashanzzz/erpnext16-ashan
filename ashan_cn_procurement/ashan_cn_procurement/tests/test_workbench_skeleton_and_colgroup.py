"""Contract tests for Issue #63: Procurement/contract/picker workbench layout stabilization."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestWorkbenchSkeletonAndColgroup(unittest.TestCase):
    """Verify Issue #63 fixes across procurement, contract, and picker workbenches."""

    def test_procurement_workbench_and_mr_page_race_eliminated(self):
        proc_js = (PKG / "public" / "js" / "procurement_workbench.js").read_text(encoding="utf-8")
        self.assertNotIn("setTimeout(() => this.adjust_table_viewport_height(), 50)", proc_js)
        mr_js = (
            PKG / "ashan_cn_procurement" / "page" / "material_request_workbench" / "material_request_workbench.js"
        ).read_text(encoding="utf-8")
        self.assertIn('Promise.resolve(frappe.require("form.bundle.js"))', mr_js)
        pfo_js = (
            PKG / "ashan_cn_procurement" / "page" / "procurement_flow_overview" / "procurement_flow_overview.js"
        ).read_text(encoding="utf-8")
        self.assertIn("ashan-layout-resize", pfo_js)
        self.assertIn("syncCanonicalColgroup(detailTable)", pfo_js)

    def test_contract_workbench_and_pickers_single_colgroup_and_scoped(self):
        c_js = (PKG / "ashan_cn_procurement" / "page" / "contract_workbench" / "contract_workbench.js").read_text(
            encoding="utf-8"
        )
        main_tbl_slice = c_js[c_js.find('id="contract-data-table"') : c_js.find('id="contract-table-body"')]
        self.assertNotIn("<colgroup>", main_tbl_slice)
        self.assertIn("this.sync_table_viewport()", c_js)
        c_css = (PKG / "ashan_cn_procurement" / "page" / "contract_workbench" / "contract_workbench.css").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("left: 116px !important;", c_css)
        self.assertNotIn("left: 44px !important;", c_css)

        for page_name, table_head in (
            ("monthly_settlement_picker", "#monthly-table-thead"),
            ("wire_transfer_picker", "#wire-table-thead"),
            ("reimbursement_picker", "#reim-table-head"),
        ):
            src = (PKG / "ashan_cn_procurement" / "page" / page_name / f"{page_name}.js").read_text(encoding="utf-8")
            self.assertIn(f'.find("{table_head}")[0]', src)
