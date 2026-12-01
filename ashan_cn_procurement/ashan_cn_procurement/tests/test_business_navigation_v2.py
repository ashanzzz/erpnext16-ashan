import json
from pathlib import Path
from unittest import TestCase

from ashan_cn_procurement import hooks
from ashan_cn_procurement.boot import _prune_empty_sections
from ashan_cn_procurement.navigation_config import resolve_login_home_route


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
        home_json = (
            Path(__file__).resolve().parents[1]
            / "ashan_cn_procurement"
            / "workspace_sidebar"
            / "home.json"
        )
        data = json.loads(home_json.read_text(encoding="utf-8"))
        sections = [item for item in data["items"] if item.get("type") == "Section Break"]
        self.assertGreaterEqual(len(sections), 9)
        for sec in sections:
            self.assertTrue(sec.get("icon"))
            self.assertEqual(sec.get("show_arrow"), 0)
        icons = [sec.get("icon") for sec in sections]
        self.assertEqual(len(icons), len(set(icons)))
