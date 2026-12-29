import copy
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import frappe

from ashan_cn_procurement import boot, hooks
from ashan_cn_procurement.boot import _prune_empty_sections
from ashan_cn_procurement.navigation_config import (
    DEFAULT_PROCUREMENT_P2P_FLAGS,
    get_procurement_p2p_flags,
    resolve_login_home_route,
    resolve_procurement_stage_route,
)
from ashan_cn_procurement.patches.v2_4 import install_unified_business_sidebar
from ashan_cn_procurement.services import authorization_service

LINKED_IDENTITY_FIELDS = ("type", "link_type", "link_to", "url", "filters", "route")


def _load_home_sidebar_items() -> list[dict]:
    home_json = (
        Path(__file__).resolve().parents[1]
        / "ashan_cn_procurement"
        / "workspace_sidebar"
        / "home.json"
    )
    return json.loads(home_json.read_text(encoding="utf-8"))["items"]


def _sidebar_item_key(item: dict) -> tuple:
    return tuple((field, item.get(field) or "") for field in LINKED_IDENTITY_FIELDS)


class TestBusinessNavigationV2(TestCase):
    def test_role_aware_login_routes(self):
        self.assertEqual(
            resolve_login_home_route(["System Manager"]),
            "/desk/Workspaces/Home",
        )
        self.assertEqual(
            resolve_login_home_route(["Purchase User"]),
            "/desk/Workspaces/Procurement Management",
        )
        self.assertEqual(
            resolve_login_home_route(["Stock User"]),
            "/desk/Workspaces/Stock and Inventory",
        )
        self.assertEqual(
            resolve_login_home_route(["Accounts User"]),
            "/desk/Workspaces/Accounting and Finance",
        )
        self.assertEqual(
            resolve_login_home_route(["Oil Card Operator"]),
            "/desk/oil-card-ledger",
        )
        self.assertEqual(
            resolve_login_home_route(["HR User"]),
            "/desk/Workspaces/Home",
        )

    def test_p2p_feature_flags_default_off_and_route_resolution(self):
        defaults = get_procurement_p2p_flags()
        self.assertEqual(defaults, DEFAULT_PROCUREMENT_P2P_FLAGS)
        self.assertFalse(any(defaults.values()))
        self.assertEqual(resolve_procurement_stage_route("po"), ["procurement-execution-workbench", "mr_to_po"])
        self.assertEqual(resolve_procurement_stage_route("pi"), ["procurement-execution-workbench", "pr_to_pi"])
        self.assertEqual(resolve_procurement_stage_route("rr"), ["procurement-execution-workbench", "pi_to_rr"])
        self.assertEqual(resolve_procurement_stage_route("pe"), ["procurement-execution-workbench", "pi_to_pay"])

        enabled = {"stage_po_workbench": "1", "stage_pi_center_split": True, "stage_rr_pay_split": 1}
        self.assertEqual(resolve_procurement_stage_route("po", enabled), ["purchase-order-workbench"])
        self.assertEqual(resolve_procurement_stage_route("pi", enabled), ["purchase-invoice-center"])
        self.assertEqual(resolve_procurement_stage_route("rr", enabled), ["reimbursement-picker"])
        self.assertEqual(resolve_procurement_stage_route("pe", enabled), ["payment-entry-workbench"])

    def test_procurement_and_reimbursement_form_scripts_are_not_global(self):
        global_js = set(hooks.app_include_js)
        self.assertNotIn(
            "/assets/ashan_cn_procurement/js/purchase_invoice_tax_calculator.js",
            global_js,
        )
        self.assertNotIn(
            "/assets/ashan_cn_procurement/js/reimbursement_request.js",
            global_js,
        )
        self.assertEqual(
            hooks.doctype_js.get("Purchase Invoice"),
            "public/js/purchase_invoice_tax_calculator.js",
        )
        self.assertEqual(
            hooks.doctype_js.get("Reimbursement Request"),
            "public/js/reimbursement_request.js",
        )

    def test_prune_empty_sections_keeps_only_populated_groups(self):
        items = [
            {"type": "Link", "label": "我的业务", "child": 0},
            {"type": "Section Break", "label": "空分组", "child": 0},
            {"type": "Section Break", "label": "车辆与用油", "child": 0},
            {"type": "Link", "label": "油卡综合台账", "child": 1},
        ]
        pruned = _prune_empty_sections(items)
        self.assertEqual(
            [item["label"] for item in pruned],
            ["我的业务", "车辆与用油", "油卡综合台账"],
        )

    def test_home_sidebar_sections_preserve_native_icons(self):
        items = _load_home_sidebar_items()
        sections = [item for item in items if item.get("type") == "Section Break"]
        self.assertGreaterEqual(len(sections), 9)
        for sec in sections:
            self.assertTrue(sec.get("icon"))
            self.assertEqual(sec.get("show_arrow"), 0)
        icons = [sec.get("icon") for sec in sections]
        self.assertEqual(len(icons), len(set(icons)))

    def test_home_sidebar_and_install_patch_have_73_unique_identity_keys(self):
        home_items = _load_home_sidebar_items()
        patch_items = install_unified_business_sidebar.ITEMS

        self.assertEqual(len(home_items), 73)
        self.assertEqual(len(patch_items), len(home_items))
        self.assertNotIn("contract-workbench", [item.get("link_to") for item in home_items])

        home_links = [item for item in home_items if item.get("type") == "Link"]
        patch_links = [item for item in patch_items if item.get("type") == "Link"]
        home_keys = [_sidebar_item_key(item) for item in home_links]
        patch_keys = [_sidebar_item_key(item) for item in patch_links]
        self.assertEqual(len(home_keys), len(set(home_keys)), "home.json has colliding LINKED_IDENTITY_FIELDS keys")
        self.assertEqual(len(patch_keys), len(set(patch_keys)), "patch ITEMS has colliding LINKED_IDENTITY_FIELDS keys")
        home_sections = [item.get("label") for item in home_items if item.get("type") == "Section Break"]
        self.assertEqual(len(home_sections), len(set(home_sections)), "home.json has duplicate Section Break labels")

        # The 3 previously colliding DocTypes must remain distinct via filters
        labels_by_link = {}
        for item in home_items:
            if item.get("type") == "Link" and item.get("link_type") == "DocType":
                labels_by_link.setdefault(item.get("link_to"), []).append(item)

        self.assertEqual(
            [i["label"] for i in labels_by_link["Payment Entry"]],
            ["收付款凭证", "付款凭证"],
        )
        self.assertEqual(
            [i["label"] for i in labels_by_link["Ashan Monthly Payroll Settlement"]],
            ["月度薪酬核定", "吉众月度薪酬核定"],
        )
        self.assertEqual(
            [i["label"] for i in labels_by_link["Ashan Insurance Setting"]],
            ["社保公积金设置", "吉众社保公积金设置"],
        )
        self.assertTrue(labels_by_link["Payment Entry"][1].get("filters"))
        self.assertNotEqual(
            labels_by_link["Ashan Monthly Payroll Settlement"][0].get("filters"),
            labels_by_link["Ashan Monthly Payroll Settlement"][1].get("filters"),
        )
        self.assertNotEqual(
            labels_by_link["Ashan Insurance Setting"][0].get("filters"),
            labels_by_link["Ashan Insurance Setting"][1].get("filters"),
        )

        # System Management -> Permission Center must be mounted in both home.json and patch ITEMS
        self.assertEqual(home_items[-2]["label"], "系统管理")
        self.assertEqual(home_items[-2]["type"], "Section Break")
        self.assertEqual(home_items[-2]["icon"], "lock")
        self.assertEqual(home_items[-1]["link_type"], "Page")
        self.assertEqual(home_items[-1]["link_to"], "permission-center")
        self.assertEqual(home_items[-1]["label"], "权限中心")

        # open_in_new_tab parity: neither home.json nor patch ITEMS enables open_in_new_tab=1
        self.assertFalse(any(int(item.get("open_in_new_tab") or 0) for item in home_items))
        self.assertFalse(any(int(item.get("open_in_new_tab") or 0) for item in patch_items))

        # 1:1 structural parity between home.json and install_unified_business_sidebar._normalised()
        self.assertEqual(
            install_unified_business_sidebar._normalised(home_items),
            install_unified_business_sidebar._normalised(patch_items),
        )

    def test_boot_session_filters_frappe_16_module_sidebars_for_admin_and_operators(self):
        home_items = _load_home_sidebar_items()

        # 1. System Manager sees all 73 items (including 系统管理 -> 权限中心; contract-workbench parked) in module_sidebars
        admin_boot = frappe._dict(
            {
                "module_sidebars": {
                    "Ashan CN Procurement": {
                        "title": "Ashan CN Procurement",
                        "label": "Ashan CN Procurement",
                        "module": "Ashan CN Procurement",
                        "items": copy.deepcopy(home_items),
                    }
                }
            }
        )
        with (
            patch.object(boot.frappe, "session", frappe._dict(user="Administrator")),
            patch.object(boot.frappe, "get_roles", return_value=["System Manager", "Administrator"]),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=True),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
        ):
            boot.boot_session(admin_boot)

        admin_sb = admin_boot.module_sidebars["Ashan CN Procurement"]
        self.assertEqual(admin_sb["title"], "我的业务")
        self.assertEqual(admin_sb["label"], "我的业务")
        admin_labels = [row["label"] for row in admin_sb["items"]]
        self.assertIn("系统管理", admin_labels)
        self.assertIn("权限中心", admin_labels)
        self.assertIn("付款凭证", admin_labels)
        self.assertIn("吉众月度薪酬核定", admin_labels)
        self.assertIn("吉众社保公积金设置", admin_labels)
        self.assertNotIn("采购合同", admin_labels)
        self.assertEqual(len(admin_sb["items"]), 73)
        self.assertEqual(admin_boot.ashan_procurement_p2p_flags, DEFAULT_PROCUREMENT_P2P_FLAGS)

        # 2. Oil Card Operator: Home hidden, 系统管理 & 权限中心 pruned, zero empty sections, no Holiday Calendar
        oil_boot = frappe._dict(
            {
                "module_sidebars": {
                    "Ashan CN Procurement": {
                        "title": "Ashan CN Procurement",
                        "label": "Ashan CN Procurement",
                        "module": "Ashan CN Procurement",
                        "items": copy.deepcopy(home_items),
                    }
                }
            }
        )

        def oil_has_perm(doctype, ptype="read", *args, **kwargs):
            return doctype in {
                "Vehicle",
                "Oil Card",
                "Oil Card Recharge",
                "Oil Card Refuel Log",
                "Oil Card Invoice Batch",
            }

        def oil_can_access_page(page_name, action="read", user=None):
            return page_name in {
                "procurement-flow-overview",
                "oil-card-ledger",
                "vehicle-toll-ledger",
                "monthly-closing-center",
            }

        def oil_can_module_access(module_key, action="read", user=None):
            return module_key == "oil_card"

        with (
            patch.object(boot.frappe, "session", frappe._dict(user="oil.op@example.invalid")),
            patch.object(boot.frappe, "get_roles", return_value=["Oil Card Operator", "Desk User"]),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=False),
            patch.object(authorization_service, "can_access_page", side_effect=oil_can_access_page),
            patch.object(authorization_service, "can_module_access", side_effect=oil_can_module_access),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
            patch.object(boot.frappe.db, "exists", return_value=True),
            patch.object(boot.frappe.db, "get_value", return_value="Stock Entry"),
            patch.object(boot.frappe, "has_permission", side_effect=oil_has_perm),
        ):
            boot.boot_session(oil_boot)

        oil_items = oil_boot.module_sidebars["Ashan CN Procurement"]["items"]
        oil_labels = [row["label"] for row in oil_items]
        self.assertNotIn("我的业务", oil_labels)
        self.assertNotIn("系统管理", oil_labels)
        self.assertNotIn("权限中心", oil_labels)
        self.assertNotIn("法定日历与节假日", oil_labels)
        self.assertIn("油卡综合台账", oil_labels)
        self.assertIn("高速费月度台账", oil_labels)
        self.assertIn("月度核定中心", oil_labels)

        # Every Section Break present must be followed by at least one child item (zero empty sections)
        for idx, row in enumerate(oil_items):
            if row.get("type") == "Section Break":
                self.assertLess(idx + 1, len(oil_items), f"Trailing empty section: {row['label']}")
                self.assertTrue(oil_items[idx + 1].get("child"), f"Empty section leak: {row['label']}")

        # 3. Empty business sidebar shell is pruned from module_sidebars when no Link items remain
        empty_boot = frappe._dict(
            {
                "module_sidebars": {
                    "Ashan CN Procurement": {
                        "title": "Ashan CN Procurement",
                        "label": "Ashan CN Procurement",
                        "module": "Ashan CN Procurement",
                        "items": [
                            {"type": "Section Break", "label": "系统管理", "link_type": "DocType", "child": 0},
                            {"type": "Link", "label": "权限中心", "link_type": "Page", "link_to": "permission-center", "child": 1},
                        ],
                    }
                }
            }
        )
        with (
            patch.object(boot.frappe, "session", frappe._dict(user="guest.op@example.invalid")),
            patch.object(boot.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=False),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
        ):
            boot.boot_session(empty_boot)

        self.assertNotIn("Ashan CN Procurement", empty_boot.module_sidebars)
