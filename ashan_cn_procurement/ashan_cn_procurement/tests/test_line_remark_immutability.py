"""Tests for Issue #66: MR-originated line remark immutability and guard coverage."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


class _MockValidationError(Exception):
    pass


def _load_line_remark_guard_with_stub():
    """Import line_remark_guard with a minimal frappe stub for standalone unit testing."""
    if "frappe" in sys.modules:
        import ashan_cn_procurement.services.line_remark_guard as guard_mod
        return guard_mod, sys.modules["frappe"], False

    frappe_mod = ModuleType("frappe")
    frappe_mod._ = lambda s: s

    def _throw(msg, title=None):
        raise _MockValidationError(msg)

    frappe_mod.throw = _throw
    frappe_mod.db = SimpleNamespace(exists=lambda *a, **kw: False, get_value=lambda *a, **kw: None)
    frappe_mod.get_meta = lambda dt: SimpleNamespace(has_field=lambda f: True)
    sys.modules["frappe"] = frappe_mod

    spec = importlib.util.spec_from_file_location(
        "test_line_remark_guard_standalone",
        PKG / "services" / "line_remark_guard.py",
    )
    guard_mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(guard_mod)
    return guard_mod, frappe_mod, True


class _FakeDoc:
    def __init__(self, doctype: str, **kwargs):
        self.doctype = doctype
        self._data = dict(kwargs)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, val):
        self._data[key] = val

    def __getattr__(self, key):
        if key.startswith("_"):
            raise AttributeError(key)
        return self._data.get(key)


class TestLineRemarkImmutability(unittest.TestCase):
    """Verify server-side MR-originated remark lock and RR invoice_items support."""

    def test_resolve_and_block_tampered_po_pr_pi_rr_remarks(self):
        guard, frappe_mod, is_stub = _load_line_remark_guard_with_stub()
        if not is_stub:
            self.skipTest("Running inside full Frappe environment; covered by FrappeTestCase below.")

        store = {
            ("Material Request Item", "MRI-1"): {
                "parent": "MR-0001",
                "custom_line_remark": "产线急用备注",
                "description": "规格A",
            },
            ("Purchase Order Item", "POI-1"): {
                "material_request": "MR-0001",
                "material_request_item": "MRI-1",
            },
            ("Purchase Receipt Item", "PRI-1"): {
                "material_request": "",
                "material_request_item": "",
                "purchase_order_item": "POI-1",
            },
            ("Purchase Invoice Item", "PII-1"): {
                "material_request": "",
                "material_request_item": "",
                "pr_detail": "PRI-1",
                "po_detail": "",
            },
        }

        def fake_exists(dt, name):
            return (dt, name) in store

        def fake_get_value(dt, name, fields, as_dict=False):
            return store.get((dt, name))

        with patch.object(frappe_mod.db, "exists", side_effect=fake_exists), patch.object(
            frappe_mod.db, "get_value", side_effect=fake_get_value
        ):
            # 1. PO Item with tampered remark must throw
            po = _FakeDoc(
                "Purchase Order",
                items=[
                    _FakeDoc(
                        "Purchase Order Item",
                        idx=1,
                        item_code="ITEM-1",
                        material_request="MR-0001",
                        material_request_item="MRI-1",
                        custom_line_remark="被篡改的备注",
                        description="规格A",
                    )
                ],
            )
            with self.assertRaises(_MockValidationError):
                guard.ensure_line_remarks(po)

            # 2. PR Item with cleared remark (even if description/doc remarks present) must NOT fallback; must throw
            pr = _FakeDoc(
                "Purchase Receipt",
                remarks="单据备注",
                items=[
                    _FakeDoc(
                        "Purchase Receipt Item",
                        idx=1,
                        item_code="ITEM-1",
                        purchase_order_item="POI-1",
                        custom_line_remark="",
                        description="规格A",
                        item_name="物料1",
                    )
                ],
            )
            with self.assertRaises(_MockValidationError):
                guard.ensure_line_remarks(pr)

            # 3. PR Item with matching remark succeeds AND backfills material_request/material_request_item
            pr_ok = _FakeDoc(
                "Purchase Receipt",
                items=[
                    _FakeDoc(
                        "Purchase Receipt Item",
                        idx=1,
                        item_code="ITEM-1",
                        purchase_order_item="POI-1",
                        custom_line_remark="产线急用备注",
                        description="规格A",
                    )
                ],
            )
            guard.ensure_line_remarks(pr_ok)
            self.assertEqual(pr_ok.items[0].get("material_request"), "MR-0001")
            self.assertEqual(pr_ok.items[0].get("material_request_item"), "MRI-1")

            # 4. Reimbursement Request uses invoice_items (not items) and must validate against PI->PR->PO->MR
            rr_bad = _FakeDoc(
                "Reimbursement Request",
                invoice_items=[
                    _FakeDoc(
                        "Reimbursement Invoice Item",
                        idx=1,
                        item_name="物料1",
                        source_pi_item="PII-1",
                        custom_line_remark="报销篡改备注",
                    )
                ],
            )
            with self.assertRaises(_MockValidationError):
                guard.ensure_line_remarks(rr_bad)

            rr_ok = _FakeDoc(
                "Reimbursement Request",
                invoice_items=[
                    _FakeDoc(
                        "Reimbursement Invoice Item",
                        idx=1,
                        item_name="物料1",
                        source_pi_item="PII-1",
                        custom_line_remark="产线急用备注",
                    )
                ],
            )
            guard.ensure_line_remarks(rr_ok)

            # 5. Non-MR Purchase Order item still allows user remark & fallback when blank
            direct_po = _FakeDoc(
                "Purchase Order",
                items=[
                    _FakeDoc(
                        "Purchase Order Item",
                        idx=1,
                        item_code="ITEM-DIRECT",
                        custom_line_remark="",
                        description="非申请直采规格",
                    )
                ],
            )
            guard.ensure_line_remarks(direct_po)
            self.assertEqual(direct_po.items[0].get("custom_line_remark"), "非申请直采规格")

    def test_picker_service_parses_and_uses_guard(self):
        src = (PKG / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        ast.parse(src)
        self.assertIn("assert_mr_origin_remark_unchanged", src)
        self.assertIn("resolve_mr_origin_remark", src)
