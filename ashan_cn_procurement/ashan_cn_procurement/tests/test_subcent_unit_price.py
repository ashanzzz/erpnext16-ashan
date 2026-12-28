# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Regression tests for sub-cent unit price precision (< ¥0.01) across UI, services, and contracts."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
import types
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]


def _flt(val, precision=None) -> float:
    num = float(val or 0.0)
    if precision is not None:
        return round(num, int(precision))
    return num


def _load_derive_rate_fn():
    """Extract and execute _derive_authoritative_rate without requiring live Frappe runtime."""
    src = (APP_ROOT / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn_node = next(
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_derive_authoritative_rate"
    )
    mod = types.ModuleType("subcent_rate_helper")
    mod.flt = _flt
    code = compile(ast.Module(body=[fn_node], type_ignores=[]), "reimbursement_picker_service.py", "exec")
    exec(code, mod.__dict__)
    return mod._derive_authoritative_rate


class TestSubCentUnitPricePrecision(unittest.TestCase):
    def test_derive_authoritative_rate_preserves_9_decimals(self):
        derive_rate = _load_derive_rate_fn()
        # Real XML Tax Invoice 26122000001559564866 lines
        self.assertAlmostEqual(derive_rate(0.002095434, 32609.0, 68.33), 0.002095434, places=9)
        self.assertAlmostEqual(derive_rate(0.006599098, 32609.0, 215.19), 0.006599098, places=9)
        self.assertAlmostEqual(derive_rate(0.020223865, 32609.0, 659.48), 0.020223865, places=9)

    def test_derive_authoritative_rate_heals_truncated_draft_and_pi_rates(self):
        derive_rate = _load_derive_rate_fn()
        # BX-2026-00108 saved stale rates (0.0, 0.01, 0.02) and PI rounded 4-dec (0.0021 -> 68.48 != 68.33)
        self.assertAlmostEqual(derive_rate(0.0, 32609.0, 68.33), 0.002095434, places=9)
        self.assertAlmostEqual(derive_rate(0.01, 32609.0, 215.19), 0.006599098, places=9)
        self.assertAlmostEqual(derive_rate(0.02, 32609.0, 659.48), 0.020223865, places=9)
        self.assertAlmostEqual(derive_rate(0.0021, 32609.0, 68.33), 0.002095434, places=9)
        # Tax Invoice 26122000001178222176 row 19 (unit_price=0.0, qty=1256.637168142, amount=5.31)
        self.assertAlmostEqual(derive_rate(0.0, 1256.637168142, 5.31), 0.004225563, places=9)

    def test_reimbursement_picker_js_supports_subcent_rates(self):
        js_text = (APP_ROOT / "ashan_cn_procurement" / "page" / "reimbursement_picker" / "reimbursement_picker.js").read_text(encoding="utf-8")
        self.assertNotIn('min="0.01"', js_text)
        self.assertRegex(js_text, r'min="0"\s+class="reim-cell-input number[^"]*modal-row-rate')
        self.assertNotIn('flt(initItem.rate).toFixed(2)', js_text)
        self.assertNotIn('$row.find(".modal-row-rate").val(rate ? rate.toFixed(2) : "")', js_text)
        self.assertIn("format_rate_value", js_text)
        self.assertIn("format_rate_display", js_text)
        self.assertIn("flt(amount / qty, 9)", js_text)

    def test_ashan_ui_kit_exposes_format_rate_helpers(self):
        kit_text = (APP_ROOT / "public" / "js" / "ashan_ui_kit.js").read_text(encoding="utf-8")
        self.assertIn("formatRateValue: function", kit_text)
        self.assertIn("formatRate: function", kit_text)
        self.assertIn("AshanUI.formatRate(it.unit_price)", kit_text)
        self.assertIn("AshanUI.formatRate(it.rate)", kit_text)

    def test_backend_services_do_not_round_or_drop_subcent_rates(self):
        reim_svc = (APP_ROOT / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
        proc_svc = (APP_ROOT / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        base_reim = (APP_ROOT / "reimbursement" / "service.py").read_text(encoding="utf-8")
        setup_py = (APP_ROOT / "setup.py").read_text(encoding="utf-8")

        self.assertIn("_apply_subcent_rate_precision", reim_svc)
        self.assertNotIn('"rate": flt(it.rate, 2)', reim_svc)
        self.assertNotIn('"rate": flt(rate, 4)', reim_svc)

        self.assertIn("_apply_subcent_rate_precision", proc_svc)
        self.assertNotIn('if rate <= 0.0001 or item_data.get("is_free_item"):', proc_svc)
        self.assertNotIn('"rate": flt(r.rate, 2)', proc_svc)
        self.assertNotIn('"rate": flt(item.rate, 2)', proc_svc)

        self.assertIn('flt(amount / item.qty, 9)', base_reim)
        self.assertIn("setup_rate_precision_property_setters", setup_py)


if __name__ == "__main__":
    unittest.main()
