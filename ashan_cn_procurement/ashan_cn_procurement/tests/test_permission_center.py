# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Contract, runtime, and R4 baseline convergence tests for Permission Center."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    import frappe
    from frappe.tests.utils import FrappeTestCase

    HAS_FRAPPE = True
except ImportError:  # pragma: no cover - allows running static contract tests locally
    HAS_FRAPPE = False
    FrappeTestCase = unittest.TestCase  # type: ignore[misc, assignment]

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
PAGE_DIR = PKG / "ashan_cn_procurement" / "page"
PC_DIR = PAGE_DIR / "permission_center"


class TestPermissionCenterStaticContracts(unittest.TestCase):
    """Static UI/UX, R1, R2, R4, and governance contracts."""

    def test_permission_center_files_exist_and_exclude_static_samples(self):
        js_text = (PC_DIR / "permission_center.js").read_text(encoding="utf-8")
        css_text = (PC_DIR / "permission_center.css").read_text(encoding="utf-8")
        page_json = json.loads((PC_DIR / "permission_center.json").read_text(encoding="utf-8"))

        self.assertEqual(page_json.get("page_name"), "permission-center")
        self.assertEqual([r.get("role") for r in page_json.get("roles", [])], ["System Manager"])

        banned_samples = (
            "祺富汽配",
            "张淑芬",
            "王志强",
            "赵建国",
            "周小军",
            "陈雅婷",
            "刘大伟",
            "韩新宇",
            "ashan.cn",
            "QF-00",
            "JZ-00",
        )
        for token in banned_samples:
            self.assertNotIn(token, js_text)
            self.assertNotIn(token, css_text)

        self.assertNotIn("backdrop-filter", css_text)
        self.assertIsNone(re.search(r"\bstyle\s*=", js_text))
        # R1: no explanatory Chinese parentheses in UI labels
        self.assertNotIn("（", js_text)
        self.assertNotIn("）", js_text)
        # R1: only two main view tabs
        tabs = re.findall(r'class="pc-main-tab[^"]*"[^>]*data-tab="([^"]+)"', js_text)
        self.assertEqual(tabs, ["groups", "people"])
        # Direct multi-select checkboxes for Company Scope without redundant single/multi mode toggle
        self.assertNotIn("drawerScopeMode", js_text)
        self.assertNotIn("data-scope-mode", js_text)
        self.assertNotIn("四档矩阵", js_text)

    def test_r4_page_json_roles_exclude_purchase_and_stock_where_required(self):
        restricted_finance = {
            "qifu_billing_workbench": {"Purchase Manager", "Purchase User"},
            "jizhong_billing_workbench": {"Purchase Manager", "Purchase User"},
            "reimbursement_picker": {"Purchase Manager", "Purchase User"},
            "wire_transfer_picker": {
                "Purchase Manager",
                "Purchase User",
                "Stock Manager",
                "Stock User",
            },
        }
        for folder, forbidden in restricted_finance.items():
            data = json.loads((PAGE_DIR / folder / f"{folder}.json").read_text(encoding="utf-8"))
            roles = {r.get("role") for r in data.get("roles", [])}
            self.assertFalse(
                roles & forbidden,
                f"{folder}.json still grants forbidden roles: {sorted(roles & forbidden)}",
            )

    def test_accounting_workspace_is_role_restricted(self):
        ws_path = PKG / "ashan_cn_procurement" / "workspace" / "accounting_and_finance" / "accounting_and_finance.json"
        ws_data = json.loads(ws_path.read_text(encoding="utf-8"))
        self.assertEqual(ws_data.get("public"), 0)
        ws_roles = {r.get("role") for r in ws_data.get("roles", [])}
        self.assertEqual(ws_roles, {"System Manager", "Accounts Manager", "Accounts User"})
        self.assertFalse(ws_roles & {"Purchase Manager", "Purchase User", "Stock Manager", "Stock User"})

    def test_restricted_access_group_schema_has_unified_fields(self):
        rag_path = PKG / "ashan_cn_procurement" / "doctype" / "restricted_access_group" / "restricted_access_group.json"
        rag_user_path = PKG / "ashan_cn_procurement" / "doctype" / "restricted_access_group_user" / "restricted_access_group_user.json"
        rag_fields = {f["fieldname"] for f in json.loads(rag_path.read_text(encoding="utf-8")).get("fields", [])}
        rag_user_fields = {f["fieldname"] for f in json.loads(rag_user_path.read_text(encoding="utf-8")).get("fields", [])}

        self.assertTrue(
            {
                "allow_confidential",
                "allow_confidential_staff",
                "allow_confidential_manager",
                "mask_stock_amount",
                "manager_role_profile",
                "staff_role_profile",
                "page_permissions_json",
            }
            <= rag_fields
        )
        self.assertIn("tier", rag_user_fields)

        setup_src = (ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "setup.py").read_text(encoding="utf-8")
        self.assertIn('"Material Request":', setup_src)
        self.assertIn('"Purchase Order":', setup_src)
        self.assertIn('"fieldname": "custom_is_restricted_doc"', setup_src)

    def test_permission_center_mounted_in_home_sidebar_system_management(self):
        home_path = PKG / "ashan_cn_procurement" / "workspace_sidebar" / "home.json"
        items = json.loads(home_path.read_text(encoding="utf-8")).get("items", [])
        sys_sec_idx = next(
            (i for i, row in enumerate(items) if row.get("type") == "Section Break" and row.get("label") == "系统管理"),
            None,
        )
        self.assertIsNotNone(sys_sec_idx, "home.json must define 系统管理 Section Break")
        self.assertEqual(items[sys_sec_idx].get("icon"), "lock")
        self.assertLess(sys_sec_idx + 1, len(items))
        pc_item = items[sys_sec_idx + 1]
        self.assertEqual(pc_item.get("link_type"), "Page")
        self.assertEqual(pc_item.get("link_to"), "permission-center")
        self.assertEqual(pc_item.get("label"), "权限中心")
        self.assertEqual(pc_item.get("child"), 1)

    def test_permission_center_has_p2p_if_owner_and_flag_controls(self):
        js_text = (PC_DIR / "permission_center.js").read_text(encoding="utf-8")
        css_text = (PC_DIR / "permission_center.css").read_text(encoding="utf-8")
        auth_src = (PKG / "services" / "authorization_service.py").read_text(encoding="utf-8")

        for selector in (
            "#pc-dr-p2p-owner-list",
            "pc-dr-p2p-owner-input",
            "#pc-role-if-owner-drawer",
            "#pc-btn-open-role-if-owner",
            "#pc-p2p-flags-drawer",
            "#pc-btn-p2p-rollback",
            "save_p2p_if_owner_policy",
            "set_procurement_p2p_flags",
            "p2p_flags:",
        ):
            self.assertIn(selector, js_text)

        self.assertIn(".pc-role-policy-card", css_text)
        self.assertIn('"Payment Entry"', auth_src)
        self.assertIn("def can_view_procurement_commercial_info", auth_src)
        self.assertIn("def ensure_p2p_baseline_permissions", auth_src)
        self.assertIn("def is_p2p_owner_only", auth_src)
        self.assertIn("def save_p2p_if_owner_policy", auth_src)
        self.assertIn("def set_procurement_p2p_flags", auth_src)


@unittest.skipUnless(HAS_FRAPPE, "Frappe runtime is required for server-side authorization tests")
class TestPermissionCenterRuntime(FrappeTestCase):
    """Server-side Permission Center, superposition, company scope, and R4 guard tests."""

    def test_non_system_manager_cannot_access_permission_center_apis(self):
        from ashan_cn_procurement.services import authorization_service

        with (
            patch.object(authorization_service, "_current_user", return_value="purchase.user@example.invalid"),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User"]),
        ):
            with self.assertRaises(frappe.PermissionError):
                authorization_service.get_permission_center_bootstrap()
            with self.assertRaises(frappe.PermissionError):
                authorization_service.save_permission_group({"group_name": "非法组", "perms": {}})
            with self.assertRaises(frappe.PermissionError):
                authorization_service.save_user_permission_scope("purchase.user@example.invalid", [], [])
            with self.assertRaises(frappe.PermissionError):
                authorization_service.simulate_permission_sandbox(
                    "purchase.user@example.invalid", "qifu-billing-workbench", "天津吉众科技有限公司", "read"
                )

    def test_multi_group_superposition_and_security_flags(self):
        from ashan_cn_procurement.services import authorization_service

        fake_groups = [
            {
                "name": "仓库组",
                "group_name": "仓库组",
                "is_active": 1,
                "description": "",
                "allow_confidential": 0,
                "mask_stock_amount": 1,
                "manager_role_profile": "仓库组-管理",
                "staff_role_profile": "仓库组-员工",
                "perms": {
                    "stock-ledger-workbench": {"staff": 1, "manager": 2},
                    "material-receipt-workbench": {"staff": 2, "manager": 3},
                },
                "member_tiers": {"multi@example.invalid": "staff"},
            },
            {
                "name": "财务督导组",
                "group_name": "财务督导组",
                "is_active": 1,
                "description": "",
                "allow_confidential": 1,
                "mask_stock_amount": 0,
                "manager_role_profile": "财务督导组-管理",
                "staff_role_profile": "财务督导组-员工",
                "perms": {
                    "stock-ledger-workbench": {"staff": 2, "manager": 3},
                    "qifu-billing-workbench": {"staff": 1, "manager": 3},
                },
                "member_tiers": {"multi@example.invalid": "manager"},
            },
        ]

        with (
            patch.object(authorization_service, "_load_permission_groups_runtime", return_value=fake_groups),
            patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_page_baseline_roles", return_value=set()),
        ):
            self.assertEqual(
                authorization_service.get_user_page_tier("stock-ledger-workbench", user="multi@example.invalid"),
                3,
            )
            self.assertEqual(
                authorization_service.get_user_page_tier("material-receipt-workbench", user="multi@example.invalid"),
                2,
            )
            self.assertTrue(authorization_service.can_access_page("qifu-billing-workbench", "lock", user="multi@example.invalid"))
            self.assertTrue(authorization_service.can_view_confidential_expenses("multi@example.invalid"))
            self.assertFalse(authorization_service.should_mask_stock_amounts("multi@example.invalid"))

    def test_stock_amount_masking_for_warehouse_roles(self):
        from ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench import stock_ledger_workbench
        from ashan_cn_procurement.services import authorization_service

        with (
            patch.object(authorization_service, "_current_user", return_value="stock.user@example.invalid"),
            patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Stock User"]),
        ):
            self.assertTrue(authorization_service.should_mask_stock_amounts("stock.user@example.invalid"))

            with (
                patch.object(stock_ledger_workbench, "assert_page_access"),
                patch.object(stock_ledger_workbench, "assert_company_access"),
                patch.object(stock_ledger_workbench, "has_restricted_access", return_value=False),
                patch.object(stock_ledger_workbench, "get_allowed_companies", return_value={"天津吉众科技有限公司"}),
                patch.object(
                    stock_ledger_workbench.frappe.db,
                    "sql",
                    side_effect=[
                        [
                            frappe._dict(
                                item_code="ITEM-001",
                                warehouse="主仓",
                                opening_qty=10.0,
                                opening_val=1200.0,
                            )
                        ],
                        [
                            frappe._dict(
                                item_code="ITEM-001",
                                warehouse="主仓",
                                in_qty=5.0,
                                in_val=600.0,
                                out_qty=2.0,
                                out_val=240.0,
                            )
                        ],
                        [
                            frappe._dict(
                                item_code="ITEM-001",
                                item_name="测试轴承",
                                item_group="标准件",
                                stock_uom="Nos",
                                spec="6205",
                            )
                        ],
                        [
                            frappe._dict(
                                name="标准件",
                                parent_item_group="All Item Groups",
                                is_group=0,
                                lft=2,
                                rgt=3,
                            )
                        ],
                    ],
                ),
                patch.object(stock_ledger_workbench.frappe, "get_all", return_value=[]),
            ):
                summary = stock_ledger_workbench.get_stock_summary(
                    company="天津吉众科技有限公司",
                    from_date="2026-12-01",
                    to_date="2026-12-28",
                )
                self.assertFalse(summary["can_view_amount"])
                self.assertTrue(summary["mask_stock_amount"])
                for key in ("total_opening_val", "total_in_val", "total_out_val", "total_closing_val"):
                    self.assertNotIn(key, summary["kpis"])
                self.assertEqual(len(summary["items"]), 1)
                for key in ("opening_rate", "opening_val", "in_rate", "in_val", "out_rate", "out_val", "closing_rate", "closing_val"):
                    self.assertNotIn(key, summary["items"][0])
                for key in ("opening_val", "in_val", "out_val", "closing_val"):
                    self.assertNotIn(key, summary["groups"][0]["subtotals"])

                with patch.object(
                    stock_ledger_workbench.frappe.db,
                    "sql",
                    side_effect=[
                        [
                            frappe._dict(
                                name="SLE-001",
                                item_code="ITEM-001",
                                item_name="测试轴承",
                                spec="6205",
                                stock_uom="Nos",
                                warehouse="主仓",
                                posting_date="2026-12-10",
                                posting_time="10:00:00",
                                voucher_type="Stock Entry",
                                voucher_no="MAT-STE-0001",
                                actual_qty=-5.0,
                                qty_after_transaction=15.0,
                                valuation_rate=120.0,
                                incoming_rate=120.0,
                                stock_value_difference=-600.0,
                                stock_value=1800.0,
                                batch_no="",
                                serial_no="",
                                is_restricted=0,
                            )
                        ],
                        [(1,)],
                    ],
                ):
                    ledger = stock_ledger_workbench.get_stock_ledger_entries(
                        company="天津吉众科技有限公司",
                        from_date="2026-12-01",
                        to_date="2026-12-28",
                    )
                self.assertFalse(ledger["can_view_amount"])
                self.assertTrue(ledger["mask_stock_amount"])
                self.assertEqual(len(ledger["entries"]), 1)
                for leaked in ("rate", "stock_value_difference", "stock_value"):
                    self.assertNotIn(leaked, ledger["entries"][0])

                mock_item = frappe._dict(
                    name="ITEM-001",
                    item_name="测试轴承",
                    item_group="标准件",
                    stock_uom="Nos",
                    description="6205",
                )
                with (
                    patch.object(stock_ledger_workbench.frappe, "get_doc", return_value=mock_item),
                    patch.object(
                        stock_ledger_workbench.frappe.db,
                        "sql",
                        side_effect=[
                            [frappe._dict(op_qty=10.0, op_val=1200.0)],
                            [
                                frappe._dict(
                                    name="SLE-002",
                                    posting_date="2026-12-10",
                                    posting_time="10:00:00",
                                    voucher_type="Stock Entry",
                                    voucher_no="MAT-STE-0001",
                                    warehouse="主仓",
                                    actual_qty=-2.0,
                                    qty_after_transaction=8.0,
                                    incoming_rate=120.0,
                                    valuation_rate=120.0,
                                    stock_value=960.0,
                                    stock_value_difference=-240.0,
                                    is_restricted=0,
                                )
                            ],
                        ],
                    ),
                ):
                    history = stock_ledger_workbench.get_item_quick_history(
                        company="天津吉众科技有限公司",
                        item_code="ITEM-001",
                        from_date="2026-12-01",
                        to_date="2026-12-28",
                    )
                self.assertFalse(history["can_view_amount"])
                self.assertNotIn("rate", history["opening"])
                self.assertNotIn("val", history["opening"])
                self.assertNotIn("val", history["current_in"])
                self.assertNotIn("val", history["current_out"])
                self.assertNotIn("rate", history["closing"])
                self.assertNotIn("val", history["closing"])
                self.assertEqual(len(history["movements"]), 1)
                for leaked in ("rate", "stock_value_difference", "stock_value"):
                    self.assertNotIn(leaked, history["movements"][0])

                mock_doc = frappe._dict(
                    name="MAT-STE-0001",
                    doctype="Stock Entry",
                    stock_entry_type="Material Issue",
                    purpose="Material Issue",
                    docstatus=1,
                    company="天津吉众科技有限公司",
                    posting_date="2026-12-10",
                    posting_time="10:00:00",
                    remarks="领料",
                    items=[
                        frappe._dict(
                            item_code="ITEM-001",
                            item_name="测试轴承",
                            description="6205",
                            qty=5,
                            uom="Nos",
                            s_warehouse="主仓",
                            rate=120.0,
                            amount=600.0,
                        )
                    ],
                )
                with (
                    patch.object(stock_ledger_workbench.frappe.db, "exists", return_value=True),
                    patch.object(stock_ledger_workbench.frappe, "get_doc", return_value=mock_doc),
                ):
                    detail = stock_ledger_workbench.get_voucher_quick_detail("Stock Entry", "MAT-STE-0001")
                self.assertFalse(detail["can_view_amount"])
                self.assertNotIn("total_amount", detail)
                self.assertNotIn("rate", detail["items"][0])
                self.assertNotIn("amount", detail["items"][0])

    def test_purchase_role_blocked_from_restricted_finance_workbenches_and_apis(self):
        from ashan_cn_procurement import boot
        from ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench import (
            jizhong_billing_workbench,
        )
        from ashan_cn_procurement.ashan_cn_procurement.page.qifu_billing_workbench import (
            qifu_billing_workbench,
        )
        from ashan_cn_procurement.reimbursement import api as reimbursement_api
        from ashan_cn_procurement.services import (
            authorization_service,
            billing_export_service,
            billing_recurring_service,
            reimbursement_picker_service,
            wire_transfer_service,
        )

        with (
            patch.object(authorization_service, "_current_user", return_value="purchase.user@example.invalid"),
            patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User"]),
            patch.object(
                authorization_service,
                "_get_page_baseline_roles",
                return_value={"System Manager", "Accounts Manager", "Accounts User"},
            ),
        ):
            with patch.object(boot, "_can_read_any", return_value=True):
                for pname in (
                    "qifu-billing-workbench",
                    "jizhong-billing-workbench",
                    "reimbursement-picker",
                    "wire-transfer-picker",
                    "permission-center",
                ):
                    self.assertFalse(
                        boot._can_view_sidebar_item(
                            {"type": "Link", "link_type": "Page", "link_to": pname},
                            user="purchase.user@example.invalid",
                            is_system_manager=False,
                            home_route="/desk/Workspaces/Procurement Management",
                        ),
                        f"Purchase User must not see sidebar item {pname}",
                    )

            calls = [
                lambda: qifu_billing_workbench.get_qifu_billing_data("2026-12"),
                lambda: jizhong_billing_workbench.get_jizhong_billing_data("2026-12"),
                lambda: billing_export_service.export_qifu_billing_excel("2026-12"),
                lambda: billing_export_service.export_jizhong_billing_excel("2026-12"),
                lambda: billing_recurring_service.get_recurring_configs("天津吉众科技有限公司"),
                lambda: reimbursement_picker_service.get_reimbursement_picker_overview_kpis(),
                lambda: reimbursement_api.get_quick_pay_accounts("天津吉众科技有限公司"),
                lambda: wire_transfer_service.get_wire_transfer_overview_kpis(),
            ]
            for fn in calls:
                with self.assertRaises(frappe.PermissionError):
                    fn()

    def test_initial_company_scope_from_employee_without_overwriting_others(self):
        from ashan_cn_procurement.services import authorization_service

        inserted_docs: list[dict] = []

        def fake_new_doc(doctype):
            doc = MagicMock()
            doc.doctype = doctype
            doc.insert.side_effect = lambda: inserted_docs.append(
                {
                    "user": doc.user,
                    "allow": doc.allow,
                    "for_value": doc.for_value,
                    "apply_to_all_doctypes": doc.apply_to_all_doctypes,
                }
            )
            return doc

        with (
            patch.object(authorization_service.frappe.db, "exists", return_value=True),
            patch.object(authorization_service, "_table_exists_safe", return_value=True),
            patch.object(authorization_service, "_company_values_from_user_permissions", return_value=set()),
            patch.object(
                authorization_service.frappe.db,
                "get_value",
                return_value="天津祺富机械加工有限公司",
            ),
            patch.object(authorization_service.frappe, "new_doc", side_effect=fake_new_doc),
        ):
            granted = authorization_service._ensure_initial_company_scope("new.emp@example.invalid")

        self.assertEqual(granted, "天津祺富机械加工有限公司")
        self.assertEqual(
            inserted_docs,
            [
                {
                    "user": "new.emp@example.invalid",
                    "allow": "Company",
                    "for_value": "天津祺富机械加工有限公司",
                    "apply_to_all_doctypes": 1,
                }
            ],
        )

        # Existing User Permission must never be overwritten.
        inserted_docs.clear()
        with (
            patch.object(authorization_service.frappe.db, "exists", return_value=True),
            patch.object(
                authorization_service,
                "_company_values_from_user_permissions",
                return_value={"天津吉众科技有限公司"},
            ),
            patch.object(authorization_service.frappe, "new_doc", side_effect=fake_new_doc),
        ):
            granted_existing = authorization_service._ensure_initial_company_scope("existing@example.invalid")

        self.assertIsNone(granted_existing)
        self.assertEqual(inserted_docs, [])

    def test_sandbox_simulation_and_confidential_filter(self):
        from ashan_cn_procurement.services import authorization_service, billing_recurring_service

        with (
            patch.object(authorization_service, "_current_user", return_value="Administrator"),
            patch.object(authorization_service.frappe.db, "exists", return_value=True),
            patch.object(authorization_service, "_has_system_access", side_effect=lambda u: u == "Administrator"),
            patch.object(authorization_service, "get_user_page_tier", return_value=1),
            patch.object(authorization_service, "get_allowed_companies", return_value={"天津吉众科技有限公司"}),
            patch.object(authorization_service, "should_mask_stock_amounts", return_value=True),
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            verdict_cross = authorization_service.simulate_permission_sandbox(
                user_id="staff@example.invalid",
                page_name="stock-ledger-workbench",
                company="天津祺富机械加工有限公司",
                action="read",
            )
            self.assertFalse(verdict_cross["allowed"])
            self.assertEqual(verdict_cross["http_status"], 403)

            verdict_ok = authorization_service.simulate_permission_sandbox(
                user_id="staff@example.invalid",
                page_name="stock-ledger-workbench",
                company="天津吉众科技有限公司",
                action="read",
            )
            self.assertTrue(verdict_ok["allowed"])
            self.assertEqual(verdict_ok["http_status"], 200)
            self.assertTrue(verdict_ok["mask_stock_amount"])

        self.assertTrue(
            billing_recurring_service._is_confidential_billing_entry(
                linked_rr={"title": "2026-12 会计工资", "custom_is_restricted_doc": 0}
            )
        )
        self.assertTrue(
            billing_recurring_service._is_confidential_billing_entry(
                linked_rr={"title": "普通费用", "custom_is_restricted_doc": 1}
            )
        )
        self.assertFalse(
            billing_recurring_service._is_confidential_billing_entry(
                linked_rr={"title": "办公用品采购", "custom_is_restricted_doc": 0},
                voucher_remark="打印纸",
            )
        )

    def test_closing_meal_print_studio_and_baseline_page_tiers(self):
        from ashan_cn_procurement.patches.v2_7 import converge_permission_baseline
        from ashan_cn_procurement.services import authorization_service

        # Baseline page roles convergence includes contract-workbench & meal-settlement-workbench
        self.assertEqual(
            set(converge_permission_baseline.BASELINE_PAGE_ROLES.get("contract-workbench", [])),
            {"Accounts Manager", "Purchase Manager", "Stock Manager", "System Manager"},
        )
        self.assertEqual(
            set(converge_permission_baseline.BASELINE_PAGE_ROLES.get("meal-settlement-workbench", [])),
            {"Accounts Manager", "HR Manager", "HR User", "Payroll Manager", "Payroll Operator", "System Manager"},
        )
        self.assertEqual(
            converge_permission_baseline.BASELINE_PAGE_ROLES.get("permission-center"),
            ["System Manager"],
        )

        # Tier resolution alignment for closing, meal, print-template-studio, permission-center
        tier_cases = [
            ("monthly-closing-center", ["Compliance Manager"], 3),
            ("monthly-closing-center", ["HR Manager"], 3),
            ("monthly-closing-center", ["Compliance Operator"], 2),
            ("monthly-closing-center", ["HR User"], 2),
            ("monthly-closing-center", ["Accounts User"], 2),
            ("monthly-closing-center", ["Purchase User"], 0),
            ("monthly-closing-center", ["Stock User"], 0),
            ("meal-settlement-workbench", ["HR Manager"], 3),
            ("meal-settlement-workbench", ["Accounts Manager"], 3),
            ("meal-settlement-workbench", ["Payroll Manager"], 3),
            ("meal-settlement-workbench", ["HR User"], 2),
            ("meal-settlement-workbench", ["Payroll Operator"], 2),
            ("meal-settlement-workbench", ["Accounts User"], 0),
            ("meal-settlement-workbench", ["Purchase User"], 0),
            ("print-template-studio", ["Accounts Manager"], 3),
            ("print-template-studio", ["Accounts User"], 0),
            ("print-template-studio", ["Purchase User"], 0),
            ("print-template-studio", ["Stock User"], 0),
            ("permission-center", ["Accounts Manager"], 0),
            ("permission-center", ["System Manager"], 3),
        ]
        for page_name, roles, expected_tier in tier_cases:
            with self.subTest(page=page_name, roles=roles):
                with (
                    patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
                    patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
                    patch.object(authorization_service.frappe, "get_roles", return_value=roles),
                    patch.object(authorization_service, "_get_page_baseline_roles", return_value=set()),
                ):
                    actual_tier = authorization_service.get_user_page_tier(
                        page_name, user="tier.probe@example.invalid"
                    )
                    self.assertEqual(actual_tier, expected_tier)
                    self.assertEqual(
                        authorization_service.can_access_page(
                            page_name, "read", user="tier.probe@example.invalid"
                        ),
                        expected_tier >= 1,
                    )

    def test_native_14_flag_export_separation_and_if_owner_union(self):
        from ashan_cn_procurement.services import authorization_service

        read_export_only = authorization_service._normalize_flags_dict({"read": 1, "select": 1, "report": 1, "export": 1})
        write_no_export = authorization_service._normalize_flags_dict({"create": 1, "write": 1, "submit": 1, "export": 0})
        owner_only_flags = authorization_service._normalize_flags_dict({"create": 1, "write": 1, "if_owner": 1})

        fake_groups = [
            {
                "name": "审计复核组",
                "group_name": "审计复核组",
                "is_active": 1,
                "allow_confidential": 0,
                "allow_confidential_staff": 0,
                "allow_confidential_manager": 1,
                "mask_stock_amount": 1,
                "perms": {
                    "qifu-billing-workbench": {
                        "staff": 2,
                        "manager": 3,
                        "staff_flags": read_export_only,
                        "manager_flags": authorization_service._tier_int_to_flags(3),
                    },
                    "stock-ledger-workbench": {
                        "staff": 2,
                        "manager": 3,
                        "staff_flags": write_no_export,
                        "manager_flags": authorization_service._tier_int_to_flags(3),
                    },
                    "procurement-picker": {
                        "staff": 2,
                        "manager": 3,
                        "staff_flags": owner_only_flags,
                        "manager_flags": authorization_service._tier_int_to_flags(3),
                    },
                },
                "member_tiers": {"staff.audit@example.invalid": "staff", "mgr.audit@example.invalid": "manager"},
            }
        ]

        with (
            patch.object(authorization_service, "_load_permission_groups_runtime", return_value=fake_groups),
            patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_page_baseline_roles", return_value=set()),
        ):
            # Staff: Read + Export ONLY on qifu-billing-workbench (no create/write/submit/delete/lock)
            self.assertTrue(authorization_service.can_access_page("qifu-billing-workbench", "read", user="staff.audit@example.invalid"))
            self.assertTrue(authorization_service.can_access_page("qifu-billing-workbench", "export", user="staff.audit@example.invalid"))
            self.assertFalse(authorization_service.can_access_page("qifu-billing-workbench", "create", user="staff.audit@example.invalid"))
            self.assertFalse(authorization_service.can_access_page("qifu-billing-workbench", "write", user="staff.audit@example.invalid"))
            self.assertFalse(authorization_service.can_access_page("qifu-billing-workbench", "lock", user="staff.audit@example.invalid"))

            # Staff: Create + Write + Submit WITHOUT Export on stock-ledger-workbench
            self.assertTrue(authorization_service.can_access_page("stock-ledger-workbench", "create", user="staff.audit@example.invalid"))
            self.assertTrue(authorization_service.can_access_page("stock-ledger-workbench", "write", user="staff.audit@example.invalid"))
            self.assertTrue(authorization_service.can_access_page("stock-ledger-workbench", "submit", user="staff.audit@example.invalid"))
            self.assertFalse(authorization_service.can_access_page("stock-ledger-workbench", "export", user="staff.audit@example.invalid"))
            self.assertFalse(authorization_service.can_access_page("stock-ledger-workbench", "delete", user="staff.audit@example.invalid"))

            # Staff: if_owner preserved when only owner-scoped group grants read
            proc_flags = authorization_service.get_user_page_flags("procurement-picker", user="staff.audit@example.invalid")
            self.assertEqual(proc_flags["if_owner"], 1)

            # Per-tier Restricted Document visibility: staff blocked, manager allowed
            self.assertFalse(authorization_service.can_view_confidential_expenses("staff.audit@example.invalid"))
            self.assertTrue(authorization_service.can_view_confidential_expenses("mgr.audit@example.invalid"))

    def test_restricted_doc_query_hook_and_downstream_inheritance(self):
        from ashan_cn_procurement.services import authorization_service

        with (
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "can_view_all_mr", return_value=True),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
        ):
            sql_cond = authorization_service.restricted_doc_permission_query_conditions(
                user="staff@example.invalid", doctype="Material Request"
            )
            self.assertEqual(sql_cond, "COALESCE(`tabMaterial Request`.custom_is_restricted_doc, 0) = 0")
            self.assertFalse(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Material Request", custom_is_restricted_doc=1),
                    ptype="read",
                    user="staff@example.invalid",
                )
            )
            self.assertTrue(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Material Request", custom_is_restricted_doc=0),
                    ptype="read",
                    user="staff@example.invalid",
                )
            )

        with (
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=True),
            patch.object(authorization_service, "can_view_all_mr", return_value=True),
        ):
            self.assertEqual(
                authorization_service.restricted_doc_permission_query_conditions(
                    user="boss@example.invalid", doctype="Material Request"
                ),
                "",
            )
            self.assertTrue(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Material Request", custom_is_restricted_doc=1),
                    ptype="read",
                    user="boss@example.invalid",
                )
            )

        # Downstream inheritance from Material Request -> Purchase Order
        po_doc = frappe._dict(
            doctype="Purchase Order",
            name="PO-TEST-001",
            custom_is_restricted_doc=0,
            items=[frappe._dict(item_code="WL-00001", material_request="MR-SECRET-001")],
            is_new=lambda: True,
        )
        fake_meta = MagicMock()
        fake_meta.has_field.return_value = True
        with (
            patch.object(authorization_service.frappe, "get_meta", return_value=fake_meta),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
            patch.object(
                authorization_service.frappe.db,
                "get_value",
                side_effect=lambda dt, nm, fld=None: 1 if (dt == "Material Request" and nm == "MR-SECRET-001") else 0,
            ),
        ):
            authorization_service.inherit_restricted_doc_flag(po_doc)
            self.assertEqual(po_doc.custom_is_restricted_doc, 1)

    def test_hooks_register_restricted_doc_guards_and_pic_export_gate(self):
        hooks_src = (PKG / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("permission_query_conditions", hooks_src)
        self.assertIn("has_permission", hooks_src)
        self.assertIn("restricted_doc_permission_query_conditions", hooks_src)
        self.assertIn("has_restricted_doc_permission", hooks_src)
        self.assertIn("inherit_restricted_doc_flag", hooks_src)
        for dt in (
            "Material Request",
            "Purchase Order",
            "Purchase Receipt",
            "Purchase Invoice",
            "Reimbursement Request",
            "Stock Entry",
            "Delivery Note",
            "Item",
        ):
            self.assertIn(f'"{dt}"', hooks_src)

        pic_py = (PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.py").read_text(encoding="utf-8")
        self.assertIn('assert_page_access("purchase-invoice-center", "export")', pic_py)

    def test_p2p_split_page_dual_read_inheritance_and_baseline_isolation(self):
        from ashan_cn_procurement.services import authorization_service

        buyer_perms = {
            "material-request-workbench": {"staff": 2, "manager": 3},
            "procurement-execution-workbench": {"staff": 2, "manager": 3},
        }
        self.assertEqual(
            authorization_service._resolve_group_page_pair(buyer_perms, "purchase-order-workbench"),
            {"staff": 2, "manager": 3},
        )
        self.assertEqual(
            authorization_service._resolve_group_page_pair(buyer_perms, "payment-entry-workbench"),
            {},
        )

        finance_perms = {
            "purchase-invoice-center": {"staff": 2, "manager": 3},
            "qifu-billing-workbench": {"staff": 1, "manager": 3},
            "procurement-execution-workbench": {"staff": 2, "manager": 3},
        }
        self.assertEqual(
            authorization_service._resolve_group_page_pair(finance_perms, "payment-entry-workbench"),
            {"staff": 2, "manager": 3},
        )
        self.assertEqual(
            authorization_service._resolve_group_page_pair(finance_perms, "purchase-order-workbench"),
            {},
        )

        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User", "Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            self.assertEqual(authorization_service.get_user_page_tier("purchase-order-workbench", "buyer@example.invalid"), 2)
            self.assertEqual(authorization_service.get_user_page_tier("payment-entry-workbench", "buyer@example.invalid"), 0)

        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Accounts Manager", "Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            self.assertEqual(authorization_service.get_user_page_tier("payment-entry-workbench", "acc@example.invalid"), 3)

    def test_can_view_procurement_commercial_info_roles_and_groups(self):
        from ashan_cn_procurement.services import authorization_service

        for commercial_role in (
            "System Manager",
            "Purchase User",
            "Purchase Manager",
            "Accounts User",
            "Accounts Manager",
        ):
            with (
                patch.object(authorization_service.frappe, "get_roles", return_value=[commercial_role, "Desk User"]),
                patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            ):
                self.assertTrue(
                    authorization_service.can_view_procurement_commercial_info("probe@example.invalid"),
                    f"{commercial_role} should view procurement commercial info",
                )

        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Stock User", "Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            self.assertFalse(authorization_service.can_view_procurement_commercial_info("stock@example.invalid"))

        buyer_group = [
            {
                "group": {
                    "group_name": "采购协同组",
                    "perms": {"purchase-order-workbench": {"staff": 2, "manager": 3}},
                },
                "tier": "staff",
            }
        ]
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=buyer_group),
        ):
            self.assertTrue(authorization_service.can_view_procurement_commercial_info("group.buyer@example.invalid"))

        mr_only_group = [
            {
                "group": {
                    "group_name": "仅申请组",
                    "perms": {"material-request-workbench": {"staff": 2, "manager": 3}},
                },
                "tier": "staff",
            }
        ]
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=mr_only_group),
        ):
            self.assertFalse(authorization_service.can_view_procurement_commercial_info("mr.only@example.invalid"))

    def test_mr_and_rr_if_owner_isolation_and_authorized_all_view(self):
        from ashan_cn_procurement.services import authorization_service

        # Ordinary employee (Desk User only) -> owner-only on both MR and RR
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
        ):
            self.assertFalse(authorization_service.can_view_all_mr("emp@example.invalid"))
            self.assertFalse(authorization_service.can_view_all_rr("emp@example.invalid"))
            mr_cond = authorization_service.restricted_doc_permission_query_conditions(
                user="emp@example.invalid", doctype="Material Request"
            )
            rr_cond = authorization_service.restricted_doc_permission_query_conditions(
                user="emp@example.invalid", doctype="Reimbursement Request"
            )
            self.assertIn("COALESCE(`tabMaterial Request`.custom_is_restricted_doc, 0) = 0", mr_cond)
            self.assertIn("`tabMaterial Request`.owner = 'emp@example.invalid'", mr_cond)
            self.assertIn("`tabReimbursement Request`.owner = 'emp@example.invalid'", rr_cond)

            # Own MR/RR allowed, other user's MR/RR denied, new create allowed
            self.assertTrue(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Material Request", custom_is_restricted_doc=0, owner="emp@example.invalid"),
                    ptype="read",
                    user="emp@example.invalid",
                )
            )
            self.assertFalse(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Material Request", custom_is_restricted_doc=0, owner="other@example.invalid"),
                    ptype="read",
                    user="emp@example.invalid",
                )
            )
            self.assertFalse(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Reimbursement Request", custom_is_restricted_doc=0, owner="other@example.invalid"),
                    ptype="read",
                    user="emp@example.invalid",
                )
            )
            self.assertTrue(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Reimbursement Request", custom_is_restricted_doc=0, is_new=lambda: True),
                    ptype="create",
                    user="emp@example.invalid",
                )
            )

        # Purchase User sees all MR, still owner-only on RR
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User", "Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            self.assertTrue(authorization_service.can_view_all_mr("buyer@example.invalid"))
            self.assertFalse(authorization_service.can_view_all_rr("buyer@example.invalid"))

        # Accounts User sees all RR
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Accounts User", "Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
        ):
            self.assertTrue(authorization_service.can_view_all_rr("acc@example.invalid"))

        # Permission Center group with if_owner=0 on material-request-workbench grants all MR
        group_all_mr = [
            {
                "group": {
                    "group_name": "全览组",
                    "perms": {
                        "material-request-workbench": {
                            "staff": 2,
                            "manager": 3,
                            "staff_flags": {"read": 1, "if_owner": 0},
                        }
                    },
                },
                "tier": "staff",
            }
        ]
        with (
            patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=group_all_mr),
        ):
            self.assertTrue(authorization_service.can_view_all_mr("grp.mr@example.invalid"))

    def test_p2p_role_and_user_if_owner_strict_and_precedence(self):
        from ashan_cn_procurement.services import authorization_service

        role_map = {"Purchase User": ["Purchase Order", "Purchase Receipt"]}
        user_map = {"vip.mgr@example.invalid": ["Purchase Invoice"]}

        def fake_load_map(key):
            if key == authorization_service.P2P_ROLE_IF_OWNER_DEFAULT_KEY:
                return role_map
            if key == authorization_service.P2P_USER_IF_OWNER_DEFAULT_KEY:
                return user_map
            return {}

        with patch.object(authorization_service, "_load_p2p_if_owner_map", side_effect=fake_load_map):
            # System Manager / Administrator never restricted
            with (
                patch.object(authorization_service.frappe, "get_roles", return_value=["System Manager"]),
                patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            ):
                self.assertFalse(authorization_service.is_p2p_owner_only("Purchase Order", "Administrator"))
                self.assertFalse(authorization_service.is_p2p_owner_only("Purchase Invoice", "vip.mgr@example.invalid"))

            # Non-manager role restricted on PO & PR, collaborative on PI
            with (
                patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User", "Desk User"]),
                patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            ):
                self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Order", "buyer@example.invalid"))
                self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Receipt", "buyer@example.invalid"))
                self.assertFalse(authorization_service.is_p2p_owner_only("Purchase Invoice", "buyer@example.invalid"))

            # Manager role NOT checked in role_map stays collaborative, EXCEPT user_map override hits
            with (
                patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase Manager", "Purchase User"]),
                patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            ):
                self.assertFalse(authorization_service.is_p2p_owner_only("Purchase Order", "vip.mgr@example.invalid"))
                self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Invoice", "vip.mgr@example.invalid"))

            # Strict AND across Permission Center groups: one group with if_owner=1 cannot be nullified by another with if_owner=0
            mixed_groups = [
                {
                    "group": {
                        "group_name": "限制组",
                        "perms": {
                            "purchase-order-workbench": {
                                "staff": 2,
                                "manager": 3,
                                "staff_flags": {"read": 1, "write": 1, "if_owner": 1},
                            }
                        },
                    },
                    "tier": "staff",
                },
                {
                    "group": {
                        "group_name": "协同组",
                        "perms": {
                            "purchase-order-workbench": {
                                "staff": 2,
                                "manager": 3,
                                "staff_flags": {"read": 1, "write": 1, "if_owner": 0},
                            }
                        },
                    },
                    "tier": "staff",
                },
            ]
            with (
                patch.object(authorization_service.frappe, "get_roles", return_value=["Desk User"]),
                patch.object(authorization_service, "_get_user_active_group_memberships", return_value=mixed_groups),
            ):
                self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Order", "mixed@example.invalid"))

        # Query & has_permission hooks honor is_p2p_owner_only
        with (
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
            patch.object(authorization_service, "is_p2p_owner_only", return_value=True),
        ):
            po_cond = authorization_service.restricted_doc_permission_query_conditions(
                user="buyer@example.invalid", doctype="Purchase Order"
            )
            self.assertIn("`tabPurchase Order`.owner = 'buyer@example.invalid'", po_cond)
            self.assertFalse(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Purchase Order", custom_is_restricted_doc=0, owner="other@example.invalid"),
                    ptype="read",
                    user="buyer@example.invalid",
                )
            )
            self.assertTrue(
                authorization_service.has_restricted_doc_permission(
                    frappe._dict(doctype="Purchase Order", custom_is_restricted_doc=0, owner="buyer@example.invalid"),
                    ptype="read",
                    user="buyer@example.invalid",
                )
            )

    def test_payment_entry_restricted_doc_isolation_and_inheritance(self):
        from ashan_cn_procurement.services import authorization_service

        self.assertIn("Payment Entry", authorization_service.RESTRICTED_DOC_DOCTYPES)

        pe_via_pi = frappe._dict(
            doctype="Payment Entry",
            name="PE-TEST-001",
            custom_is_restricted_doc=0,
            references=[frappe._dict(reference_doctype="Purchase Invoice", reference_name="PI-SECRET-001")],
            is_new=lambda: True,
        )
        pe_via_rr = frappe._dict(
            doctype="Payment Entry",
            name="PE-TEST-002",
            custom_is_restricted_doc=0,
            reference_no="RR-SECRET-001",
            references=[],
            is_new=lambda: True,
        )
        fake_meta = MagicMock()
        fake_meta.has_field.return_value = True

        def fake_get_value(dt, nm, fld=None):
            if dt == "Purchase Invoice" and nm == "PI-SECRET-001":
                return 1
            if dt == "Reimbursement Request" and nm == "RR-SECRET-001":
                return 1
            return 0

        with (
            patch.object(authorization_service.frappe, "get_meta", return_value=fake_meta),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
            patch.object(authorization_service, "_table_exists_safe", return_value=True),
            patch.object(authorization_service.frappe.db, "get_value", side_effect=fake_get_value),
        ):
            with patch.object(authorization_service, "can_view_confidential_expenses", return_value=False):
                self.assertFalse(
                    authorization_service.has_restricted_doc_permission(pe_via_pi, ptype="read", user="staff@example.invalid")
                )
                self.assertFalse(
                    authorization_service.has_restricted_doc_permission(pe_via_rr, ptype="read", user="staff@example.invalid")
                )
                pe_sql = authorization_service.restricted_doc_permission_query_conditions(
                    user="staff@example.invalid", doctype="Payment Entry"
                )
                self.assertIn("COALESCE(`tabPayment Entry`.custom_is_restricted_doc, 0) = 0", pe_sql)
                self.assertIn("tabPayment Entry Reference", pe_sql)
                self.assertIn("tabReimbursement Request", pe_sql)

            with patch.object(authorization_service, "can_view_confidential_expenses", return_value=True):
                self.assertTrue(
                    authorization_service.has_restricted_doc_permission(pe_via_pi, ptype="read", user="boss@example.invalid")
                )

            # The synthetic source is absent from the site. Verify denial before testing propagation.
            with patch("ashan_cn_procurement.services.permission_query_service.permitted_document_names",
                       return_value=set()) as visible:
                with self.assertRaises(frappe.PermissionError):
                    authorization_service.inherit_restricted_doc_flag(pe_via_pi)
                visible.assert_called_once_with("Purchase Invoice", {"PI-SECRET-001"})
                self.assertEqual(pe_via_pi.custom_is_restricted_doc, 0)
                visible.return_value = {"PI-SECRET-001"}
                authorization_service.inherit_restricted_doc_flag(pe_via_pi)
            authorization_service.inherit_restricted_doc_flag(pe_via_rr)
            self.assertEqual(pe_via_pi.custom_is_restricted_doc, 1)
            self.assertEqual(pe_via_rr.custom_is_restricted_doc, 1)

    def test_save_p2p_if_owner_policy_and_flags_api_contracts(self):
        from ashan_cn_procurement.services import authorization_service

        # Non-System Manager must be blocked
        with (
            patch.object(authorization_service, "_current_user", return_value="buyer@example.invalid"),
            patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User"]),
        ):
            with self.assertRaises(frappe.PermissionError):
                authorization_service.save_p2p_if_owner_policy("role", "Purchase User", ["Purchase Order"])
            with self.assertRaises(frappe.PermissionError):
                authorization_service.set_procurement_p2p_flags({"native_mr": True})

        stored_defaults: dict[str, str] = {}

        def fake_get_default(key):
            return stored_defaults.get(key)

        def fake_set_default(key, val):
            stored_defaults[key] = val

        with (
            patch.object(authorization_service, "_current_user", return_value="Administrator"),
            patch.object(authorization_service.frappe.db, "get_default", side_effect=fake_get_default),
            patch.object(authorization_service.frappe.db, "set_default", side_effect=fake_set_default),
            patch.object(authorization_service.frappe.db, "exists", return_value=True),
            patch.object(authorization_service, "_sync_role_custom_docperm_if_owner", return_value=["Purchase Order"]) as sync_mock,
            patch.object(authorization_service, "_record_permission_audit"),
            patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
            patch.object(authorization_service, "_build_people_directory", return_value=[]),
            patch.object(authorization_service.frappe, "clear_cache"),
        ):
            with self.assertRaises(frappe.ValidationError):
                authorization_service.save_p2p_if_owner_policy("role", "System Manager", ["Purchase Order"])
            with self.assertRaises(frappe.ValidationError):
                authorization_service.save_p2p_if_owner_policy("role", "Purchase User", ["Material Request"])

            res_role = authorization_service.save_p2p_if_owner_policy(
                "role", "Purchase User", ["Purchase Order", "Purchase Receipt"]
            )
            self.assertEqual(
                res_role["p2p_if_owner_policy"]["role_map"]["Purchase User"],
                ["Purchase Order", "Purchase Receipt"],
            )
            sync_mock.assert_called_once_with("Purchase User", ["Purchase Order", "Purchase Receipt"])

            res_user = authorization_service.save_p2p_if_owner_policy(
                "user", "buyer@example.invalid", ["Purchase Invoice"]
            )
            self.assertEqual(
                res_user["p2p_if_owner_policy"]["user_map"]["buyer@example.invalid"],
                ["Purchase Invoice"],
            )

            with self.assertRaises(frappe.ValidationError):
                authorization_service.set_procurement_p2p_flags({"unknown_flag": True})

            flags_on = authorization_service.set_procurement_p2p_flags({"native_mr": True, "native_po": True})
            self.assertTrue(flags_on["flags"]["native_mr"])
            self.assertTrue(flags_on["flags"]["native_po"])
            self.assertFalse(flags_on["flags"]["native_pr"])

            # Simulate Frappe HTTP RPC frappe.get_newargs() stripping "flags"
            http_rpc_kwargs = {
                "p2p_flags": {"native_pr": True, "native_pi": True},
                "flags": {"native_rr": True},
            }
            http_rpc_kwargs.pop("flags", None)
            flags_http = authorization_service.set_procurement_p2p_flags(**http_rpc_kwargs)
            self.assertTrue(flags_http["flags"]["native_pr"])
            self.assertTrue(flags_http["flags"]["native_pi"])
            self.assertFalse(flags_http["flags"]["native_rr"])

            # Backwards compatibility when Python callers pass flags=... as keyword
            flags_kw = authorization_service.set_procurement_p2p_flags(flags={"native_rr": True})
            self.assertTrue(flags_kw["flags"]["native_rr"])

            flags_rolled_back = authorization_service.set_procurement_p2p_flags(rollback_all=True)
            self.assertTrue(flags_rolled_back["rollback_all"])
            for nk in authorization_service.P2P_NATIVE_STAGE_FLAG_KEYS:
                self.assertFalse(flags_rolled_back["flags"][nk])

    def test_ensure_p2p_baseline_permissions_idempotent(self):
        from ashan_cn_procurement.services import authorization_service

        inserted_rows: list[dict] = []

        def fake_new_doc(dt):
            doc = MagicMock()
            doc.doctype = dt
            doc.update.side_effect = lambda vals: [setattr(doc, k, v) for k, v in vals.items()]
            doc.insert.side_effect = lambda: inserted_rows.append(
                {
                    "parent": doc.parent,
                    "role": doc.role,
                    "read": doc.read,
                    "select": doc.select,
                    "create": doc.create,
                    "write": doc.write,
                    "submit": doc.submit,
                    "if_owner": doc.if_owner,
                    "delete": doc.delete,
                    "cancel": doc.cancel,
                }
            )
            return doc

        with (
            patch.object(authorization_service, "_table_exists_safe", return_value=True),
            patch.object(authorization_service.frappe.db, "exists", side_effect=lambda dt, flt=None: dt == "DocType" or (dt == "Custom DocPerm" and isinstance(flt, dict) and set(flt.keys()) == {"parent"})),
            patch.object(authorization_service.frappe.db, "get_value", return_value=None),
            patch.object(authorization_service.frappe, "new_doc", side_effect=fake_new_doc),
            patch.object(authorization_service.frappe, "clear_cache"),
        ):
            authorization_service.ensure_p2p_baseline_permissions()

        self.assertEqual(len(inserted_rows), 4)
        rows_by_parent = {row["parent"]: row for row in inserted_rows}
        self.assertEqual(
            set(rows_by_parent.keys()),
            {"Material Request", "Reimbursement Request", "Item", "Warehouse"},
        )
        for dt in ("Material Request", "Reimbursement Request"):
            row = rows_by_parent[dt]
            self.assertEqual(row["role"], "Desk User")
            self.assertEqual(row["if_owner"], 1)
            self.assertEqual(row["read"], 1)
            self.assertEqual(row["select"], 1)
            self.assertEqual(row["create"], 1)
            self.assertEqual(row["write"], 1)
            self.assertEqual(row["submit"], 1)
            self.assertEqual(row["delete"], 0)
            self.assertEqual(row["cancel"], 0)
        for dt in ("Item", "Warehouse"):
            row = rows_by_parent[dt]
            self.assertEqual(row["role"], "Desk User")
            self.assertEqual(row["if_owner"], 0)
            self.assertEqual(row["read"], 1)
            self.assertEqual(row["select"], 1)
            self.assertEqual(row["create"], 0)
            self.assertEqual(row["write"], 0)
            self.assertEqual(row["submit"], 0)
            self.assertEqual(row["delete"], 0)
            self.assertEqual(row["cancel"], 0)


if __name__ == "__main__":
    unittest.main()
