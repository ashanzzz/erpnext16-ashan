# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Tests for M4 P2P document timeline, redaction, stats, hooks/setup, and native form/list JS."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

class _FakeDict(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key, value):
        self[key] = value


try:
    import frappe
    from frappe.tests.utils import FrappeTestCase

    HAS_FRAPPE = True
except ImportError:  # pragma: no cover - allows running unit tests locally outside bench
    HAS_FRAPPE = False
    FrappeTestCase = unittest.TestCase  # type: ignore[misc, assignment]

    _APP_PARENT = str(Path(__file__).resolve().parents[2])
    if _APP_PARENT not in sys.path:
        sys.path.insert(0, _APP_PARENT)

    def _fake_whitelist(*args, **kwargs):
        if args and callable(args[0]) and len(args) == 1 and not kwargs:
            return args[0]
        return lambda fn: fn

    def _fake_throw(msg="", exc=None, *args, **kwargs):
        raise (exc or ValueError)(msg)

    if "frappe" not in sys.modules:
        frappe = types.ModuleType("frappe")
        sys.modules["frappe"] = frappe
    else:
        frappe = sys.modules["frappe"]

    def _ensure_attr(obj, name, default_val):
        if not hasattr(obj, name):
            setattr(obj, name, default_val)

    _ensure_attr(frappe, "_dict", _FakeDict)
    _ensure_attr(frappe, "conf", _FakeDict())
    if not hasattr(frappe, "db"):
        frappe.db = types.SimpleNamespace()
    for _db_fn, _db_default in (
        ("exists", lambda *a, **kw: False),
        ("get_value", lambda *a, **kw: None),
        ("set_value", lambda *a, **kw: None),
        ("get_default", lambda *a, **kw: None),
        ("set_default", lambda *a, **kw: None),
        ("get_single_value", lambda *a, **kw: None),
        ("has_column", lambda *a, **kw: False),
        ("table_exists", lambda *a, **kw: False),
        ("get_all", lambda *a, **kw: []),
        ("sql", lambda *a, **kw: []),
        ("sql_list", lambda *a, **kw: []),
        ("escape", lambda v, *a, **kw: f"'{v}'"),
    ):
        _ensure_attr(frappe.db, _db_fn, _db_default)

    _ensure_attr(frappe, "session", _FakeDict(user="Administrator"))
    _ensure_attr(frappe, "local", types.SimpleNamespace(login_manager=None, response={}))
    _ensure_attr(frappe, "flags", _FakeDict())
    _ensure_attr(frappe, "form_dict", _FakeDict())
    _ensure_attr(frappe, "PermissionError", PermissionError)
    _ensure_attr(frappe, "ValidationError", ValueError)
    _ensure_attr(frappe, "DoesNotExistError", KeyError)
    _ensure_attr(frappe, "whitelist", _fake_whitelist)
    _ensure_attr(frappe, "throw", _fake_throw)
    _ensure_attr(frappe, "get_" + "roles", lambda *a, **kw: [])
    _ensure_attr(frappe, "has_permission", lambda *a, **kw: False)
    _ensure_attr(frappe, "clear_cache", lambda *a, **kw: None)
    _ensure_attr(frappe, "get_all", lambda *a, **kw: [])
    _ensure_attr(frappe, "get_list", lambda *a, **kw: [])
    _ensure_attr(frappe, "get_doc", lambda *a, **kw: _FakeDict())
    _ensure_attr(frappe, "get_meta", lambda *a, **kw: types.SimpleNamespace(has_field=lambda *x: False))
    _ensure_attr(frappe, "parse_json", lambda s: json.loads(s) if isinstance(s, str) else s)
    _ensure_attr(
        frappe,
        "logger",
        lambda *a, **kw: types.SimpleNamespace(
            warning=lambda *x, **k: None,
            info=lambda *x, **k: None,
            error=lambda *x, **k: None,
        ),
    )
    _ensure_attr(frappe, "_", lambda s: s)

    frappe_utils = sys.modules.get("frappe.utils") or types.ModuleType("frappe.utils")
    _ensure_attr(frappe_utils, "cint", lambda v: int(float(v or 0)))
    _ensure_attr(
        frappe_utils,
        "flt",
        lambda v, p=None: round(float(v or 0), p) if p is not None else float(v or 0),
    )
    _ensure_attr(frappe_utils, "getdate", lambda v=None: v)
    _ensure_attr(frappe_utils, "nowdate", lambda: "2026-12-29")
    _ensure_attr(frappe_utils, "now_datetime", lambda: "2026-12-29 00:00:00")
    _ensure_attr(frappe_utils, "strip_html", lambda s: re.sub(r"<[^>]+>", "", str(s or "")))
    frappe.utils = frappe_utils
    sys.modules["frappe.utils"] = frappe_utils

    frappe_permissions = sys.modules.get("frappe.permissions") or types.ModuleType("frappe.permissions")
    _ensure_attr(frappe_permissions, "setup_custom_perms", lambda *a, **kw: None)
    frappe.permissions = frappe_permissions
    sys.modules["frappe.permissions"] = frappe_permissions

    frappe_defaults = sys.modules.get("frappe.defaults") or types.ModuleType("frappe.defaults")
    _ensure_attr(frappe_defaults, "get_user_default", lambda *a, **kw: None)
    frappe.defaults = frappe_defaults
    sys.modules["frappe.defaults"] = frappe_defaults

    if "frappe.core.doctype.access_log.access_log" not in sys.modules:
        frappe_core = sys.modules.get("frappe.core") or types.ModuleType("frappe.core")
        frappe_core_dt = sys.modules.get("frappe.core.doctype") or types.ModuleType("frappe.core.doctype")
        frappe_al_pkg = sys.modules.get("frappe.core.doctype.access_log") or types.ModuleType(
            "frappe.core.doctype.access_log"
        )
        frappe_al_mod = types.ModuleType("frappe.core.doctype.access_log.access_log")
        frappe_al_mod.make_access_log = lambda *a, **kw: None
        frappe.core = frappe_core
        frappe_core.doctype = frappe_core_dt
        frappe_core_dt.access_log = frappe_al_pkg
        frappe_al_pkg.access_log = frappe_al_mod
        sys.modules["frappe.core"] = frappe_core
        sys.modules["frappe.core.doctype"] = frappe_core_dt
        sys.modules["frappe.core.doctype.access_log"] = frappe_al_pkg
        sys.modules["frappe.core.doctype.access_log.access_log"] = frappe_al_mod

    if "ashan_cn_procurement" not in sys.modules or not hasattr(
        sys.modules["ashan_cn_procurement"], "services"
    ):
        _inner_pkg = importlib.import_module("ashan_cn_procurement.ashan_cn_procurement")
        _inner_pkg.ashan_cn_procurement = _inner_pkg
        sys.modules["ashan_cn_procurement"] = _inner_pkg

    if "erpnext.accounts.doctype.purchase_invoice.purchase_invoice" not in sys.modules:
        erpnext_mod = sys.modules.get("erpnext") or types.ModuleType("erpnext")
        erpnext_acc = sys.modules.get("erpnext.accounts") or types.ModuleType("erpnext.accounts")
        erpnext_acc_dt = sys.modules.get("erpnext.accounts.doctype") or types.ModuleType(
            "erpnext.accounts.doctype"
        )
        erpnext_pi_pkg = sys.modules.get("erpnext.accounts.doctype.purchase_invoice") or types.ModuleType(
            "erpnext.accounts.doctype.purchase_invoice"
        )
        erpnext_pi_mod = types.ModuleType("erpnext.accounts.doctype.purchase_invoice.purchase_invoice")
        erpnext_pi_mod.PurchaseInvoice = type("PurchaseInvoice", (), {})
        sys.modules["erpnext"] = erpnext_mod
        sys.modules["erpnext.accounts"] = erpnext_acc
        sys.modules["erpnext.accounts.doctype"] = erpnext_acc_dt
        sys.modules["erpnext.accounts.doctype.purchase_invoice"] = erpnext_pi_pkg
        sys.modules["erpnext.accounts.doctype.purchase_invoice.purchase_invoice"] = erpnext_pi_mod

from ashan_cn_procurement import hooks
from ashan_cn_procurement.overrides import document_details
from ashan_cn_procurement.services import (
    authorization_service,
    procurement_flow_overview_service,
    procurement_picker_service,
)


ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
PUBLIC_JS = PKG / "public" / "js"

INLINE_ATTR_RE = re.compile(r"\bsty" + r"le\s*=\s*[\"']", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


class _FakeDoc(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key, value):
        self[key] = value


def _collect_all_keys(obj) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys.update(_collect_all_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_all_keys(item))
    return keys


class TestP2PM4StaticContracts(unittest.TestCase):
    """Static governance, hooks, setup, and JS structure contracts for M4."""

    def test_hooks_registers_payment_entry_js_permissions_and_validate(self):
        self.assertEqual(hooks.doctype_js.get("Payment Entry"), "public/js/payment_entry.js")
        self.assertEqual(hooks.doctype_list_js.get("Payment Entry"), "public/js/payment_entry_list.js")
        self.assertEqual(
            hooks.permission_query_conditions.get("Payment Entry"),
            "ashan_cn_procurement.services.authorization_service.restricted_doc_permission_query_conditions",
        )
        self.assertEqual(
            hooks.has_permission.get("Payment Entry"),
            "ashan_cn_procurement.services.authorization_service.has_restricted_doc_permission",
        )
        pe_validate = hooks.doc_events.get("Payment Entry", {}).get("validate")
        if isinstance(pe_validate, list):
            self.assertIn(
                "ashan_cn_procurement.services.authorization_service.inherit_restricted_doc_flag",
                pe_validate,
            )
        else:
            self.assertEqual(
                pe_validate,
                "ashan_cn_procurement.services.authorization_service.inherit_restricted_doc_flag",
            )

    def test_setup_configures_pe_restricted_field_and_mr_item_permlevel(self):
        setup_src = (PKG / "setup.py").read_text(encoding="utf-8")
        self.assertIn('"Payment Entry":', setup_src)
        self.assertIn("ensure_p2p_baseline_permissions", setup_src)
        self.assertIn("setup_material_request_commercial_permlevel", setup_src)
        self.assertIn('"Material Request Item"', setup_src)
        self.assertIn('"permlevel"', setup_src)
        for role in ("System Manager", "Purchase Manager", "Purchase User", "Accounts Manager", "Accounts User"):
            self.assertIn(role, setup_src)

    def test_services_do_not_introduce_adhoc_role_checks(self):
        overview_src = (PKG / "services" / "procurement_flow_overview_service.py").read_text(encoding="utf-8")
        self.assertNotIn("frappe.get_" + "roles", overview_src)
        self.assertNotIn("frappe.user_" + "roles", overview_src)
        self.assertNotIn("ignore_permissions" + "=True", overview_src)
        self.assertNotIn("frappe.db." + "commit(", overview_src)

        picker_src = (PKG / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        self.assertIn("can_view_procurement_commercial_info", picker_src)
        self.assertIn("can_view_all_mr", picker_src)
        self.assertIn("can_view_all_rr", picker_src)
        self.assertIn("is_p2p_owner_only", picker_src)
        self.assertIn("ensure_p2p_baseline_permissions", picker_src)

    def test_m4_js_files_have_no_inline_styles_or_decorative_emojis(self):
        for fname in (
            "payment_entry.js",
            "payment_entry_list.js",
            "material_request_list.js",
            "purchase_order_list.js",
            "purchase_receipt_list.js",
            "purchase_invoice_list.js",
        ):
            src = (PUBLIC_JS / fname).read_text(encoding="utf-8")
            self.assertIsNone(INLINE_ATTR_RE.search(src), f"{fname} must not contain inline " + "sty" + "le=")
            self.assertIsNone(EMOJI_RE.search(src), f"{fname} must not contain decorative emoji")

        tax_calc_src = (PUBLIC_JS / "purchase_invoice_tax_calculator.js").read_text(encoding="utf-8")
        self.assertIn("mountP2PDocumentTimeline", tax_calc_src)
        self.assertIn("openP2PUpstreamPicker", tax_calc_src)
        self.assertIn("物料检索选单", tax_calc_src)
        self.assertIn("从物料申请选单", tax_calc_src)
        self.assertIn("从采购订单选单", tax_calc_src)
        self.assertIn("从采购入库选单", tax_calc_src)
        self.assertIn("ashan_can_view_commercial", tax_calc_src)

        pe_src = (PUBLIC_JS / "payment_entry.js").read_text(encoding="utf-8")
        self.assertIn("mountP2PDocumentTimeline", pe_src)
        self.assertIn('payment_type !== "Pay"', pe_src)
        self.assertIn("从未付款发票选单", pe_src)
        self.assertIn("从整算单选单", pe_src)
        self.assertIn("get_pending_payment_reimbursement_rows", pe_src)


class TestP2PTimelineAndIsolationBackend(FrappeTestCase):
    """Server-side contract tests for timeline redaction, stats, stage capability, and overview."""

    def test_mr_to_po_stage_capability_requires_purchase_order_permissions(self):
        def only_mr_perm(dt, ptype="read", *args, **kwargs):
            return dt == "Material Request" and ptype == "read"

        with patch.object(procurement_picker_service.frappe, "has_permission", side_effect=only_mr_perm):
            cap = procurement_picker_service._get_stage_capability("mr_to_po")
        self.assertFalse(cap["can_read"])
        self.assertFalse(cap["can_create"])

        def buyer_perm(dt, ptype="read", *args, **kwargs):
            return (dt == "Material Request" and ptype == "read") or (
                dt == "Purchase Order" and ptype in ("read", "create")
            )

        with patch.object(procurement_picker_service.frappe, "has_permission", side_effect=buyer_perm):
            cap_buyer = procurement_picker_service._get_stage_capability("mr_to_po")
        self.assertTrue(cap_buyer["can_read"])
        self.assertTrue(cap_buyer["can_create"])

    def test_document_p2p_timeline_redacts_commercial_fields_for_non_commercial_user(self):
        mr_doc = _FakeDoc(
            doctype="Material Request",
            name="MAT-MR-0001",
            company="TestCo",
            docstatus=1,
            owner="employee@example.com",
            modified_by="employee@example.com",
            creation="2026-12-01 09:00:00",
            modified="2026-12-02 10:00:00",
            amended_from="",
        )
        discovered = {
            "Material Request": ["MAT-MR-0001"],
            "Purchase Order": ["PUR-ORD-0001"],
            "Purchase Receipt": ["MAT-PRE-0001"],
            "Purchase Invoice": ["ACC-PINV-0001"],
            "Reimbursement Request": ["RR-0001"],
            "Payment Entry": ["ACC-PAY-0001"],
        }

        def fake_sql(sql, params=None, as_dict=False):
            q = str(sql)
            if "FROM `tabComment`" in q:
                return [
                    _FakeDict(comment_type="Submitted", content="", owner="employee@example.com", creation="2026-12-01 09:30:00"),
                    _FakeDict(comment_type="Edit", content="修改单价 rate=99.5 供应商=ABC", owner="buyer@example.com", creation="2026-12-01 11:00:00"),
                    _FakeDict(comment_type="Edit", content="修改交货日期为 2026-12-10", owner="employee@example.com", creation="2026-12-01 12:00:00"),
                ]
            if "FROM `tabMaterial Request`" in q:
                return [_FakeDict(name="MAT-MR-0001", docstatus=1, status="Ordered", doc_date="2026-12-01", total_qty=10, total_stock_qty=10, ordered_qty=10, received_qty=10, uom="个")]
            if "FROM `tabPurchase Order`" in q:
                return [_FakeDict(name="PUR-ORD-0001", docstatus=1, status="Completed", doc_date="2026-12-02", per_received=100, per_billed=100, total_qty=10, received_qty=10, uom="个")]
            if "FROM `tabPurchase Receipt`" in q:
                return [_FakeDict(name="MAT-PRE-0001", docstatus=1, status="Completed", doc_date="2026-12-03", per_billed=100, total_qty=10, billed_line_count=1, uom="个")]
            if "FROM `tabPurchase Invoice`" in q:
                return [_FakeDict(name="ACC-PINV-0001", docstatus=1, status="Paid", doc_date="2026-12-04", is_settled=1, is_partly_paid=0, total_qty=10, uom="个")]
            if "FROM `tabReimbursement Request`" in q:
                return [_FakeDict(name="RR-0001", docstatus=1, doc_date="2026-12-05", payment_status="已付款", is_settled=1, is_partly_paid=0)]
            if "FROM `tabPayment Entry`" in q:
                return [_FakeDict(name="ACC-PAY-0001", docstatus=1, status="Submitted", doc_date="2026-12-06")]
            return []

        def fake_has_perm(dt, ptype="read", doc_or_name=None, *args, **kwargs):
            return dt == "Material Request"

        with (
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=mr_doc),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service.frappe, "has_permission", side_effect=fake_has_perm),
            patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=False),
            patch.object(procurement_picker_service, "_discover_p2p_linked_docs", return_value=discovered),
            patch.object(procurement_picker_service.frappe.db, "sql", side_effect=fake_sql),
            patch.object(procurement_picker_service.frappe.db, "get_value", return_value="张三"),
        ):
            res = procurement_picker_service.get_document_p2p_timeline("Material Request", "MAT-MR-0001")

        self.assertTrue(res["redacted"])
        self.assertFalse(res["can_view_commercial"])
        all_keys = _collect_all_keys(res)
        self.assertFalse(
            all_keys & procurement_picker_service.P2P_REDACTED_FIELDS,
            f"Redacted payload leaked forbidden keys: {sorted(all_keys & procurement_picker_service.P2P_REDACTED_FIELDS)}",
        )
        lifecycle_summaries = " ".join(str(ev.get("summary") or "") for ev in res["doc_lifecycle"])
        self.assertNotIn("99.5", lifecycle_summaries)
        self.assertNotIn("ABC", lifecycle_summaries)
        self.assertIn("2026-12-10", lifecycle_summaries)

        stage_map = {s["stage_key"]: s for s in res["p2p_stages"]}
        self.assertTrue(stage_map["mr"]["docs"][0]["clickable"])
        for downstream_key in ("po", "pr", "pi", "rr", "pe"):
            self.assertFalse(stage_map[downstream_key]["docs"][0]["clickable"])

    def test_document_p2p_timeline_commercial_user_receives_supplier_and_amount(self):
        mr_doc = _FakeDoc(
            doctype="Material Request",
            name="MAT-MR-0001",
            company="TestCo",
            docstatus=1,
            owner="employee@example.com",
            modified_by="employee@example.com",
            creation="2026-12-01 09:00:00",
            modified="2026-12-01 09:30:00",
            amended_from="",
        )
        discovered = {
            "Material Request": ["MAT-MR-0001"],
            "Purchase Order": ["PUR-ORD-0001"],
            "Purchase Receipt": [],
            "Purchase Invoice": [],
            "Reimbursement Request": [],
            "Payment Entry": [],
        }

        def fake_sql(sql, params=None, as_dict=False):
            q = str(sql)
            if "FROM `tabMaterial Request`" in q:
                return [_FakeDict(name="MAT-MR-0001", docstatus=1, status="Ordered", doc_date="2026-12-01", total_qty=10, total_stock_qty=10, ordered_qty=10, received_qty=0, uom="个", doc_amount=500.0)]
            if "FROM `tabPurchase Order`" in q:
                return [_FakeDict(name="PUR-ORD-0001", docstatus=1, status="To Receive and Bill", doc_date="2026-12-02", per_received=0, per_billed=0, supplier="SUP-001", supplier_name="测试供应商", grand_total=565.0, total_qty=10, received_qty=0, uom="个")]
            return []

        with (
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=mr_doc),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
            patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=True),
            patch.object(procurement_picker_service, "_discover_p2p_linked_docs", return_value=discovered),
            patch.object(procurement_picker_service.frappe.db, "sql", side_effect=fake_sql),
            patch.object(procurement_picker_service.frappe.db, "get_value", return_value="采购员"),
        ):
            res = procurement_picker_service.get_document_p2p_timeline("Material Request", "MAT-MR-0001")

        self.assertFalse(res["redacted"])
        self.assertTrue(res["can_view_commercial"])
        po_doc = next(s for s in res["p2p_stages"] if s["stage_key"] == "po")["docs"][0]
        self.assertEqual(po_doc["supplier_name"], "测试供应商")
        self.assertEqual(po_doc["grand_total"], 565.0)
        self.assertTrue(po_doc["clickable"])

    def test_get_p2p_doctype_list_stats_uses_get_list_and_omits_amount_when_redacted(self):
        fake_rows = [
            {"name": "PUR-ORD-1", "docstatus": 0, "status": "Draft", "grand_total": 100.0},
            {"name": "PUR-ORD-2", "docstatus": 1, "status": "To Receive and Bill", "grand_total": 250.0},
        ]
        with (
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
            patch.object(procurement_picker_service, "assert_company_access") as mock_comp,
            patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=False),
            patch.object(procurement_picker_service.frappe, "get_list", return_value=fake_rows) as mock_get_list,
        ):
            stats_redacted = procurement_picker_service.get_p2p_doctype_list_stats("Purchase Order", company="TestCo")

        mock_comp.assert_called_once_with("TestCo")
        mock_get_list.assert_called_once()
        self.assertTrue(stats_redacted["redacted"])
        self.assertNotIn("total_amount", stats_redacted)
        self.assertEqual(stats_redacted["total_count"], 2)
        self.assertEqual(stats_redacted["draft_count"], 1)
        self.assertEqual(stats_redacted["pending_count"], 1)

        with (
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_list", return_value=fake_rows),
        ):
            stats_full = procurement_picker_service.get_p2p_doctype_list_stats("Purchase Order", company="TestCo")

        self.assertFalse(stats_full["redacted"])
        self.assertEqual(stats_full["total_amount"], 350.0)

    def test_get_pending_payment_reimbursement_rows_handles_defaults_and_sub_invoices(self):
        rr_rows = [
            _FakeDict(
                rr_name="RR-001",
                company="TestCo",
                applicant="李四",
                posting_date="2026-12-05",
                purpose="物料整算",
                total_amount=300.0,
                paid_amount=0.0,
                outstanding_amount=300.0,
                payment_status="未付款",
                biz_mode="现金报销",
                owner="fin@example.com",
                docstatus=1,
            )
        ]
        sub_rows = [
            _FakeDict(
                rr_name="RR-001",
                pi_name="ACC-PINV-001",
                supplier="供应商甲",
                bill_no="INV-100",
                posting_date="2026-12-04",
                grand_total=300.0,
                outstanding_amount=300.0,
            )
        ]
        with (
            patch.object(procurement_picker_service, "_assert_stage_access") as mock_stage,
            patch.object(procurement_picker_service, "_resolve_companies", return_value=["TestCo"]),
            patch.object(procurement_picker_service, "_restricted_sql_clause", return_value=""),
            patch.object(procurement_picker_service, "filter_rows_by_doctype_permission", side_effect=lambda r, *a: r),
            patch.object(procurement_picker_service.frappe.db, "sql", side_effect=[rr_rows, sub_rows]),
        ):
            res = procurement_picker_service.get_pending_payment_reimbursement_rows(filters='{"supplier": "甲"}')

        mock_stage.assert_called_once_with("pi_to_pay", "read")
        self.assertEqual(res["count"], 1)
        sub_inv = res["rows"][0]["sub_invoices"][0]
        self.assertEqual(sub_inv["pi_name"], "ACC-PINV-001")
        self.assertEqual(sub_inv["supplier"], "供应商甲")
        self.assertEqual(sub_inv["outstanding_amount"], 300.0)

    def test_get_document_audit_timeline_filters_commercial_edits_on_mr(self):
        mr_doc = _FakeDoc(
            doctype="Material Request",
            name="MAT-MR-0001",
            company="TestCo",
            docstatus=1,
            owner="employee@example.com",
            modified_by="employee@example.com",
            creation="2026-12-01 09:00:00",
            modified="2026-12-02 09:00:00",
        )
        comments = [
            _FakeDict(name="C1", comment_type="Edit", content="就地修改单价 rate=88", owner="buyer@example.com", creation="2026-12-01 10:00:00"),
            _FakeDict(name="C2", comment_type="Edit", content="就地修改数量 qty=12", owner="employee@example.com", creation="2026-12-01 11:00:00"),
        ]
        with (
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=mr_doc),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
            patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=False),
            patch.object(procurement_picker_service.frappe.db, "sql", return_value=comments),
            patch.object(procurement_picker_service.frappe.db, "get_value", return_value="员工"),
        ):
            res = procurement_picker_service.get_document_audit_timeline("Material Request", "MAT-MR-0001")

        joined = " ".join(str(x.get("summary") or "") for x in res["timeline"])
        self.assertNotIn("rate=88", joined)
        self.assertIn("qty=12", joined)

    def test_sidebar_kpis_enforce_owner_filter_for_restricted_mr_and_po(self):
        from ashan_cn_procurement.services import reimbursement_picker_service

        captured_queries: list[str] = []

        def fake_sql(sql, params=None, *args, **kwargs):
            captured_queries.append(str(sql))
            return [[2]]

        with (
            patch.object(procurement_picker_service, "_resolve_companies", return_value=["TestCo"]),
            patch.object(procurement_picker_service.frappe, "session", _FakeDict(user="emp@example.com")),
            patch.object(procurement_picker_service, "can_view_all_mr", return_value=False),
            patch.object(procurement_picker_service, "is_p2p_owner_only", return_value=True),
            patch.object(procurement_picker_service, "_restricted_sql_clause", return_value=""),
            patch.object(procurement_picker_service, "_meta_has", return_value=True),
            patch.object(procurement_picker_service.frappe, "has_permission", side_effect=lambda dt, *a: dt in ("Material Request", "Purchase Order")),
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=False),
            patch.object(procurement_picker_service.frappe.db, "sql", side_effect=fake_sql),
            patch.object(authorization_service, "can_module_access", return_value=False),
            patch.object(reimbursement_picker_service, "get_reimbursement_reminder_summary", return_value={"sidebar_badge_count": 0}),
        ):
            kpis = procurement_picker_service.get_sidebar_notification_kpis(company="TestCo")

        self.assertEqual(kpis["material-request-workbench"], 2)
        self.assertTrue(any("mr.owner = %s" in q for q in captured_queries))
        self.assertTrue(any("po.owner = %s" in q for q in captured_queries))

    def test_flow_overview_scope_and_sanitized_rows_redact_supplier_and_amount(self):
        caps = {"po_read": True, "pr_read": True, "pi_read": True, "pe_read": True}
        with (
            patch.object(procurement_flow_overview_service, "can_view_procurement_commercial_info", return_value=False),
            patch.object(procurement_flow_overview_service, "is_p2p_owner_only", return_value=False),
        ):
            eff_scope, can_comp = procurement_flow_overview_service._resolve_effective_scope("company", caps)
        self.assertEqual(eff_scope, "mine")
        self.assertFalse(can_comp)

        with (
            patch.object(procurement_flow_overview_service, "can_view_procurement_commercial_info", return_value=True),
            patch.object(procurement_flow_overview_service, "is_p2p_owner_only", side_effect=lambda dt: dt == "Purchase Order"),
        ):
            eff_scope2, can_comp2 = procurement_flow_overview_service._resolve_effective_scope("company", caps)
        self.assertEqual(eff_scope2, "mine")
        self.assertFalse(can_comp2)

        raw_rows = [
            _FakeDict(
                mr_name="MAT-MR-0001",
                company="TestCo",
                transaction_date="2026-12-01",
                docstatus=1,
                status="Ordered",
                doc_details="钢板 (10个)",
                total_qty=10.0,
                ordered_qty=10.0,
                received_qty=5.0,
                eta_date="2026-12-10",
                po_count=1,
                pr_count=1,
                pi_count=0,
                pi_unpaid_count=0,
            )
        ]
        with patch.object(procurement_flow_overview_service.frappe.db, "sql", return_value=raw_rows):
            sanitized = procurement_flow_overview_service._query_sanitized_mr_progress_rows(
                ("TestCo",), "emp@example.com", "po"
            )
        self.assertEqual(len(sanitized), 1)
        self.assertNotIn("supplier", sanitized[0])
        self.assertNotIn("amount", sanitized[0])
        self.assertTrue(sanitized[0]["redacted"])

    def test_document_details_never_outputs_currency_for_material_request(self):
        pending_str = document_details.format_pending_doc_details([
            {"name": "零数量物料", "qty": 0, "uom": "个", "amount": 999.0},
            {"name": "正常物料", "qty": 5, "uom": "套", "amount": 500.0},
        ])
        self.assertNotIn("¥", pending_str)
        self.assertIn("零数量物料", pending_str)

        mr_doc = _FakeDoc(
            doctype="Material Request",
            name="MAT-MR-ZERO",
            items=[_FakeDoc(item_name="无数量物料", item_code="WL-001", description="规格A", qty=0, uom="个", amount=888.0, stock_qty=0, ordered_qty=0, conversion_factor=1)],
        )
        document_details.update_doc_details(mr_doc)
        self.assertNotIn("¥", mr_doc.custom_doc_details)
        self.assertNotIn("¥", mr_doc.get("custom_pending_doc_details") or "")

    def test_get_document_audit_timeline_redacts_all_doctypes_and_cancelled_comments_when_non_commercial(self):
        for dt in ("Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Reimbursement Request", "Payment Entry"):
            doc = _FakeDoc(
                doctype=dt,
                name=f"{dt[:2]}-RED-01",
                company="TestCo",
                docstatus=2,
                owner="emp@example.com",
                modified_by="emp@example.com",
                creation="2026-12-01 09:00:00",
                modified="2026-12-02 09:00:00",
            )
            comments = [
                _FakeDict(name="C1", comment_type="Edit", content="就地修改单据：订单总额 ¥9,876.54 rate=123.45 供应商 SECRET-SUPPLIER-CO", owner="buyer@example.com", creation="2026-12-01 10:00:00"),
                _FakeDict(name="C2", comment_type="Cancelled", content="作废原因：供应商 秘密供应商有限公司 金额 ¥9,876.54", owner="buyer@example.com", creation="2026-12-01 11:00:00"),
                _FakeDict(name="C3", comment_type="Comment", content="发票号 INV-SECRET-9988 已收到", owner="buyer@example.com", creation="2026-12-01 12:00:00"),
            ]
            with (
                patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
                patch.object(procurement_picker_service.frappe, "get_doc", return_value=doc),
                patch.object(procurement_picker_service, "assert_company_access"),
                patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
                patch.object(procurement_picker_service, "can_view_procurement_commercial_info", return_value=False),
                patch.object(procurement_picker_service.frappe.db, "sql", return_value=comments),
                patch.object(procurement_picker_service.frappe.db, "get_value", return_value="员工"),
            ):
                res = procurement_picker_service.get_document_audit_timeline(dt, doc.name)
            serialized = json.dumps(res, ensure_ascii=False)
            for forbidden in ("9,876.54", "123.45", "SECRET-SUPPLIER-CO", "秘密供应商有限公司", "INV-SECRET-9988", "¥"):
                self.assertNotIn(forbidden, serialized, f"{dt} audit timeline leaked {forbidden!r}")

    def test_flow_overview_node_records_redacts_summary_and_progress_text_when_non_commercial(self):
        caps = {
            "mr_read": True, "mr_create": True,
            "po_read": True, "po_create": False,
            "pr_read": True, "pr_create": False,
            "pi_read": True, "pi_create": False,
            "rr_read": True, "rr_create": True,
            "pe_read": True, "pe_create": False,
            "se_read": False, "se_create": False,
        }

        def fake_sql(sql, params=None, as_dict=False, pluck=False):
            q = str(sql)
            if "FROM `tabCompany`" in q:
                return ["TestCo"]
            if "FROM `tabPurchase Receipt` pr" in q:
                return [_FakeDict(
                    docname="PR-1", company="TestCo", posting_date="2026-12-03", status="To Bill",
                    supplier="SECRET-SUPPLIER-CO", grand_total=9876.54, owner="wh@example.com",
                    biz_mode="标准采购", doc_details="钢板 (¥9,876.54)", per_billed=0,
                )]
            if "FROM `tabPurchase Invoice` pi" in q:
                return [_FakeDict(
                    docname="PI-1", company="TestCo", posting_date="2026-12-04",
                    bill_no="INV-SECRET-9988", supplier="SECRET-SUPPLIER-CO",
                    grand_total=9876.54, outstanding_amount=456.78, owner="fin@example.com",
                    biz_mode="标准采购", doc_details="",
                )]
            if "FROM `tabReimbursement Request` rr" in q:
                return [_FakeDict(
                    docname="RR-1", company="TestCo", posting_date="2026-12-05",
                    docstatus=1, title="报销", total_amount=9876.54, outstanding_amount=456.78,
                    owner="emp@example.com", biz_mode="现金报销", doc_details="办公用品 (¥9,876.54)",
                )]
            return []

        for node_key in ("pr", "pi", "rr"):
            with (
                patch.object(procurement_flow_overview_service, "_assert_authenticated_overview_user", return_value="emp@example.com"),
                patch.object(procurement_flow_overview_service, "get_allowed_companies", return_value=None),
                patch.object(procurement_flow_overview_service, "_get_capabilities", return_value=caps),
                patch.object(procurement_flow_overview_service, "can_view_procurement_commercial_info", return_value=False),
                patch.object(procurement_flow_overview_service, "is_p2p_owner_only", return_value=False),
                patch.object(procurement_flow_overview_service, "filter_rows_by_doctype_permission", side_effect=lambda r, *a: r),
                patch.object(procurement_flow_overview_service.frappe.db, "sql", side_effect=fake_sql),
            ):
                res = procurement_flow_overview_service.get_procurement_flow_node_records(node_key, company="TestCo", scope="mine")
            serialized = json.dumps(res, ensure_ascii=False)
            for forbidden in ("¥", "9,876.54", "456.78", "INV-SECRET-9988", "SECRET-SUPPLIER-CO"):
                self.assertNotIn(forbidden, serialized, f"node_key={node_key} leaked {forbidden!r}")

    def test_flow_payment_mode_is_optional_and_never_inferred(self):
        service = procurement_flow_overview_service
        caps = dict.fromkeys(("mr_read", "po_read", "pr_read", "pi_read", "rr_read", "pe_read"), True)
        for has_mode, mode in ((False, None), (True, None), (True, "自办电汇")):
            payment = _FakeDict(
                docname="PE-1", company="TestCo", posting_date="2026-12-06", supplier="Supplier",
                paid_amount=9876.54, mode_of_payment="银行转账", owner="fin@example.com", biz_mode=mode,
            )
            with (
                self.subTest(has_mode=has_mode, mode=mode),
                patch.object(service, "_assert_authenticated_overview_user", return_value=payment.owner),
                patch.object(service, "_resolve_scope_companies", return_value=(["TestCo"], ["TestCo"], "TestCo")),
                patch.object(service, "_get_capabilities", return_value=caps),
                patch.object(service, "_resolve_effective_scope", return_value=("mine", False)),
                patch.object(service, "can_view_procurement_commercial_info", return_value=True),
                patch.object(service.frappe.db, "has_column", return_value=has_mode) as column,
                patch.object(service.frappe.db, "sql", return_value=[payment]) as query,
                patch.object(service, "filter_rows_by_doctype_permission", return_value=[payment]) as allowed,
            ):
                result = service.get_procurement_flow_node_records("pe", company="TestCo", scope="mine")
                column.assert_called_once_with("Payment Entry", "custom_biz_mode")
                sql, params = query.call_args.args
                self.assertEqual("pe.custom_biz_mode" in sql, has_mode)
                self.assertEqual(params, {"companies": ("TestCo",), "user": payment.owner, "owner_only": 1})
                allowed.assert_called_once_with([payment], "Payment Entry", "docname")
                row, = result["rows"]
                self.assertEqual(row["amount"], payment.paid_amount)
                self.assertEqual(row["biz_mode"], mode or "")
                self.assertEqual(row["progress_text"], f"渠道: {mode}" if mode else "已付款")

    def test_flow_overview_node_records_redacts_all_node_keys_and_currency_formats(self):
        caps = {
            "mr_read": True, "mr_create": True,
            "po_read": True, "po_create": False,
            "pr_read": True, "pr_create": False,
            "pi_read": True, "pi_create": False,
            "rr_read": True, "rr_create": True,
            "pe_read": True, "pe_create": False,
            "se_read": False, "se_create": False,
        }

        def fake_sql(sql, params=None, as_dict=False, pluck=False):
            q = str(sql)
            if "FROM `tabCompany`" in q:
                return ["TestCo"]
            if "FROM `tabMaterial Request` mr" in q:
                return [_FakeDict(
                    docname="MR-1", company="TestCo", transaction_date="2026-12-01", docstatus=1,
                    status="Ordered", owner="emp@example.com", doc_details="螺栓 (RMB 120.00)",
                    total_qty=10, ordered_qty=10, received_qty=0, total_amount=120.0,
                )]
            if "FROM `tabPurchase Order` po" in q:
                return [_FakeDict(
                    docname="PO-1", company="TestCo", transaction_date="2026-12-02", schedule_date="2026-12-10",
                    docstatus=1, status="To Receive", supplier="SECRET-SUPPLIER-CO", grand_total=500.0,
                    owner="buyer@example.com", doc_details="轴承 (500.00元)", per_received=0, per_billed=0,
                )]
            if "FROM `tabPurchase Receipt` pr" in q:
                return [_FakeDict(
                    docname="PR-1", company="TestCo", posting_date="2026-12-03", status="To Bill",
                    supplier="SECRET-SUPPLIER-CO", grand_total=9876.54, owner="wh@example.com",
                    biz_mode="标准采购", doc_details="钢板 (¥9,876.54)", per_billed=0,
                )]
            if "FROM `tabPurchase Invoice` pi" in q:
                return [_FakeDict(
                    docname="PI-1", company="TestCo", posting_date="2026-12-04",
                    bill_no="INV-SECRET-9988", supplier="SECRET-SUPPLIER-CO",
                    grand_total=9876.54, outstanding_amount=456.78, owner="fin@example.com",
                    biz_mode="自办电汇", doc_details="钢板 (¥9,876.54)",
                )]
            if "FROM `tabReimbursement Request` rr" in q:
                return [_FakeDict(
                    docname="RR-1", company="TestCo", posting_date="2026-12-05",
                    docstatus=1, title="报销 (¥300.00)", total_amount=9876.54, outstanding_amount=456.78,
                    owner="emp@example.com", biz_mode="现金报销", doc_details="",
                )]
            if "FROM `tabPayment Entry` pe" in q:
                return [_FakeDict(
                    docname="PE-1", company="TestCo", posting_date="2026-12-06",
                    supplier="SECRET-SUPPLIER-CO", paid_amount=9876.54, mode_of_payment="银行转账",
                    owner="fin@example.com", biz_mode="对公付款",
                )]
            return []

        for node_key in ("mr", "po", "pr", "pi", "wire", "rr", "reim", "pe"):
            with (
                patch.object(procurement_flow_overview_service, "_assert_authenticated_overview_user", return_value="emp@example.com"),
                patch.object(procurement_flow_overview_service, "get_allowed_companies", return_value=None),
                patch.object(procurement_flow_overview_service, "_get_capabilities", return_value=caps),
                patch.object(procurement_flow_overview_service, "can_view_procurement_commercial_info", return_value=False),
                patch.object(procurement_flow_overview_service, "is_p2p_owner_only", return_value=False),
                patch.object(procurement_flow_overview_service, "filter_rows_by_doctype_permission", side_effect=lambda r, *a: r),
                patch.object(procurement_flow_overview_service.frappe.db, "sql", side_effect=fake_sql),
            ):
                res = procurement_flow_overview_service.get_procurement_flow_node_records(node_key, company="TestCo", scope="mine")
            serialized = json.dumps(res, ensure_ascii=False)
            for forbidden in ("¥", "RMB", "120.00", "500.00元", "9,876.54", "456.78", "300.00", "INV-SECRET-9988", "发票号", "SECRET-SUPPLIER-CO"):
                self.assertNotIn(forbidden, serialized, f"node_key={node_key} leaked {forbidden!r}")

    def test_get_payment_entry_sub_invoices_checks_pe_and_pi_permissions(self):
        pe_doc = _FakeDoc(
            doctype="Payment Entry",
            name="PE-001",
            company="TestCo",
            party="SUP-1",
            paid_amount=300.0,
            posting_date="2026-12-10",
        )
        refs = [
            _FakeDict(
                reference_doctype="Purchase Invoice",
                reference_name="PI-ALLOWED",
                total_amount=100.0,
                outstanding_amount=0.0,
                allocated_amount=100.0,
                bill_no="INV-OK",
                bill_date="2026-12-08",
                invoice_date="2026-12-08",
                supplier="SUP-1",
                grand_total=100.0,
            ),
            _FakeDict(
                reference_doctype="Purchase Invoice",
                reference_name="PI-SECRET",
                total_amount=200.0,
                outstanding_amount=0.0,
                allocated_amount=200.0,
                bill_no="INV-SECRET",
                bill_date="2026-12-09",
                invoice_date="2026-12-09",
                supplier="SUP-SECRET",
                grand_total=200.0,
            ),
        ]

        with (
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=pe_doc),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=False),
        ):
            with self.assertRaises(frappe.PermissionError):
                procurement_picker_service.get_payment_entry_sub_invoices("PE-001")

        def partial_perm(dt, ptype="read", doc_or_name=None, *args, **kwargs):
            if dt == "Payment Entry":
                return True
            if dt == "Purchase Invoice":
                return doc_or_name == "PI-ALLOWED"
            return False

        with (
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=pe_doc),
            patch.object(procurement_picker_service, "assert_company_access"),
            patch.object(procurement_picker_service.frappe, "has_permission", side_effect=partial_perm),
            patch.object(procurement_picker_service.frappe.db, "sql", return_value=refs),
        ):
            res = procurement_picker_service.get_payment_entry_sub_invoices("PE-001")

        self.assertEqual(res["count"], 1)
        self.assertEqual([inv["name"] for inv in res["invoices"]], ["PI-ALLOWED"])

    def test_get_all_payment_entry_references_applies_restricted_sql_and_filters_pe_and_pi(self):
        captured_sql: list[str] = []
        raw_rows = [
            _FakeDict(
                per_name="PER-1",
                pe_name="PE-1",
                company="TestCo",
                supplier="SUP-1",
                posting_date="2026-12-10",
                paid_from="Bank",
                reference_doctype="Purchase Invoice",
                reference_name="PI-OK",
                bill_no="INV-1",
                total_amount=100.0,
                allocated_amount=100.0,
                outstanding_amount=0.0,
                status="Submitted",
                docstatus=1,
                owner="fin@example.com",
            ),
            _FakeDict(
                per_name="PER-2",
                pe_name="PE-1",
                company="TestCo",
                supplier="SUP-1",
                posting_date="2026-12-10",
                paid_from="Bank",
                reference_doctype="Purchase Invoice",
                reference_name="PI-RESTRICTED",
                bill_no="INV-2",
                total_amount=200.0,
                allocated_amount=200.0,
                outstanding_amount=0.0,
                status="Submitted",
                docstatus=1,
                owner="fin@example.com",
            ),
        ]

        def fake_sql(sql, params=None, as_dict=False):
            captured_sql.append(str(sql))
            return raw_rows

        def fake_filter(rows, dt, field):
            if dt == "Payment Entry":
                return rows
            if dt == "Purchase Invoice":
                return [r for r in rows if r.get(field) == "PI-OK"]
            return rows

        with (
            patch.object(procurement_picker_service, "_assert_stage_access"),
            patch.object(procurement_picker_service, "_resolve_companies", return_value=["TestCo"]),
            patch.object(
                procurement_picker_service,
                "_restricted_sql_clause",
                side_effect=lambda alias, dt: f" AND COALESCE({alias}.custom_is_restricted_doc, 0) = 0 ",
            ),
            patch.object(procurement_picker_service.frappe.db, "sql", side_effect=fake_sql),
            patch.object(procurement_picker_service, "filter_rows_by_doctype_permission", side_effect=fake_filter),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
        ):
            res = procurement_picker_service.get_all_payment_entry_references(company="TestCo")

        self.assertIn("COALESCE(pe.custom_is_restricted_doc, 0) = 0", captured_sql[0])
        self.assertIn("COALESCE(pi.custom_is_restricted_doc, 0) = 0", captured_sql[0])
        self.assertEqual(res["count"], 1)
        self.assertEqual([r["reference_name"] for r in res["rows"]], ["PI-OK"])


@unittest.skipUnless(shutil.which("node"), "Node.js is required to execute JS runtime tests")
class TestP2PNativeFormAndListJSRuntime(unittest.TestCase):
    """Execute M4 form and list scripts in Node.js vm to verify runtime behavior."""

    def _run_node(self, script: str) -> dict:
        node_bin = shutil.which("node")
        proc = subprocess.run(
            [node_bin, "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        return json.loads(proc.stdout.strip())

    def test_procurement_overview_discards_late_records_and_superseded_refreshes(self):
        path = PKG / "ashan_cn_procurement/page/procurement_flow_overview/procurement_flow_overview.js"
        script = """
const vm = require("vm"), fs = require("fs"), assert = require("node:assert/strict");
const queue = [];
const frappe = {pages: {"procurement-flow-overview": {}}, call: request =>
    new Promise(resolve => queue.push({request, resolve}))};
const source = fs.readFileSync(SOURCE_PATH, "utf8");
const Controller = vm.runInNewContext(source + "\\nProcurementFlowOverview", {frappe});
const chain = new Proxy({}, {get: () => () => chain});
const view = Object.assign(Object.create(Controller.prototype), {
    $body: chain, selected_node: "mr", active_company: "A", scope: "mine",
    _node_seq: 0, _overview_seq: 0, render_scope_control() {}, render_company_indicator() {},
    render_swimlanes() {}, render_detail_table(result) {this.visible = result.rows;},
});
(async () => {
    const oldRows = view.load_node_records();
    const obsolete = view.refresh_all();
    view.active_company = "B";
    const latest = view.refresh_all();
    const result = {node_key: "mr", access_mode: "operable", redacted: false};
    const overview = {scope: "mine", nodes: {mr: {access_mode: "operable"}}};
    queue[0].resolve({message: {...result, rows: [{docname: "A"}]}});
    queue[1].resolve({message: overview});
    await Promise.all([oldRows, obsolete]);
    assert.equal(view.node_data, null);
    assert.equal(queue.length, 3);
    queue[2].resolve({message: overview});
    await new Promise(setImmediate);
    assert.equal(queue[3].request.args.company, "B");
    queue[3].resolve({message: {...result, rows: [{docname: "B"}]}});
    await latest;
    console.log(JSON.stringify(view.visible));
})().catch(error => { console.error(error); process.exitCode = 1; });
""".replace("SOURCE_PATH", json.dumps(str(path)))
        self.assertEqual(self._run_node(script), [{"docname": "B"}])

    def test_payment_entry_js_only_enables_pickers_for_pay(self):
        js_path = PUBLIC_JS / "payment_entry.js"
        script = f"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const handlers = {{}};
const timelineCalls = [];
const sandbox = {{
  __: (s) => s,
  flt: (v) => Number(v || 0),
  window: null,
  AshanUI: {{
    mountP2PDocumentTimeline: (frm) => timelineCalls.push(frm.doc.name),
    openP2PUpstreamPicker: () => {{}},
    escapeHtml: (s) => String(s || ""),
    formatMoney: (v) => String(v || 0),
  }},
  frappe: {{
    boot: {{ ashan_can_view_confidential: false }},
    ui: {{ form: {{ on: (dt, h) => {{ handlers[dt] = h; }} }} }},
  }},
}};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);

function makeFrm(paymentType, docstatus) {{
  const btns = [];
  const removed = [];
  return {{
    doctype: "Payment Entry",
    doc: {{ name: "PE-1", payment_type: paymentType, docstatus }},
    page: {{}},
    fields_dict: {{ custom_is_restricted_doc: {{}} }},
    toggle_display() {{}},
    set_df_property() {{}},
    add_custom_button: (lbl) => btns.push(lbl),
    remove_custom_button: (lbl) => removed.push(lbl),
    _btns: btns,
  }};
}}

const payFrm = makeFrm("Pay", 0);
handlers["Payment Entry"].refresh(payFrm);
const recvFrm = makeFrm("Receive", 0);
handlers["Payment Entry"].refresh(recvFrm);
console.log(JSON.stringify({{
  payBtns: payFrm._btns,
  recvBtns: recvFrm._btns,
  timelineCalls,
}}));
"""
        res = self._run_node(script)
        self.assertEqual(res["payBtns"], ["从未付款发票选单", "从整算单选单"])
        self.assertEqual(res["recvBtns"], [])
        self.assertEqual(len(res["timelineCalls"]), 2)

    def test_purchase_invoice_tax_calculator_wires_company_timeline_and_pickers(self):
        js_path = PUBLIC_JS / "purchase_invoice_tax_calculator.js"
        script = f"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const handlers = {{}};
const timelineDoctypes = [];
const sandbox = {{
  __: (s) => s,
  flt: (v) => Number(v || 0),
  cint: (v) => parseInt(v || 0, 10),
  locals: {{}},
  $: () => ({{ length: 0, each() {{}}, append() {{}}, remove() {{}}, after() {{}}, find() {{ return {{ remove() {{}}, after() {{}}, append() {{}}, length: 0 }}; }} }}),
  window: null,
  ashan: {{}},
  AshanUI: {{
    mountP2PDocumentTimeline: (frm) => timelineDoctypes.push(frm.doctype),
    openP2PUpstreamPicker: () => {{}},
    canReadTaxInvoices: () => true,
    TaxInvoicePicker: function() {{}},
    escapeHtml: (s) => String(s || ""),
    formatMoney: (v) => String(v || 0),
  }},
  frappe: {{
    boot: {{ ashan_can_view_commercial: false, ashan_can_view_confidential: false }},
    provide: (ns) => {{
      const parts = ns.split(".");
      let cur = sandbox;
      for (const p of parts) {{ cur[p] = cur[p] || {{}}; cur = cur[p]; }}
    }},
    ui: {{ form: {{ Form: function() {{}}, on: (dt, h) => {{ handlers[dt] = h; }} }} }},
    form: {{ formatters: {{ Currency: () => "" }} }},
    db: {{ get_list: () => Promise.resolve([]) }},
  }},
}};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);

const hiddenGridCols = [];
const mrFrm = {{
  doctype: "Material Request",
  doc: {{ name: "MR-1", docstatus: 0, items: [] }},
  fields_dict: {{
    items: {{ grid: {{ set_column_disp: (fn, disp) => {{ if (!disp) hiddenGridCols.push(fn); }} }} }},
  }},
  _btns: [],
  toggle_display() {{}},
  set_df_property() {{}},
  remove_custom_button() {{}},
  add_custom_button(lbl) {{ this._btns.push(lbl); }},
}};
handlers["Material Request"].refresh(mrFrm);

const piProps = {{}};
const piFrm = {{
  doctype: "Purchase Invoice",
  is_new: () => true,
  doc: {{ name: "NEW-PI", docstatus: 0, company: "", items: [] }},
  fields_dict: {{ company: {{}}, items: {{ grid: {{ set_column_disp() {{}} }} }} }},
  _btns: [],
  get_field: () => null,
  toggle_display(fn, v) {{ piProps[fn + "_disp"] = v; }},
  set_df_property(fn, prop, v) {{ piProps[fn + "_" + prop] = v; }},
  remove_custom_button() {{}},
  add_custom_button(lbl) {{ this._btns.push(lbl); }},
  add_child() {{ return {{}}; }},
  refresh_field() {{}},
}};
handlers["Purchase Invoice"].refresh(piFrm);

const poFrm = {{ doctype: "Purchase Order", doc: {{ docstatus: 0, items: [] }}, fields_dict: {{}}, _btns: [], toggle_display() {{}}, set_df_property() {{}}, remove_custom_button() {{}}, add_custom_button(l) {{ this._btns.push(l); }} }};
handlers["Purchase Order"].refresh(poFrm);

const prFrm = {{ doctype: "Purchase Receipt", is_new: () => true, doc: {{ docstatus: 0, items: [] }}, fields_dict: {{}}, _btns: [], toggle_display() {{}}, set_df_property() {{}}, remove_custom_button() {{}}, add_custom_button(l) {{ this._btns.push(l); }} }};
handlers["Purchase Receipt"].refresh(prFrm);

console.log(JSON.stringify({{
  timelineDoctypes,
  hiddenGridCols,
  mrBtns: mrFrm._btns,
  poBtns: poFrm._btns,
  prBtns: prFrm._btns,
  piBtns: piFrm._btns,
  piCompanyDisp: piProps.company_disp,
  piCompanyHidden: piProps.company_hidden,
  piCompanyReqd: piProps.company_reqd,
}}));
"""
        res = self._run_node(script)
        self.assertEqual(res["timelineDoctypes"], ["Material Request", "Purchase Invoice", "Purchase Order", "Purchase Receipt"])
        self.assertIn("rate", res["hiddenGridCols"])
        self.assertIn("amount", res["hiddenGridCols"])
        self.assertIn("物料检索选单", res["mrBtns"])
        self.assertIn("从物料申请选单", res["poBtns"])
        self.assertIn("从采购订单选单", res["prBtns"])
        self.assertIn("从采购入库选单", res["piBtns"])
        self.assertTrue(res["piCompanyDisp"])
        self.assertEqual(res["piCompanyHidden"], 0)
        self.assertEqual(res["piCompanyReqd"], 1)

    def test_all_five_list_views_call_sync_list_view_with_work_context(self):
        cases = [
            ("material_request_list.js", "Material Request"),
            ("purchase_order_list.js", "Purchase Order"),
            ("purchase_receipt_list.js", "Purchase Receipt"),
            ("purchase_invoice_list.js", "Purchase Invoice"),
            ("payment_entry_list.js", "Payment Entry"),
        ]
        for fname, doctype in cases:
            js_path = PUBLIC_JS / fname
            script = f"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const syncCalls = [];
const buttons = [];
const sandbox = {{
  __: (s) => s,
  ashan: undefined,
  window: null,
  AshanUI: {{
    getProcurementP2PFlags: () => ({{}}),
    resolveProcurementRoute: (k) => [k],
    syncListViewWithWorkContext: (lv, dt) => syncCalls.push(dt),
  }},
  frappe: {{
    set_route() {{}},
    listview_settings: {{}},
  }},
}};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);
sandbox.frappe.listview_settings[{json.dumps(doctype)}].onload({{
  page: {{ add_inner_button: (lbl) => buttons.push(lbl) }},
}});
console.log(JSON.stringify({{ syncCalls, buttons }}));
"""
            res = self._run_node(script)
            self.assertEqual(res["syncCalls"], [doctype], f"{fname} did not call syncListViewWithWorkContext({doctype})")
            self.assertGreaterEqual(len(res["buttons"]), 1, f"{fname} missing navigation action button")
