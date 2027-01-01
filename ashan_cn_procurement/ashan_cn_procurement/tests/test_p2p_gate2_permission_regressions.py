# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Gate 2 permission isolation & restricted-doc regression tests."""

from __future__ import annotations

import importlib
import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    import frappe

    HAS_FRAPPE = True
except ImportError:
    HAS_FRAPPE = False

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

    frappe = sys.modules.get("frappe") or types.ModuleType("frappe")
    sys.modules["frappe"] = frappe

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
        ("count", lambda *a, **kw: 0),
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
    _ensure_attr(frappe_utils, "flt", lambda v, p=None: round(float(v or 0), p) if p is not None else float(v or 0))
    _ensure_attr(frappe_utils, "getdate", lambda v=None: v)
    _ensure_attr(frappe_utils, "nowdate", lambda: "2026-12-29")
    _ensure_attr(frappe_utils, "now_datetime", lambda: "2026-12-29 00:00:00")
    _ensure_attr(frappe_utils, "strip_html", lambda s: re.sub(r"<[^>]+>", "", str(s or "")))
    frappe.utils = frappe_utils
    sys.modules["frappe.utils"] = frappe_utils

    frappe_perms = sys.modules.get("frappe.permissions") or types.ModuleType("frappe.permissions")
    _ensure_attr(frappe_perms, "setup_custom_perms", lambda *a, **kw: None)
    frappe.permissions = frappe_perms
    sys.modules["frappe.permissions"] = frappe_perms

    frappe_defaults = sys.modules.get("frappe.defaults") or types.ModuleType("frappe.defaults")
    _ensure_attr(frappe_defaults, "get_user_default", lambda *a, **kw: None)
    frappe.defaults = frappe_defaults
    sys.modules["frappe.defaults"] = frappe_defaults

    if "frappe.core.doctype.access_log.access_log" not in sys.modules:
        fc = sys.modules.get("frappe.core") or types.ModuleType("frappe.core")
        fcdt = sys.modules.get("frappe.core.doctype") or types.ModuleType("frappe.core.doctype")
        falp = sys.modules.get("frappe.core.doctype.access_log") or types.ModuleType("frappe.core.doctype.access_log")
        falm = types.ModuleType("frappe.core.doctype.access_log.access_log")
        falm.make_access_log = lambda *a, **kw: None
        frappe.core = fc
        fc.doctype = fcdt
        fcdt.access_log = falp
        falp.access_log = falm
        sys.modules["frappe.core"] = fc
        sys.modules["frappe.core.doctype"] = fcdt
        sys.modules["frappe.core.doctype.access_log"] = falp
        sys.modules["frappe.core.doctype.access_log.access_log"] = falm

    if "ashan_cn_procurement" not in sys.modules or not hasattr(
        sys.modules["ashan_cn_procurement"], "services"
    ):
        _inner_pkg = importlib.import_module("ashan_cn_procurement.ashan_cn_procurement")
        _inner_pkg.ashan_cn_procurement = _inner_pkg
        sys.modules["ashan_cn_procurement"] = _inner_pkg

    if "erpnext.accounts.doctype.purchase_invoice.purchase_invoice" not in sys.modules:
        em = sys.modules.get("erpnext") or types.ModuleType("erpnext")
        ea = sys.modules.get("erpnext.accounts") or types.ModuleType("erpnext.accounts")
        eadt = sys.modules.get("erpnext.accounts.doctype") or types.ModuleType("erpnext.accounts.doctype")
        epip = sys.modules.get("erpnext.accounts.doctype.purchase_invoice") or types.ModuleType(
            "erpnext.accounts.doctype.purchase_invoice"
        )
        epim = types.ModuleType("erpnext.accounts.doctype.purchase_invoice.purchase_invoice")
        epim.PurchaseInvoice = type("PurchaseInvoice", (), {})
        sys.modules["erpnext"] = em
        sys.modules["erpnext.accounts"] = ea
        sys.modules["erpnext.accounts.doctype"] = eadt
        sys.modules["erpnext.accounts.doctype.purchase_invoice"] = epip
        sys.modules["erpnext.accounts.doctype.purchase_invoice.purchase_invoice"] = epim

from ashan_cn_procurement.services import authorization_service, procurement_picker_service


class TestGate2PermissionRegressions(unittest.TestCase):
    """Reproducible regressions uncovered during Gate 2 adversarial probing."""

    def test_get_payment_entry_sub_invoices_enforces_payment_entry_read_permission(self):
        restricted_pe = frappe._dict(
            doctype="Payment Entry",
            name="PE-SECRET-001",
            company="CompA",
            party="Secret Supplier",
            paid_amount=5000.0,
            posting_date="2026-12-29",
            custom_is_restricted_doc=1,
        )
        with (
            patch.object(procurement_picker_service.frappe, "session", frappe._dict(user="staff@example.invalid")),
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=True),
            patch.object(procurement_picker_service.frappe, "get_doc", return_value=restricted_pe),
            patch.object(procurement_picker_service, "assert_company_access", return_value=None),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=False),
            patch.object(procurement_picker_service.frappe.db, "sql", return_value=[]),
        ):
            with self.assertRaises(frappe.PermissionError):
                procurement_picker_service.get_payment_entry_sub_invoices("PE-SECRET-001")

    def test_get_all_payment_entry_references_filters_out_unpermitted_or_restricted_entries(self):
        with (
            patch.object(procurement_picker_service.frappe, "session", frappe._dict(user="accounts@example.invalid")),
            patch.object(procurement_picker_service, "_assert_stage_access", return_value=None),
            patch.object(procurement_picker_service, "_resolve_companies", return_value=["CompA"]),
            patch.object(procurement_picker_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(procurement_picker_service, "_meta_has", return_value=True),
            patch.object(
                procurement_picker_service.frappe.db,
                "sql",
                return_value=[
                    frappe._dict(
                        per_name="PER-1",
                        pe_name="PE-SECRET-001",
                        company="CompA",
                        supplier="Secret Supplier",
                        posting_date="2026-12-29",
                        paid_from="Bank",
                        reference_doctype="Purchase Invoice",
                        reference_name="PI-SECRET-001",
                        bill_no="INV-001",
                        total_amount=5000.0,
                        allocated_amount=5000.0,
                        outstanding_amount=0.0,
                        status="Submitted",
                        docstatus=1,
                        owner="boss@example.invalid",
                    )
                ],
            ),
            patch.object(
                procurement_picker_service,
                "filter_rows_by_doctype_permission",
                side_effect=lambda rows, dt, field: [],
            ),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=True),
        ):
            res = procurement_picker_service.get_all_payment_entry_references(company="CompA")
            self.assertEqual(res["rows"], [])

    def test_payment_entry_query_conditions_guard_restricted_rr_in_references_table(self):
        with (
            patch.object(authorization_service, "can_view_confidential_expenses", return_value=False),
            patch.object(authorization_service, "_has_column_safe", return_value=True),
            patch.object(authorization_service, "_table_exists_safe", return_value=True),
        ):
            sql_cond = authorization_service.restricted_doc_permission_query_conditions(
                user="accounts@example.invalid",
                doctype="Payment Entry",
            )
            self.assertIn("per.reference_doctype = 'Reimbursement Request'", sql_cond)

    def test_cross_domain_manager_role_does_not_bypass_other_doctype_if_owner(self):
        # Stock Manager manages Purchase Receipt, not Purchase Order or Purchase Invoice.
        role_map = {"Purchase User": ["Purchase Order", "Purchase Invoice"]}
        with (
            patch.object(authorization_service.frappe, "get_" + "roles", return_value=["Stock Manager", "Purchase User"]),
            patch.object(authorization_service, "_get_user_active_group_memberships", return_value=[]),
            patch.object(
                authorization_service,
                "_load_p2p_if_owner_map",
                side_effect=lambda k: role_map if k == authorization_service.P2P_ROLE_IF_OWNER_DEFAULT_KEY else {},
            ),
        ):
            self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Order", "wh.mgr@example.invalid"))
            self.assertTrue(authorization_service.is_p2p_owner_only("Purchase Invoice", "wh.mgr@example.invalid"))

    def test_monthly_duties_require_native_permissions_even_with_full_group_grant(self):
        """A page grant alone never confers a buying, billing or warehouse duty."""
        auth = authorization_service
        uid = "monthly@example.invalid"
        cases = [
            (["Purchase User"], None, (True, False, True, False)),
            (["Accounts User"], None, (True, False, False, True)),
            (["Stock Manager"], None, (True, True, False, False)),
            (["Payroll Operator"], None, (False, True, False, False)),
            (["Purchase User", "Accounts User"], None, (True, False, True, True)),
            (["Purchase Manager"], ("Purchase Receipt", "read"), (False, True, False, False)),
            (["Purchase User"], ("Purchase Order", "submit"), (True, False, False, False)),
            (["Accounts User"], ("Purchase Invoice", "submit"), (True, False, False, False)),
        ]
        for roles, missing, expected in cases:
            with (
                self.subTest(roles=roles, missing=missing),
                patch.object(auth, "_current_user", return_value=uid),
                patch.object(frappe, "get_roles", return_value=roles),
                patch.object(frappe, "has_permission", side_effect=lambda dt, op, **kw: (dt, op) != missing),
            ):
                flags = auth._monthly_page_flags(uid, {**auth._tier_int_to_flags(3), "if_owner": 1})
                with patch.object(auth, "get_user_page_flags", return_value=flags):
                    access = auth.monthly_purchase_access()
                self.assertEqual(tuple(access[k] for k in (
                    "can_read", "receipt_only", "can_create_receipt", "can_invoice"
                )), expected)
                self.assertEqual(access["owner_only"], expected[0])
                self.assertEqual(access["can_auto_invoice"], expected[2] and expected[3])
                self.assertFalse(flags["lock"] or flags["cancel"] or flags["delete"])

    def test_monthly_receiving_projection_omits_commercial_fields_and_unreadable_rows(self):
        """Only a receipt identity and its quantities can reach the warehouse screen."""
        from ashan_cn_procurement.services import monthly_settlement_service as monthly

        raw = [frappe._dict(pr_name=name, company="A", posting_date="2026-12-31", pri_name="L1",
                            item_code="I1", item_name="Item", qty=1.25, uom="Kg", warehouse="W1",
                            supplier="vendor", amount=12, billed_amt=5, item_count=1) for name in ("R1", "R2")]
        with patch.object(monthly, "monthly_receipt_names", return_value={"R1"}):
            detail = monthly._receiving_rows(raw, {"receipt_only": True}, detail=True)
            summary = monthly._receiving_rows(raw, {"receipt_only": True}, detail=False)
        self.assertEqual(detail["total_count"], 1)
        self.assertEqual(detail["rows"][0]["qty"], 1.25)
        self.assertEqual(set(summary["rows"][0]), {"pr_name", "company", "posting_date", "item_count"})
        self.assertEqual(set(detail["rows"][0]), {
            "pr_name", "company", "posting_date", "pri_name", "item_code", "item_name", "uom", "qty", "warehouse",
        })

    def test_monthly_name_lookup_restores_native_list_policy_on_failure(self):
        """Even a failed lookup must not change the next native receipt query."""
        auth = authorization_service
        with (patch.object(auth, "assert_page_access"), patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe, "get_list", side_effect=RuntimeError("read failed"))):
            with self.assertRaises(RuntimeError):
                auth.monthly_receipt_names(["R1"])
        self.assertIsNone(auth._receipt_name_lookup.get())

    def test_monthly_historical_invoice_and_mixed_settlement_sources(self):
        """A missing invoice tag does not remove the purchase source restriction."""
        auth = authorization_service
        with (patch.object(auth, "_monthly_duties", return_value=(True, False)),
              patch.object(auth, "_has_column_safe", return_value=True),
              patch.object(frappe.db, "exists", return_value=True)):
            for field in ("purchase_order", "purchase_receipt"):
                doc = frappe._dict(doctype="Purchase Invoice", custom_biz_mode="常规采购", items=[{field: "R1"}])
                self.assertFalse(auth.has_restricted_doc_permission(doc, "read", "buyer@example.invalid"))
                with self.assertRaises(frappe.PermissionError):
                    auth.inherit_restricted_doc_flag(doc)
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe, "get_list", return_value=["PI-1"])):
            auth.assert_invoice_sources_readable(["PI-1"])
            with self.assertRaises(frappe.PermissionError):
                auth.assert_invoice_sources_readable(["PI-1", "PI-2"])

    def test_settlement_from_invoices_checks_submit_before_creating_a_draft(self):
        """The combined create-and-submit action requires both grants."""
        with (patch.object(procurement_picker_service, "_assert_stage_access"),
              patch.object(frappe, "has_permission", side_effect=lambda dt, op, **kw: op != "submit"),
              patch.object(frappe, "get_all") as lookup):
            with self.assertRaises(frappe.PermissionError):
                procurement_picker_service.make_reimbursement_from_invoices("A", ["PI1"])
            lookup.assert_not_called()
            with self.assertRaises(frappe.PermissionError):
                authorization_service.inherit_restricted_doc_flag(frappe._dict(
                    doctype="Reimbursement Request", docstatus=1, invoice_items=[{"source_pi": "PI1"}]
                ))
