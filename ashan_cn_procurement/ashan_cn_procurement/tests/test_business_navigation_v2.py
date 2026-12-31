import copy
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

try:
    import frappe
except ImportError:  # pragma: no cover - allows running unit tests outside bench

    _APP_PARENT = str(Path(__file__).resolve().parents[2])
    if _APP_PARENT not in sys.path:
        sys.path.insert(0, _APP_PARENT)

    class _FakeDict(dict):
        def __getattr__(self, key):
            try:
                return self[key]
            except KeyError as exc:
                raise AttributeError(key) from exc

        def __setattr__(self, key, value):
            self[key] = value

    def _fake_whitelist(*args, **kwargs):
        if args and callable(args[0]) and len(args) == 1 and not kwargs:
            return args[0]
        return lambda fn: fn

    def _fake_throw(msg="", exc=None, *args, **kwargs):
        raise (exc or ValueError)(msg)

    frappe = types.ModuleType("frappe")
    frappe._dict = _FakeDict
    frappe.conf = _FakeDict()
    frappe.db = types.SimpleNamespace(
        exists=lambda *a, **kw: False,
        get_value=lambda *a, **kw: None,
        get_default=lambda *a, **kw: None,
        set_default=lambda *a, **kw: None,
        get_single_value=lambda *a, **kw: None,
        has_column=lambda *a, **kw: False,
        get_all=lambda *a, **kw: [],
        sql=lambda *a, **kw: [],
        escape=lambda v, *a, **kw: f"'{v}'",
    )
    frappe.session = _FakeDict(user="Administrator")
    frappe.local = types.SimpleNamespace(login_manager=None, response={})
    frappe.flags = _FakeDict()
    frappe.PermissionError = PermissionError
    frappe.ValidationError = ValueError
    frappe.whitelist = _fake_whitelist
    frappe.throw = _fake_throw
    frappe.get_roles = lambda *a, **kw: []
    frappe.has_permission = lambda *a, **kw: False
    frappe.clear_cache = lambda *a, **kw: None
    frappe.get_all = lambda *a, **kw: []
    frappe._ = lambda s: s

    frappe_utils = types.ModuleType("frappe.utils")
    frappe_utils.cint = lambda v: int(float(v or 0))
    frappe_utils.flt = lambda v, p=None: round(float(v or 0), p) if p is not None else float(v or 0)
    frappe_utils.getdate = lambda v=None: v
    frappe_utils.nowdate = lambda: "2026-12-29"

    frappe_permissions = types.ModuleType("frappe.permissions")
    frappe_permissions.setup_custom_perms = lambda *a, **kw: None

    frappe.utils = frappe_utils
    frappe.permissions = frappe_permissions
    sys.modules["frappe"] = frappe
    sys.modules["frappe.utils"] = frappe_utils
    sys.modules["frappe.permissions"] = frappe_permissions

    # Repository-root discovery can load the outer namespace before sys.path changes.
    import ashan_cn_procurement

    package_dir = str(Path(__file__).resolve().parents[1])
    if package_dir not in ashan_cn_procurement.__path__:
        ashan_cn_procurement.__path__.append(package_dir)

from ashan_cn_procurement import boot, hooks
from ashan_cn_procurement.boot import _can_view_sidebar_item, _process_business_sidebar, _prune_empty_sections
from ashan_cn_procurement.navigation_config import (
    DEFAULT_PROCUREMENT_P2P_FLAGS,
    get_effective_procurement_p2p_flags,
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
            patch.object(boot, "get_effective_procurement_p2p_flags", return_value=dict(DEFAULT_PROCUREMENT_P2P_FLAGS)),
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
            patch.object(boot, "get_effective_procurement_p2p_flags", return_value=dict(DEFAULT_PROCUREMENT_P2P_FLAGS)),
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
            patch.object(boot, "get_effective_procurement_p2p_flags", return_value=dict(DEFAULT_PROCUREMENT_P2P_FLAGS)),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=False),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
        ):
            boot.boot_session(empty_boot)

        self.assertNotIn("Ashan CN Procurement", empty_boot.module_sidebars)

    def test_native_p2p_flags_and_route_resolution(self):
        expected_keys = {
            "overview_readonly_v2",
            "stage_po_workbench",
            "stage_gr_return",
            "stage_pi_center_split",
            "stage_rr_pay_split",
            "native_mr",
            "native_po",
            "native_pr",
            "native_pi",
            "native_rr",
            "native_pe",
        }
        self.assertEqual(set(DEFAULT_PROCUREMENT_P2P_FLAGS.keys()), expected_keys)
        self.assertFalse(any(DEFAULT_PROCUREMENT_P2P_FLAGS.values()))

        # Fallback to v2.1.0 when native_* are False
        self.assertEqual(resolve_procurement_stage_route("mr"), ["material-request-workbench"])
        self.assertEqual(resolve_procurement_stage_route("pr"), ["material-receipt-workbench"])
        self.assertEqual(
            resolve_procurement_stage_route("pe", flags={"stage_rr_pay_split": True}),
            ["payment-entry-workbench"],
        )

        # Native routes when native_* flags are enabled
        all_native = {
            "native_mr": True,
            "native_po": True,
            "native_pr": True,
            "native_pi": True,
            "native_rr": True,
            "native_pe": True,
            "stage_po_workbench": True,
            "stage_pi_center_split": True,
            "stage_rr_pay_split": True,
        }
        self.assertEqual(resolve_procurement_stage_route("mr", flags=all_native), ["List", "Material Request"])
        self.assertEqual(resolve_procurement_stage_route("item_to_mr", flags=all_native), ["List", "Material Request"])
        self.assertEqual(resolve_procurement_stage_route("po", flags=all_native), ["List", "Purchase Order"])
        self.assertEqual(resolve_procurement_stage_route("mr_to_po", flags=all_native), ["List", "Purchase Order"])
        self.assertEqual(resolve_procurement_stage_route("pr", flags=all_native), ["List", "Purchase Receipt"])
        self.assertEqual(resolve_procurement_stage_route("po_to_pr", flags=all_native), ["List", "Purchase Receipt"])
        self.assertEqual(resolve_procurement_stage_route("pi", flags=all_native), ["List", "Purchase Invoice"])
        self.assertEqual(resolve_procurement_stage_route("pr_to_pi", flags=all_native), ["List", "Purchase Invoice"])
        self.assertEqual(resolve_procurement_stage_route("rr", flags=all_native), ["List", "Reimbursement Request"])
        self.assertEqual(resolve_procurement_stage_route("pi_to_rr", flags=all_native), ["List", "Reimbursement Request"])
        self.assertEqual(
            resolve_procurement_stage_route("pe", flags=all_native),
            ["List", "Payment Entry", {"payment_type": "Pay"}],
        )
        self.assertEqual(
            resolve_procurement_stage_route("pi_to_pay", flags=all_native),
            ["List", "Payment Entry", {"payment_type": "Pay"}],
        )

    def test_get_effective_procurement_p2p_flags_precedence_and_db_safety(self):
        # 1. conf merges over defaults, db.get_default (JSON or dict) merges over conf
        with (
            patch.object(frappe, "conf", frappe._dict({"ashan_procurement_p2p_flags": {"native_mr": True, "native_po": True}})),
            patch.object(
                frappe.db,
                "get_default",
                return_value=json.dumps({"native_po": False, "native_pi": True, "native_pe": "1"}),
            ),
        ):
            eff = get_effective_procurement_p2p_flags()
        self.assertTrue(eff["native_mr"])
        self.assertFalse(eff["native_po"])
        self.assertTrue(eff["native_pi"])
        self.assertTrue(eff["native_pe"])
        self.assertFalse(eff["native_rr"])

        # 2. Raising / unavailable frappe.db never crashes
        with (
            patch.object(frappe, "conf", frappe._dict({"ashan_procurement_p2p_flags": {"native_mr": True}})),
            patch.object(frappe.db, "get_default", side_effect=RuntimeError("no db")),
        ):
            eff = get_effective_procurement_p2p_flags()
        self.assertTrue(eff["native_mr"])
        self.assertFalse(eff["native_po"])

        with (
            patch.object(frappe, "conf", frappe._dict({})),
            patch.object(frappe, "db", None),
        ):
            eff = get_effective_procurement_p2p_flags()
        self.assertEqual(eff, DEFAULT_PROCUREMENT_P2P_FLAGS)

    def test_boot_session_injects_flags_and_commercial_visibility_safely(self):
        home_items = _load_home_sidebar_items()
        bootinfo = frappe._dict(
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
            patch.object(boot.frappe, "session", frappe._dict(user="staff@example.invalid")),
            patch.object(boot.frappe, "get_roles", return_value=["Desk User"]),
            patch.object(boot.frappe.db, "get_default", return_value=json.dumps({"native_mr": True})),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=False),
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "get_user_all_page_capabilities", return_value={}),
            patch.object(authorization_service, "can_view_procurement_commercial_info", return_value=False, create=True),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
            patch.object(boot, "_can_view_sidebar_item", return_value=True),
        ):
            boot.boot_session(bootinfo)

        self.assertTrue(bootinfo.ashan_procurement_p2p_flags["native_mr"])
        self.assertFalse(bootinfo.ashan_procurement_p2p_flags["native_po"])
        self.assertFalse(bootinfo.ashan_can_view_commercial)

        # Fallback to True when helper is absent or raises in stripped mock tests
        bootinfo_fallback = frappe._dict({"module_sidebars": {}})
        with (
            patch.object(boot.frappe, "session", frappe._dict(user="Administrator")),
            patch.object(boot.frappe, "get_roles", return_value=["System Manager"]),
            patch.object(authorization_service, "can_manage_bill_folding", return_value=True),
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=True),
            patch.object(authorization_service, "get_user_all_page_capabilities", return_value={}),
            patch("ashan_cn_procurement.services.work_context_service.get_work_context", return_value={}),
        ):
            boot.boot_session(bootinfo_fallback)
        self.assertTrue(bootinfo_fallback.ashan_can_view_commercial)

    def test_boot_sidebar_switches_to_native_and_rolls_back_cleanly(self):
        home_items = _load_home_sidebar_items()
        all_native = {
            "native_mr": True,
            "native_po": True,
            "native_pr": True,
            "native_pi": True,
            "native_rr": True,
            "native_pe": True,
        }
        sidebar = {
            "title": "Ashan CN Procurement",
            "label": "Ashan CN Procurement",
            "module": "Ashan CN Procurement",
            "items": copy.deepcopy(home_items),
        }
        _process_business_sidebar(
            "Ashan CN Procurement",
            sidebar,
            user="Administrator",
            is_system_manager=True,
            home_route="/desk/Workspaces/Home",
            p2p_flags=all_native,
        )

        items = sidebar["items"]
        links = [row for row in items if row.get("type") == "Link"]
        by_label = {}
        for row in links:
            by_label.setdefault(row.get("label"), []).append(row)

        self.assertEqual(by_label["物料申请"][0]["link_type"], "DocType")
        self.assertEqual(by_label["物料申请"][0]["link_to"], "Material Request")
        self.assertEqual(by_label["采购订单"][0]["link_type"], "DocType")
        self.assertEqual(by_label["采购订单"][0]["link_to"], "Purchase Order")
        self.assertEqual(by_label["收货入库"][0]["link_type"], "DocType")
        self.assertEqual(by_label["收货入库"][0]["link_to"], "Purchase Receipt")
        self.assertEqual(by_label["采购发票"][0]["link_type"], "DocType")
        self.assertEqual(by_label["采购发票"][0]["link_to"], "Purchase Invoice")
        self.assertEqual(by_label["整算申请"][0]["link_type"], "DocType")
        self.assertEqual(by_label["整算申请"][0]["link_to"], "Reimbursement Request")

        # 财税与结算 -> 整算单据 deduplicated; only one Reimbursement Request entry remains
        rr_items = [row for row in links if row.get("link_type") == "DocType" and row.get("link_to") == "Reimbursement Request"]
        self.assertEqual(len(rr_items), 1)
        self.assertEqual(rr_items[0]["label"], "整算申请")
        self.assertNotIn("整算单据", by_label)

        # Payment Entry entries remain distinct (收付款凭证 vs 付款凭证)
        pe_items = [row for row in links if row.get("link_to") == "Payment Entry"]
        self.assertEqual([r["label"] for r in pe_items], ["收付款凭证", "付款凭证"])
        self.assertIn("Pay", str(pe_items[1].get("filters") or ""))

        # Preserved 8 auxiliary modules + permission-center remain intact
        link_tos = {row.get("link_to") for row in links}
        for preserved in (
            "monthly-settlement-picker",
            "wire-transfer-picker",
            "procurement-flow-overview",
            "tax-invoice-center",
            "stock-ledger-workbench",
            "qifu-billing-workbench",
            "jizhong-billing-workbench",
            "monthly-closing-center",
            "permission-center",
        ):
            self.assertIn(preserved, link_tos)

        # Instant rollback restores 73-item parity
        rolled_back_sidebar = {
            "title": "Ashan CN Procurement",
            "label": "Ashan CN Procurement",
            "module": "Ashan CN Procurement",
            "items": copy.deepcopy(home_items),
        }
        _process_business_sidebar(
            "Ashan CN Procurement",
            rolled_back_sidebar,
            user="Administrator",
            is_system_manager=True,
            home_route="/desk/Workspaces/Home",
            p2p_flags=dict(DEFAULT_PROCUREMENT_P2P_FLAGS),
        )
        self.assertEqual(len(rolled_back_sidebar["items"]), 73)
        rb_labels = {row.get("label"): row for row in rolled_back_sidebar["items"] if row.get("type") == "Link"}
        self.assertEqual(rb_labels["物料申请"]["link_to"], "material-request-workbench")
        self.assertEqual(rb_labels["采购执行"]["link_to"], "procurement-execution-workbench")
        self.assertEqual(rb_labels["整算申请"]["link_to"], "reimbursement-picker")
        self.assertEqual(rb_labels["整算单据"]["link_to"], "Reimbursement Request")

    def test_can_view_sidebar_item_dual_read_for_native_routes(self):
        all_native = {
            "native_mr": True,
            "native_po": True,
            "native_pr": True,
            "native_pi": True,
            "native_rr": True,
            "native_pe": True,
        }
        mr_item = {"type": "Link", "link_type": "DocType", "link_to": "Material Request", "label": "物料申请", "child": 1}
        pay_item = {
            "type": "Link",
            "link_type": "DocType",
            "link_to": "Payment Entry",
            "label": "付款凭证",
            "filters": '[["Payment Entry","payment_type","=","Pay"]]',
            "child": 1,
        }
        sales_pe_item = {
            "type": "Link",
            "link_type": "DocType",
            "link_to": "Payment Entry",
            "label": "收付款凭证",
            "child": 1,
        }

        # 1. Direct DocType read permission -> visible even if legacy page denied
        with (
            patch.object(boot.frappe.db, "exists", return_value=True),
            patch.object(boot.frappe, "has_permission", side_effect=lambda dt, *a, **kw: dt == "Material Request"),
            patch.object(authorization_service, "can_access_page", return_value=False),
        ):
            self.assertTrue(
                _can_view_sidebar_item(
                    mr_item,
                    user="buyer@example.invalid",
                    is_system_manager=False,
                    home_route="/desk/Workspaces/Home",
                    p2p_flags=all_native,
                )
            )

        # 2. Legacy workbench permission fallback -> visible for MR & Pay PE, NOT for Sales 收付款凭证
        with (
            patch.object(boot.frappe.db, "exists", return_value=True),
            patch.object(boot.frappe, "has_permission", return_value=False),
            patch.object(
                authorization_service,
                "can_access_page",
                side_effect=lambda pg, *a, **kw: pg in {"material-request-workbench", "payment-entry-workbench"},
            ),
        ):
            self.assertTrue(
                _can_view_sidebar_item(
                    mr_item,
                    user="buyer@example.invalid",
                    is_system_manager=False,
                    home_route="/desk/Workspaces/Home",
                    p2p_flags=all_native,
                )
            )
            self.assertTrue(
                _can_view_sidebar_item(
                    pay_item,
                    user="payer@example.invalid",
                    is_system_manager=False,
                    home_route="/desk/Workspaces/Home",
                    p2p_flags=all_native,
                )
            )
            self.assertFalse(
                _can_view_sidebar_item(
                    sales_pe_item,
                    user="payer@example.invalid",
                    is_system_manager=False,
                    home_route="/desk/Workspaces/Home",
                    p2p_flags=all_native,
                )
            )

    def test_sidebar_js_disambiguates_pay_kpi_and_routes(self):
        sidebar_js = (
            Path(__file__).resolve().parents[1]
            / "public"
            / "js"
            / "ashan_cn_sidebar_v2.js"
        )
        js_text = sidebar_js.read_text(encoding="utf-8")
        self.assertIn("isPayPaymentEntryAnchor", js_text)
        self.assertIn("isSalesPaymentEntryAnchor", js_text)
        self.assertIn("收付款", js_text)
        self.assertIn("付款凭证", js_text)

        node_bin = shutil.which("node")
        if not node_bin:
            return

        harness = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

class FakeClassList {
    constructor() { this.set = new Set(); }
    add(...cls) { cls.forEach(c => this.set.add(c)); }
    remove(...cls) { cls.forEach(c => this.set.delete(c)); }
    toggle(c, force) {
        if (force === undefined) {
            if (this.set.has(c)) { this.set.delete(c); return false; }
            this.set.add(c); return true;
        }
        if (force) this.set.add(c); else this.set.delete(c);
        return Boolean(force);
    }
    contains(c) { return this.set.has(c); }
}

class FakeEl {
    constructor(tag, attrs = {}, text = "") {
        this.tagName = tag.toUpperCase();
        this.attrs = Object.assign({}, attrs);
        this.children = [];
        this.parentElement = null;
        this.dataset = {};
        this.style = { setProperty() {} };
        this.classList = new FakeClassList();
        if (attrs.class) String(attrs.class).split(/\s+/).filter(Boolean).forEach(c => this.classList.add(c));
        this._text = text;
        this.listeners = {};
    }
    set className(v) {
        this.classList = new FakeClassList();
        String(v || "").split(/\s+/).filter(Boolean).forEach(c => this.classList.add(c));
    }
    get className() { return Array.from(this.classList.set).join(" "); }
    get textContent() {
        if (this.children.length === 0) return this._text;
        return this._text + this.children.map(c => c.textContent).join("");
    }
    set textContent(v) {
        this._text = String(v || "");
        this.children = [];
    }
    set innerHTML(v) { this.children = []; this._text = ""; }
    appendChild(child) { child.parentElement = this; this.children.push(child); return child; }
    prepend(child) { child.parentElement = this; this.children.unshift(child); return child; }
    insertBefore(child, ref) {
        child.parentElement = this;
        const idx = this.children.indexOf(ref);
        if (idx >= 0) this.children.splice(idx, 0, child); else this.children.unshift(child);
        return child;
    }
    remove() {
        if (this.parentElement) {
            this.parentElement.children = this.parentElement.children.filter(c => c !== this);
            this.parentElement = null;
        }
    }
    getAttribute(k) { return k === "class" ? this.className : (this.attrs[k] ?? null); }
    setAttribute(k, v) { if (k === "class") this.className = v; else this.attrs[k] = String(v); }
    removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
    getBoundingClientRect() { return { top: 0, bottom: 20, left: 0, right: 100, height: 20, width: 100 }; }
    matches(sel) {
        if (sel === "a[href]") return this.tagName === "A" && this.attrs.href !== undefined;
        if (sel.startsWith(".")) return this.classList.contains(sel.slice(1));
        return false;
    }
    closest(sel) {
        let cur = this;
        while (cur) {
            if (sel === ".section-item" && cur.classList.contains("section-item")) return cur;
            if (sel === ".body-sidebar" && cur.classList.contains("body-sidebar")) return cur;
            if (sel === "#ashan-sidebar-flyout" && cur.attrs.id === "ashan-sidebar-flyout") return cur;
            if (sel === ".body-sidebar .section-item > .sidebar-child-item a[href]" && cur.tagName === "A" && cur.attrs.href !== undefined) return cur;
            if (sel === ".body-sidebar .section-item > .standard-sidebar-item" && cur.classList.contains("standard-sidebar-item") && cur.parentElement?.classList.contains("section-item")) return cur;
            cur = cur.parentElement;
        }
        return null;
    }
    querySelectorAll(sel) {
        const out = [];
        const walk = (node, directOnly) => {
            for (const c of node.children) {
                let ok = false;
                if (sel === ".sidebar-items > .section-item") ok = node.classList.contains("sidebar-items") && c.classList.contains("section-item");
                else if (sel === ":scope > .sidebar-child-item a[href]") ok = c.tagName === "A" && c.attrs.href !== undefined && c.closest(".section-item") === this;
                else if (sel === ".sidebar-child-item a[href]" || sel === "a[href]") ok = c.tagName === "A" && c.attrs.href !== undefined;
                else if (sel === ":scope > .sidebar-child-item .standard-sidebar-item") ok = c.classList.contains("standard-sidebar-item");
                else if (sel === ".sidebar-child-item .standard-sidebar-item") ok = c.classList.contains("standard-sidebar-item");
                if (ok) out.push(c);
                if (!directOnly) walk(c, false);
            }
        };
        walk(this, false);
        return out;
    }
    querySelector(sel) {
        if (sel === ":scope > .standard-sidebar-item .item-anchor") {
            const head = this.children.find(c => c.classList.contains("standard-sidebar-item"));
            return head ? head.children.find(c => c.classList.contains("item-anchor")) || null : null;
        }
        if (sel === ":scope > .standard-sidebar-item .drop-icon") return null;
        if (sel === ":scope > .sidebar-child-item") return this.children.find(c => c.classList.contains("sidebar-child-item")) || null;
        if (sel === ".ashan-sidebar-count-badge") return this.children.find(c => c.classList.contains("ashan-sidebar-count-badge")) || null;
        if (sel === ".ashan-sidebar-section-badge") return this.children.find(c => c.classList.contains("ashan-sidebar-section-badge")) || null;
        if (sel === ".sidebar-item-label") {
            const walk = (n) => {
                for (const c of n.children) {
                    if (c.classList.contains("sidebar-item-label")) return c;
                    const r = walk(c); if (r) return r;
                }
                return null;
            };
            return walk(this);
        }
        if (sel === "a[href]") {
            const walk = (n) => {
                for (const c of n.children) {
                    if (c.tagName === "A" && c.attrs.href !== undefined) return c;
                    const r = walk(c); if (r) return r;
                }
                return null;
            };
            return walk(this);
        }
        return this.querySelectorAll(sel)[0] || null;
    }
}

function makeSection(title, links) {
    const sec = new FakeEl("div", { class: "section-item", title });
    const head = new FakeEl("div", { class: "standard-sidebar-item" });
    const trig = new FakeEl("a", { class: "item-anchor" });
    trig.appendChild(new FakeEl("span", { class: "sidebar-item-label" }, title));
    head.appendChild(trig);
    sec.appendChild(head);
    const childWrap = new FakeEl("div", { class: "sidebar-child-item" });
    for (const [label, href] of links) {
        const row = new FakeEl("div", { class: "standard-sidebar-item" });
        const a = new FakeEl("a", { href });
        a.appendChild(new FakeEl("span", { class: "sidebar-item-label" }, label));
        row.appendChild(a);
        childWrap.appendChild(row);
    }
    sec.appendChild(childWrap);
    return sec;
}

const sidebar = new FakeEl("div", { class: "body-sidebar" });
const itemsWrap = new FakeEl("div", { class: "sidebar-items" });
const procSec = makeSection("采购与报销", [
    ["物料申请", "/desk/material-request"],
    ["采购订单", "/desk/purchase-order"],
    ["收货入库", "/desk/purchase-receipt"],
    ["整算申请", "/desk/reimbursement-request"],
]);
const salesSec = makeSection("销售与收款", [
    ["收付款凭证", "/desk/payment-entry"],
]);
const finSec = makeSection("财税与结算", [
    ["采购发票", "/desk/purchase-invoice"],
    ["付款凭证", "/desk/payment-entry?payment_type=Pay"],
]);
itemsWrap.appendChild(procSec);
itemsWrap.appendChild(salesSec);
itemsWrap.appendChild(finSec);
sidebar.appendChild(itemsWrap);

const kpis = {
    "material-request-workbench": 3,
    "procurement-execution-workbench": 4,
    "material-receipt-workbench": 5,
    "reimbursement-picker": 2,
    "payment-entry-pay": 7,
    "payment-entry-workbench": 7,
};

const win = {
    frappe: {
        session: { user: "tester@example.invalid" },
        boot: {
            ashan_procurement_p2p_flags: {
                native_mr: true, native_po: true, native_pr: true, native_pi: true, native_rr: true, native_pe: true,
            },
        },
        get_route: () => ["List", "Payment Entry", { payment_type: "Pay" }],
        route_options: {},
        call: ({ callback }) => callback({ message: kpis }),
        utils: { escape_html: (s) => String(s || ""), icon: () => "" },
    },
    location: { pathname: "/desk/payment-entry", hash: "", search: "?payment_type=Pay" },
    sessionStorage: { getItem: () => "", setItem: () => {} },
    requestAnimationFrame: (fn) => { fn(); return 1; },
    cancelAnimationFrame: () => {},
    setTimeout: () => 1,
    clearTimeout: () => {},
    addEventListener: () => {},
    CustomEvent: function(t) { this.type = t; },
    Event: function(t) { this.type = t; },
    Element: FakeEl,
    MutationObserver: class { observe() {} disconnect() {} },
};
win.window = win;
win.document = {
    body: new FakeEl("body"),
    querySelector: (sel) => (sel === ".body-sidebar" ? sidebar : null),
    querySelectorAll: () => [],
    getElementById: () => null,
    createElement: (tag) => new FakeEl(tag),
    addEventListener: () => {},
    dispatchEvent: () => {},
};

const code = fs.readFileSync(process.argv[1], "utf8");
const docListeners = {};
win.document.addEventListener = (ev, fn) => {
    (docListeners[ev] = docListeners[ev] || []).push(fn);
};
vm.runInNewContext(code, win);

(async () => {
    await win.AshanUI.refreshSidebarBadges();

    const salesBadge = salesSec.querySelector("a[href]").querySelector(".ashan-sidebar-count-badge");
    const finLinks = finSec.querySelectorAll("a[href]");
    const finPayAnchor = finLinks[1];
    const finBadge = finPayAnchor.querySelector(".ashan-sidebar-count-badge");
    const salesSecBadge = salesSec.querySelector(":scope > .standard-sidebar-item .item-anchor").querySelector(".ashan-sidebar-section-badge");
    const finSecBadge = finSec.querySelector(":scope > .standard-sidebar-item .item-anchor").querySelector(".ashan-sidebar-section-badge");

    assert.strictEqual(salesBadge, null, "Sales 收付款凭证 must NOT get Pay KPI badge");
    assert.strictEqual(salesSecBadge, null, "Sales section badge must NOT include Pay KPI");
    assert.ok(finBadge && finBadge.textContent === "7", "Finance 付款凭证 must get Pay KPI badge 7");
    assert.ok(finSecBadge && finSecBadge.textContent === "7", "Finance section badge must be 7");

    const procBadges = procSec.querySelectorAll("a[href]").map(a => a.querySelector(".ashan-sidebar-count-badge")?.textContent || null);
    assert.deepStrictEqual(procBadges, ["3", "4", "5", "2"], "Native procurement routes should display KPI badges");

    // Verify Pay route activates 财税与结算 -> 付款凭证 instead of 销售与收款 -> 收付款凭证
    assert.ok(finSec.classList.contains("ashan-sidebar-section-active"), "Pay route must activate 财税与结算");
    assert.ok(!salesSec.classList.contains("ashan-sidebar-section-active"), "Pay route must not activate 销售与收款");

    // Verify click route_options disambiguation
    const clickHandler = docListeners["click"][0];
    clickHandler({ target: finPayAnchor, preventDefault() {}, stopImmediatePropagation() {} });
    assert.strictEqual(win.frappe.route_options.payment_type, "Pay", "Clicking 付款凭证 sets payment_type=Pay");
    const salesAnchor = salesSec.querySelector("a[href]");
    clickHandler({ target: salesAnchor, preventDefault() {}, stopImmediatePropagation() {} });
    assert.strictEqual(win.frappe.route_options.payment_type, undefined, "Clicking 收付款凭证 clears stale payment_type=Pay");
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""
        proc = subprocess.run(
            [node_bin, "-e", harness, str(sidebar_js)],
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
