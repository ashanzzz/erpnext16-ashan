"""Tests for Issue #68: Reimbursement, Stock Entry, and Wire Transfer line remark lock & propagation."""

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


def _load_guard_with_stub():
    if "frappe" in sys.modules:
        import ashan_cn_procurement.services.line_remark_guard as guard_mod

        return guard_mod, sys.modules["frappe"], False

    frappe_mod = ModuleType("frappe")
    frappe_mod._ = lambda s: s

    def _throw(msg, title=None):
        raise _MockValidationError(msg)

    frappe_mod.throw = _throw
    frappe_mod.db = SimpleNamespace(exists=lambda *a, **kw: False, get_value=lambda *a, **kw: None)
    frappe_mod.get_all = lambda *a, **kw: []
    frappe_mod.get_meta = lambda dt: SimpleNamespace(has_field=lambda f: True)
    sys.modules["frappe"] = frappe_mod

    spec = importlib.util.spec_from_file_location(
        "test_downstream_line_remark_guard",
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


class TestDownstreamRemarkLock(unittest.TestCase):
    """Verify Issue #68 guarantees across RR, Stock Entry, and Wire Transfer."""

    def test_enforce_reimbursement_source_pi_remarks_blocks_tampering(self):
        guard, frappe_mod, is_stub = _load_guard_with_stub()
        if not is_stub:
            self.skipTest("Running inside Frappe environment")
        self.addCleanup(lambda: sys.modules.pop("frappe", None))

        store = {
            ("Purchase Invoice Item", "PII-1"): {
                "parent": "PINV-001",
                "custom_line_remark": "原始采购备注-A",
                "material_request": "",
                "material_request_item": "",
                "pr_detail": "",
                "po_detail": "",
            }
        }

        def fake_exists(dt, name=None):
            return (dt, name) in store

        def fake_get_value(dt, name, fields, as_dict=False):
            return store.get((dt, name))

        def fake_get_all(dt, filters=None, fields=None, order_by=None):
            if dt == "Purchase Invoice Item" and (filters or {}).get("parent") == "PINV-001":
                return [{"name": "PII-1", "item_name": "电机", "custom_line_remark": "原始采购备注-A"}]
            return []

        with patch.object(frappe_mod.db, "exists", fake_exists), patch.object(
            frappe_mod.db, "get_value", fake_get_value
        ), patch.object(frappe_mod, "get_all", fake_get_all):
            valid_rr = _FakeDoc(
                "Reimbursement Request",
                invoice_items=[
                    _FakeDoc(
                        "Reimbursement Invoice Item",
                        idx=1,
                        item_name="电机",
                        source_pi="PINV-001",
                        source_pi_item="PII-1",
                        custom_line_remark="原始采购备注-A",
                    ),
                    _FakeDoc(
                        "Reimbursement Invoice Item",
                        idx=2,
                        item_name="零星费用",
                        source_pi="",
                        source_pi_item="",
                        custom_line_remark="自由编辑报销备注",
                    ),
                ],
            )
            guard.ensure_line_remarks(valid_rr)

            tampered_rr = _FakeDoc(
                "Reimbursement Request",
                invoice_items=[
                    _FakeDoc(
                        "Reimbursement Invoice Item",
                        idx=1,
                        item_name="电机",
                        source_pi="PINV-001",
                        source_pi_item="PII-1",
                        custom_line_remark="篡改备注",
                    )
                ],
            )
            with self.assertRaises(_MockValidationError):
                guard.ensure_line_remarks(tampered_rr)

            # Stock Entry Detail sourced from MR must lock remark against Material Request Item
            store[("Material Request Item", "MRI-9")] = {
                "parent": "MR-0009",
                "custom_line_remark": "车间急用备注",
                "description": "规格X",
            }
            bad_se = _FakeDoc(
                "Stock Entry",
                remarks="出库",
                items=[
                    _FakeDoc(
                        "Stock Entry Detail",
                        idx=1,
                        item_code="ITEM-X",
                        material_request="MR-0009",
                        material_request_item="MRI-9",
                        custom_line_remark="篡改出库备注",
                    )
                ],
            )
            with self.assertRaises(_MockValidationError):
                guard.ensure_line_remarks(bad_se)

    def test_downstream_services_and_ui_lock_contracts(self):
        for rel in (
            "services/line_remark_guard.py",
            "services/reimbursement_picker_service.py",
            "services/procurement_picker_service.py",
            "services/wire_transfer_service.py",
            "ashan_cn_procurement/doctype/reimbursement_request/reimbursement_request.py",
            "patches/v2_5/ensure_stock_entry_line_remark_metadata.py",
            "setup.py",
        ):
            src = (PKG / rel).read_text(encoding="utf-8")
            ast.parse(src, filename=rel)

        hooks_src = (PKG / "hooks.py").read_text(encoding="utf-8")
        self.assertIn('"Stock Entry": {', hooks_src)
        self.assertIn("ashan_cn_procurement.services.line_remark_guard.ensure_line_remarks", hooks_src)

        setup_src = (PKG / "setup.py").read_text(encoding="utf-8")
        self.assertIn('"Stock Entry Detail":', setup_src)

        patches_txt = (PKG / "patches.txt").read_text(encoding="utf-8")
        self.assertIn("ensure_stock_entry_line_remark_metadata", patches_txt)

        reim_js = (PKG / "ashan_cn_procurement" / "page" / "reimbursement_picker" / "reimbursement_picker.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("isRemarkLocked", reim_js)
        self.assertIn("data-source-pi-item", reim_js)
        self.assertIn("source_pi_item:", reim_js)

        reim_svc = (PKG / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
        self.assertIn("locked_remark = mr_locked_remark or pi_line_remark", reim_svc)
        self.assertIn('"remark_locked": bool(', reim_svc)
        self.assertIn("enforce_reimbursement_source_pi_remarks(new_doc)", reim_svc)

        rr_src = (PKG / "ashan_cn_procurement" / "doctype" / "reimbursement_request" / "reimbursement_request.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("enforce_reimbursement_source_pi_remarks(self)", rr_src)

        proc_svc = (PKG / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        self.assertIn("pr_rows_by_code", proc_svc)
        self.assertIn("se_row[\"custom_line_remark\"] = line_remark", proc_svc)

        wire_svc = (PKG / "services" / "wire_transfer_service.py").read_text(encoding="utf-8")
        self.assertIn("_append_wire_stock_entry_items", wire_svc)
        self.assertIn('pr_row["custom_line_remark"] = line_remark', wire_svc)
