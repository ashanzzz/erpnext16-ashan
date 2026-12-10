# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""成品油发票行识别回归测试。

用例直接取真实税局成品油发票（中国石化天津石油分公司）的明细结构：
``*汽油*92号汽油 / 92# / 升 / 1000 / 7.00 / 7000.00 / 910.00``。
本文件不依赖 Frappe 运行时，可直接 ``python -m unittest`` 执行。
"""

import sys
import unittest
from pathlib import Path

# 允许脱离 bench 直接运行时定位到应用包（app 目录即包的父目录）
_APP_DIR = Path(__file__).resolve().parents[2]
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from ashan_cn_procurement.services.reimbursement_fuel_grade import (  # noqa: E402
    is_fuel_line,
    normalize_fuel_line,
    normalize_grade_key,
    resolve_fuel_grade,
)


class TestFuelLineRecognition(unittest.TestCase):
    def test_gasoline_92_line_from_real_invoice(self):
        line = normalize_fuel_line(
            item_name="*汽油*92号汽油",
            spec_model="92#",
            unit="升",
            quantity=1000,
            unit_price=7.00,
            amount=7000.00,
            tax_amount=910.00,
            line_total=7910.00,
        )
        self.assertIsNotNone(line)
        assert line is not None
        self.assertEqual(line["item_name"], "车用油-92#汽油")
        self.assertEqual(line["spec_model"], "92#")
        self.assertEqual(line["uom"], "升")
        self.assertAlmostEqual(line["quantity"], 1000.0, places=4)
        self.assertAlmostEqual(line["amount"], 7000.00, places=2)
        self.assertAlmostEqual(line["tax_amount"], 910.00, places=2)
        self.assertAlmostEqual(line["line_total"], 7910.00, places=2)

    def test_gasoline_95_line_keeps_invoice_unit_price(self):
        line = normalize_fuel_line(
            item_name="*汽油*95号汽油",
            spec_model="95#",
            unit="升",
            quantity=500,
            unit_price=7.16906,
            amount=3584.53,
            tax_amount=465.98,
            line_total=4050.51,
        )
        self.assertEqual(line["item_name"], "车用油-95#汽油")
        self.assertAlmostEqual(line["quantity"], 500.0, places=4)
        self.assertAlmostEqual(line["unit_price"], 7.16906, places=5)

    def test_diesel_zero_line_uses_existing_catalog_name(self):
        line = normalize_fuel_line(
            item_name="*柴油*0号柴油",
            spec_model="0#",
            unit="升",
            quantity=200,
            unit_price=6.80,
            amount=1360.00,
        )
        # 生产库现役物料名即 `车用油-0#柴油`，不得另创新名字
        self.assertEqual(line["item_name"], "车用油-0#柴油")
        self.assertEqual(line["spec_model"], "0#")
        self.assertAlmostEqual(line["quantity"], 200.0, places=4)

    def test_negative_diesel_grade_avoids_double_hyphen(self):
        line = normalize_fuel_line(
            item_name="*柴油*-10号柴油",
            spec_model="-10#",
            unit="升",
            quantity=60,
            unit_price=7.10,
            amount=426.00,
        )
        self.assertEqual(line["item_name"], "车用油-负10#柴油")
        self.assertEqual(line["spec_model"], "-10#")

    def test_fullwidth_digits_are_normalized(self):
        line = normalize_fuel_line(
            item_name="*汽油*９５号汽油",
            spec_model="９５＃",
            unit="升",
            quantity=40,
            unit_price=7.50,
            amount=300.00,
        )
        self.assertEqual(line["item_name"], "车用油-95#汽油")
        self.assertEqual(line["spec_model"], "95#")

    def test_liters_derived_when_unit_missing(self):
        line = normalize_fuel_line(
            item_name="*汽油*95号汽油",
            spec_model="95#",
            unit="",
            quantity=0,
            unit_price=8.00,
            amount=400.00,
        )
        self.assertAlmostEqual(line["quantity"], 50.0, places=4)
        self.assertAlmostEqual(line["unit_price"], 8.00, places=5)

    def test_diesel_without_grade_defaults_to_zero(self):
        self.assertEqual(resolve_fuel_grade("*柴油*车用柴油", ""), "0# 柴油")

    def test_kg_fuel_line_preserves_original_unit_and_quantity(self):
        line = normalize_fuel_line(
            item_name="*柴油*0号柴油",
            spec_model="0#",
            unit="公斤",
            quantity=150,
            unit_price=6.5,
            amount=975,
        )
        self.assertIsNotNone(line)
        assert line is not None
        self.assertEqual(line["uom"], "公斤")
        self.assertEqual(line["quantity"], 150.0)
        self.assertTrue(line["unit_mismatch"])
        self.assertEqual(line["item_name"], "车用油-0#柴油")

    def test_zero_liter_quantity_is_derived_from_amount_and_price(self):
        line = normalize_fuel_line(
            item_name="*汽油*98号汽油",
            spec_model="98#",
            unit="升",
            quantity=0,
            unit_price=8.5,
            amount=850,
            tax_amount=110.5,
        )
        self.assertEqual(line["quantity"], 100.0)
        self.assertEqual(line["unit_price"], 8.5)

    def test_zero_price_does_not_divide_by_zero(self):
        line = normalize_fuel_line(
            item_name="*汽油*92号汽油",
            spec_model="92#",
            unit="升",
            quantity=0,
            unit_price=0,
            amount=0,
        )
        self.assertEqual(line["quantity"], 0.0)
        self.assertEqual(line["unit_price"], 0.0)

    def test_non_fuel_line_returns_none(self):
        self.assertIsNone(
            normalize_fuel_line(
                item_name="*运输服务*运费",
                spec_model="",
                unit="次",
                quantity=1,
                unit_price=500,
                amount=500,
            )
        )

    def test_is_fuel_line_rejects_lubricants(self):
        # 机油、齿轮油是润滑油，不是成品油，不得按升归并到车用油
        self.assertFalse(is_fuel_line("柴油机油", "15W-40"))
        self.assertFalse(is_fuel_line("车辆齿轮油", ""))

    def test_unknown_gasoline_grade_keeps_invoice_name(self):
        line = normalize_fuel_line(
            item_name="*汽油*95号车用汽油(VIB)",
            spec_model="",
            unit="升",
            quantity=30,
            unit_price=7.6,
            amount=228.00,
        )
        # 规格列缺失时仍能从品名取到标号
        self.assertEqual(line["item_name"], "车用油-95#汽油")


class TestFuelGradeKeyNormalization(unittest.TestCase):
    """设置里录入的油号必须与发票解析出的油号落在同一个键上。"""

    def test_common_input_forms_collapse_to_same_key(self):
        for raw in ("92", "92#", "92号", "９２", "９２＃", " 92 号 "):
            self.assertEqual(normalize_grade_key(raw), "92", raw)

    def test_negative_diesel_forms_collapse(self):
        for raw in ("-10", "-10#", "负10号", "－１０＃", "负10"):
            self.assertEqual(normalize_grade_key(raw), "-10", raw)

    def test_empty_value_returns_empty(self):
        self.assertEqual(normalize_grade_key(None), "")
        self.assertEqual(normalize_grade_key("   "), "")

    def test_parsed_invoice_grade_matches_configured_grade(self):
        # 发票解析出的 fuel_grade 形如 "95#"；设置里可能录入 "95号"
        line = normalize_fuel_line(
            item_name="*乙醇汽油*爱跑95号车用乙醇汽油(E10)(ⅥB)",
            spec_model="95号",
            unit="升",
            quantity=37.21,
            unit_price=7.82,
            amount=291.09,
            tax_amount=37.84,
            line_total=328.93,
        )
        assert line is not None
        self.assertEqual(
            normalize_grade_key(line["fuel_grade"]),
            normalize_grade_key("95号"),
        )


class TestFuelRowImmutabilityRules(unittest.TestCase):
    """整行锁定的判定口径：单位非升必须拒绝、单价必须保持 6 位精度。"""

    def test_real_invoice_unit_price_keeps_six_decimals(self):
        line = normalize_fuel_line(
            item_name="*汽油*95号汽油",
            spec_model="95#",
            unit="升",
            quantity=500,
            unit_price=7.16906,
            amount=3584.53,
            tax_amount=465.99,
            line_total=4050.52,
        )
        assert line is not None
        # 前端展示 6 位、服务端比对 6 位，不能在链路上被截成 7.17
        self.assertEqual(round(line["unit_price"], 6), 7.16906)

    def test_non_liter_unit_is_flagged_not_converted(self):
        line = normalize_fuel_line(
            item_name="*柴油*0号柴油",
            spec_model="0#",
            unit="公斤",
            quantity=800,
            unit_price=7.2,
            amount=5760.0,
        )
        assert line is not None
        self.assertTrue(line["unit_mismatch"])
        self.assertEqual(line["uom"], "公斤")
        self.assertAlmostEqual(line["quantity"], 800.0, places=4)


if __name__ == "__main__":
    unittest.main()
