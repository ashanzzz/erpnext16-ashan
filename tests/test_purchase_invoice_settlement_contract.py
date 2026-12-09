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
        for sheet1_col in ["序号", "发票号码", "发票日期", "发票类型", "发票项目", "金额", "税额", "合计", "购买方式", "支付方式"]:
            self.assertIn(sheet1_col, py_src)

        for sb in (APP_ROOT / "ashan_cn_procurement" / "workspace_sidebar").glob("*.json"):
            sb_data = json.loads(sb.read_text(encoding="utf-8"))
            pi_items = [item for item in sb_data.get("items", []) if item.get("label") == "采购发票"]
            self.assertEqual(len(pi_items), 1, f"{sb.name} missing 采购发票 link")
            self.assertEqual(pi_items[0]["link_type"], "Page", sb.name)
            self.assertEqual(pi_items[0]["link_to"], "purchase-invoice-center", sb.name)


if __name__ == "__main__":
    unittest.main()
