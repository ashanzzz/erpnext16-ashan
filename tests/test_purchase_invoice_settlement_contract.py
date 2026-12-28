from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class TestPurchaseInvoiceSettlementContract(unittest.TestCase):
    def test_no_underscore_local_shadowing_frappe_translation(self):
        """Prevent UnboundLocalError from assigning `_` in functions that call `_()`."""
        offenders: list[tuple[str, str, int]] = []
        for py_path in sorted((ROOT / "ashan_cn_procurement").rglob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                assigned = False
                called = False

                def visit_scope(node: ast.AST) -> None:
                    nonlocal assigned, called
                    for child in ast.iter_child_nodes(node):
                        if isinstance(
                            child,
                            (
                                ast.FunctionDef,
                                ast.AsyncFunctionDef,
                                ast.ClassDef,
                                ast.Lambda,
                                ast.ListComp,
                                ast.SetComp,
                                ast.DictComp,
                                ast.GeneratorExp,
                            ),
                        ):
                            continue
                        if (
                            isinstance(child, ast.Name)
                            and child.id == "_"
                            and isinstance(child.ctx, (ast.Store, ast.Del))
                        ) or (isinstance(child, ast.ExceptHandler) and child.name == "_"):
                            assigned = True
                        elif (
                            isinstance(child, ast.Call)
                            and isinstance(child.func, ast.Name)
                            and child.func.id == "_"
                        ):
                            called = True
                        visit_scope(child)

                visit_scope(fn)
                if assigned and called:
                    offenders.append((str(py_path.relative_to(ROOT)), fn.name, fn.lineno))

        self.assertEqual(offenders, [], f"Functions assign '_' while calling '_()': {offenders}")

    def test_reimbursement_draft_tax_parity_and_existing_pi_flow(self):
        src = (APP_ROOT / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn_names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        self.assertTrue(
            {
                "resolve_tax_invoices_for_settlement",
                "get_unsettled_purchase_invoices_for_picker",
                "get_purchase_invoice_cards_for_settlement",
            }
            <= fn_names
        )
        self.assertIn("if (not is_draft) or has_entered_amounts:", src)
        self.assertIn("if explicit_source_pi:", src)
        self.assertIn('"owner_name": owner_display', src)
        self.assertIn('"entry_date": entry_date', src)

        reim_js_src = (
            APP_ROOT / "ashan_cn_procurement" / "page" / "reimbursement_picker" / "reimbursement_picker.js"
        ).read_text(encoding="utf-8")
        self.assertIn("<th>录入人</th>", reim_js_src)
        self.assertIn("<th>录入日期</th>", reim_js_src)

    def test_purchase_invoice_center_page_export_and_sidebars(self):
        page_dir = APP_ROOT / "ashan_cn_procurement" / "page" / "purchase_invoice_center"
        page_json = json.loads((page_dir / "purchase_invoice_center.json").read_text(encoding="utf-8"))
        self.assertEqual(page_json["page_name"], "purchase-invoice-center")
        self.assertEqual(page_json["title"], "采购发票")
        roles = {r["role"] for r in page_json["roles"]}
        self.assertTrue(
            {"System Manager", "Purchase Manager", "Purchase User", "Accounts Manager", "Accounts User"}
            <= roles
        )

        py_src = (page_dir / "purchase_invoice_center.py").read_text(encoding="utf-8")
        py_tree = ast.parse(py_src)
        py_fns = {n.name for n in py_tree.body if isinstance(n, ast.FunctionDef)}
        self.assertTrue({"get_monthly_purchase_invoices", "export_monthly_purchase_invoices_excel"} <= py_fns)
        for sheet1_col in ["序号", "采购发票号", "发票号码", "发票日期", "发票类型", "发票项目", "金额", "税额", "合计", "购买方式", "支付方式"]:
            self.assertIn(sheet1_col, py_src)

        export_src = (
            ROOT
            / "ashan_cn_procurement"
            / "ashan_cn_procurement"
            / "business_center"
            / "reports"
            / "purchase_invoice_export.py"
        ).read_text(encoding="utf-8")
        ast.parse(export_src)
        self.assertIn('"custom_invoice_type"', export_src)
        self.assertNotIn('invoice.get("bill_no") or invoice.get("name")', export_src)
        self.assertNotIn('else pi_name', py_src)

        for sb in (APP_ROOT / "ashan_cn_procurement" / "workspace_sidebar").glob("*.json"):
            sb_data = json.loads(sb.read_text(encoding="utf-8"))
            pi_items = [item for item in sb_data.get("items", []) if item.get("label") == "采购发票"]
            self.assertEqual(len(pi_items), 1, f"{sb.name} missing 采购发票 link")
            self.assertEqual(pi_items[0]["link_type"], "Page", sb.name)
            self.assertEqual(pi_items[0]["link_to"], "purchase-invoice-center", sb.name)

    def test_invoice_type_and_no_invoice_separation_behavior(self):
        """Verify 无发票 shows 无发票 with zero tax and never leaks FP docnames into 发票号码."""
        import importlib.util
        import sys
        import types
        from unittest.mock import patch

        export_path = (
            ROOT
            / "ashan_cn_procurement"
            / "ashan_cn_procurement"
            / "business_center"
            / "reports"
            / "purchase_invoice_export.py"
        )
        bc_pkg = types.ModuleType("ashan_cn_procurement.business_center")
        bc_pkg.__path__ = [str(export_path.parents[1])]
        rep_pkg = types.ModuleType("ashan_cn_procurement.business_center.reports")
        rep_pkg.__path__ = [str(export_path.parent)]
        root_pkg = types.ModuleType("ashan_cn_procurement")
        root_pkg.__path__ = [str(APP_ROOT)]
        stub_req = types.ModuleType("ashan_cn_procurement.business_center.local_requests")
        stub_req.Session = object
        stub_wmill = types.ModuleType("ashan_cn_procurement.business_center.legacy_wmill")

        with patch.dict(
            sys.modules,
            {
                "ashan_cn_procurement": root_pkg,
                "ashan_cn_procurement.business_center": bc_pkg,
                "ashan_cn_procurement.business_center.reports": rep_pkg,
                "ashan_cn_procurement.business_center.local_requests": stub_req,
                "ashan_cn_procurement.business_center.legacy_wmill": stub_wmill,
            },
        ):
            spec = importlib.util.spec_from_file_location(
                "ashan_cn_procurement.business_center.reports.purchase_invoice_export",
                export_path,
            )
            mod = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(mod)

            self.assertEqual(mod._invoice_type({"custom_invoice_type": "无发票", "bill_no": ""}), "无发票")
            self.assertEqual(
                mod._invoice_type({
                    "tax_invoice_type": "电子发票（增值税专用发票）",
                    "custom_invoice_type": "普通发票",
                    "bill_no": "26127000000544923827",
                }),
                "专用发票",
            )
            self.assertEqual(
                mod._invoice_type({
                    "tax_invoice_type": "电子发票",
                    "custom_invoice_type": "专用发票",
                    "bill_no": "26122000001432314121",
                }),
                "专用发票",
            )

            mapped_no_inv = mod._map_row(
                {
                    "name": "FP-00095",
                    "posting_date": "2026-11-09",
                    "bill_date": "2026-11-09",
                    "bill_no": "",
                    "custom_invoice_type": "无发票",
                    "supplier": "其他供应商",
                    "grand_total": 272.74,
                    "items": [{"item_name": "运费"}],
                },
                4,
                {},
            )
            self.assertEqual(mapped_no_inv["D"], "无发票")
            self.assertEqual(mapped_no_inv["F"], "无发票")
            self.assertEqual(mapped_no_inv["H"], 272.74)
            self.assertEqual(mapped_no_inv["I"], 0.0)
            self.assertEqual(mapped_no_inv["invoice_name"], "FP-00095")

        pic_src = (
            APP_ROOT / "ashan_cn_procurement" / "page" / "purchase_invoice_center" / "purchase_invoice_center.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def _resolve_pi_invoice_type(", pic_src)
        self.assertIn("def _resolve_invoice_no_display(", pic_src)
        js_src = (
            APP_ROOT / "ashan_cn_procurement" / "page" / "purchase_invoice_center" / "purchase_invoice_center.js"
        ).read_text(encoding="utf-8")
        self.assertIn(">采购发票号</th>", js_src)
        self.assertIn(">发票号码</th>", js_src)

    def test_reimbursement_drawer_batch_toolbar_remarks_sync_and_item_code_contract(self):
        """Verify full-width title, remark sync, item-code column, batch toolbar, and card collapse contracts."""
        svc_src = (APP_ROOT / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
        self.assertIn('"remark_is_default": True', svc_src)

        reim_js_src = (
            APP_ROOT
            / "ashan_cn_procurement"
            / "page"
            / "reimbursement_picker"
            / "reimbursement_picker.js"
        ).read_text(encoding="utf-8")
        reim_css_src = (
            APP_ROOT
            / "ashan_cn_procurement"
            / "page"
            / "reimbursement_picker"
            / "reimbursement_picker.css"
        ).read_text(encoding="utf-8")

        for marker in [
            "reim-title-full-row",
            'id="reim-batch-toolbar"',
            'id="reim-batch-item-input"',
            "#reim-btn-batch-fill-empty-item",
            "#reim-btn-batch-overwrite-item",
            "#reim-btn-batch-sync-remark",
            "#reim-btn-toggle-all-cards",
            "reim-btn-toggle-card",
            "modal-row-item-code-display",
            '<th class="ashan-cell-center">物料编号</th>',
            "data-remark-auto",
            "is_row_po_locked",
            "sync_auto_remarks_from_title",
            "apply_batch_item_to_rows",
            "remark_is_default: true",
        ]:
            self.assertIn(marker, reim_js_src, f"Missing JS contract marker: {marker}")

        self.assertNotIn("reim-btn-save-card-draft", reim_js_src)
        self.assertNotIn("reim-btn-save-card-draft", reim_css_src)

        for css_marker in [
            ".reim-title-full-row",
            ".reim-batch-toolbar",
            ".reim-inv-card.is-collapsed .reim-inv-card-body",
            ".reim-inv-table.ashan-po-item-table .col-w-item-code",
            ".modal-row-item-code-display",
        ]:
            self.assertIn(css_marker, reim_css_src, f"Missing CSS contract marker: {css_marker}")

    def test_merged_print_renderer_uses_named_paper_dimensions_without_shadowing_translation(self):
        """The merged invoice PDF renderer must not make the Frappe translation helper local."""
        service = APP_ROOT / "services" / "reimbursement_picker_service.py"
        tree = ast.parse(service.read_text(encoding="utf-8-sig"), filename=str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_build_merged_voucher_and_invoice_pdf")
        assigned = {
            node.id
            for node in ast.walk(function)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        }
        self.assertNotIn("_", assigned, "Do not shadow the module translation helper in the PDF merge path")
        self.assertIn("_resolve_paper_dims", {node.id for node in ast.walk(function) if isinstance(node, ast.Name)})



    def test_combined_voucher_pdf_uses_requested_paper_orientation(self):
        """The rasterized voucher sheet must honor portrait and landscape paper dimensions."""
        service = APP_ROOT / "services" / "reimbursement_picker_service.py"
        tree = ast.parse(service.read_text(encoding="utf-8-sig"), filename=str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_build_merged_voucher_and_invoice_pdf")
        calls = [node for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_resolve_paper_dims"]
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(len(calls[0].args), 2)
        self.assertIsInstance(calls[0].args[1], ast.Name)
        self.assertEqual(calls[0].args[1].id, "orientation")
        assigned = {node.id for node in ast.walk(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        self.assertIn("_paper_orientation", assigned)
        self.assertNotIn("_", assigned)

    def test_combined_print_checks_read_and_print_permission_before_assembling_invoice_details(self):
        service = APP_ROOT / "services" / "reimbursement_picker_service.py"
        tree = ast.parse(service.read_text(encoding="utf-8-sig"), filename=str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "record_reimbursement_print")
        source = ast.get_source_segment(service.read_text(encoding="utf-8-sig"), function) or ""
        self.assertIn('frappe.has_permission("Reimbursement Request", "read", rr)', source)
        self.assertIn('frappe.has_permission("Reimbursement Request", "print", rr)', source)
        self.assertLess(source.index('frappe.has_permission("Reimbursement Request", "print", rr)'), source.index('_assemble_reimbursement_detail_dict(rr)'))



if __name__ == "__main__":
    unittest.main()
