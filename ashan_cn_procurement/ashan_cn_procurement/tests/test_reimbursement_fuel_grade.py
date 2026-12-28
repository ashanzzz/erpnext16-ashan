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
    consolidate_fuel_invoice_items,
    consolidate_tax_invoice_items,
    is_fuel_line,
    normalize_fuel_line,
    parse_tax_rate_percent,
    resolve_fuel_grade,
    strip_tax_category_prefix,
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


class TestFuelInvoiceConsolidation(unittest.TestCase):
    def test_parse_tax_rate_percent(self):
        self.assertEqual(parse_tax_rate_percent("13%"), 13.0)
        self.assertEqual(parse_tax_rate_percent("免税"), 0.0)
        self.assertEqual(parse_tax_rate_percent("0%"), 0.0)
        self.assertIsNone(parse_tax_rate_percent(""))
        self.assertIsNone(parse_tax_rate_percent("invalid"))
        self.assertEqual(parse_tax_rate_percent("", fallback_rate=13), 13.0)

    def test_merge_same_grade_positive_rows_keeps_order_and_computes_weighted_rate(self):
        rows = [
            {
                "name": "r1",
                "item_name": "*汽油*95号车用汽油(VIB)",
                "spec_model": "95#",
                "unit": "升",
                "quantity": 100.0,
                "unit_price": 7.50,
                "amount": 750.00,
                "tax_amount": 97.50,
                "line_total": 847.50,
                "tax_rate_text": "13%",
            },
            {
                "name": "r2",
                "item_name": "*汽油*95号车用汽油(VIB)",
                "spec_model": "95#",
                "unit": "升",
                "quantity": 103.10,
                "unit_price": 7.40,
                "amount": 762.94,
                "tax_amount": 99.18,
                "line_total": 862.12,
                "tax_rate_text": "13%",
            },
            {
                "name": "r3",
                "item_name": "*汽油*92号车用汽油(VIB)",
                "spec_model": "92#",
                "unit": "升",
                "quantity": 50.0,
                "unit_price": 7.00,
                "amount": 350.00,
                "tax_amount": 45.50,
                "line_total": 395.50,
                "tax_rate_text": "13%",
            },
            {
                "name": "r4",
                "item_name": "*汽油*0号车用柴油(VI)",
                "spec_model": "0#",
                "unit": "升",
                "quantity": 80.0,
                "unit_price": 6.80,
                "amount": 544.00,
                "tax_amount": 70.72,
                "line_total": 614.72,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 3)

        g95 = consolidated[0]
        self.assertTrue(g95["is_fuel"])
        self.assertEqual(g95["source_count"], 2)
        self.assertFalse(g95["has_discount"])
        self.assertEqual(g95["source_keys"], ["r1", "r2"])
        self.assertEqual(g95["fuel_line"]["fuel_grade"], "95# 汽油")
        self.assertEqual(g95["fuel_line"]["quantity"], 203.1)
        self.assertEqual(g95["fuel_line"]["amount"], 1512.94)
        self.assertEqual(g95["fuel_line"]["tax_amount"], 196.68)
        self.assertEqual(g95["fuel_line"]["line_total"], 1709.62)
        self.assertEqual(g95["fuel_line"]["unit_price"], round(1512.94 / 203.1, 6))
        self.assertEqual(g95["fuel_line"]["tax_rate"], 13.0)

        self.assertEqual(consolidated[1]["fuel_line"]["fuel_grade"], "92# 汽油")
        self.assertEqual(consolidated[1]["fuel_line"]["unit_price"], 7.0)
        self.assertEqual(consolidated[2]["fuel_line"]["fuel_grade"], "0# 柴油")

    def test_merge_positive_diesel_with_negative_discount_row(self):
        rows = [
            {
                "name": "d1",
                "item_name": "*成品油*0号车用柴油",
                "spec_model": "0#",
                "unit": "升",
                "quantity": 164.88,
                "unit_price": 7.353954,
                "amount": 1212.52,
                "tax_amount": 157.63,
                "line_total": 1370.15,
                "tax_rate_text": "13%",
            },
            {
                "name": "d2",
                "item_name": "*成品油*0号车用柴油",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -57.74,
                "tax_amount": -7.51,
                "line_total": -65.25,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 1)
        item = consolidated[0]
        self.assertTrue(item["is_fuel"])
        self.assertTrue(item["has_discount"])
        self.assertEqual(item["source_count"], 2)
        fl = item["fuel_line"]
        self.assertFalse(fl["unit_mismatch"])
        self.assertEqual(fl["fuel_grade"], "0# 柴油")
        self.assertEqual(fl["quantity"], 164.88)
        self.assertEqual(fl["amount"], 1154.78)
        self.assertEqual(fl["tax_amount"], 150.12)
        self.assertEqual(fl["line_total"], 1304.90)
        self.assertEqual(fl["unit_price"], round(1154.78 / 164.88, 6))
        self.assertEqual(fl["tax_rate"], 13.0)

    def test_merge_multiple_diesel_rows_and_discount_row(self):
        rows = [
            {
                "name": "p1",
                "item_name": "*石油制品*0#车用柴油",
                "spec_model": "0#",
                "unit": "升",
                "quantity": 100.0,
                "unit_price": 7.20,
                "amount": 720.00,
                "tax_amount": 93.60,
                "line_total": 813.60,
                "tax_rate_text": "13%",
            },
            {
                "name": "p2",
                "item_name": "*石油制品*0#车用柴油",
                "spec_model": "0#",
                "unit": "升",
                "quantity": 50.0,
                "unit_price": 7.10,
                "amount": 355.00,
                "tax_amount": 46.15,
                "line_total": 401.15,
                "tax_rate_text": "13%",
            },
            {
                "name": "disc",
                "item_name": "*石油制品*0#车用柴油",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -25.00,
                "tax_amount": -3.25,
                "line_total": -28.25,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 1)
        fl = consolidated[0]["fuel_line"]
        self.assertEqual(consolidated[0]["source_count"], 3)
        self.assertTrue(consolidated[0]["has_discount"])
        self.assertEqual(fl["quantity"], 150.0)
        self.assertEqual(fl["amount"], 1050.00)
        self.assertEqual(fl["tax_amount"], 136.50)
        self.assertEqual(fl["line_total"], 1186.50)
        self.assertEqual(fl["unit_price"], 7.0)

    def test_merge_dual_fuel_and_discount_pairs_on_single_invoice(self):
        rows = [
            {
                "name": "a1",
                "item_name": "*汽油*92号汽油",
                "spec_model": "92#",
                "unit": "升",
                "quantity": 40.0,
                "unit_price": 7.50,
                "amount": 300.00,
                "tax_amount": 39.00,
                "line_total": 339.00,
                "tax_rate_text": "13%",
            },
            {
                "name": "a2",
                "item_name": "*汽油*92号汽油",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -12.00,
                "tax_amount": -1.56,
                "line_total": -13.56,
                "tax_rate_text": "13%",
            },
            {
                "name": "b1",
                "item_name": "*柴油*0号柴油",
                "spec_model": "0#",
                "unit": "升",
                "quantity": 60.0,
                "unit_price": 7.00,
                "amount": 420.00,
                "tax_amount": 54.60,
                "line_total": 474.60,
                "tax_rate_text": "13%",
            },
            {
                "name": "b2",
                "item_name": "*柴油*0号柴油",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -18.00,
                "tax_amount": -2.34,
                "line_total": -20.34,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 2)
        self.assertEqual(consolidated[0]["fuel_line"]["fuel_grade"], "92# 汽油")
        self.assertEqual(consolidated[0]["fuel_line"]["amount"], 288.00)
        self.assertEqual(consolidated[0]["fuel_line"]["unit_price"], 7.2)
        self.assertEqual(consolidated[1]["fuel_line"]["fuel_grade"], "0# 柴油")
        self.assertEqual(consolidated[1]["fuel_line"]["amount"], 402.00)
        self.assertEqual(consolidated[1]["fuel_line"]["unit_price"], 6.7)

    def test_infer_grade_on_gradeless_discount_row_and_preserve_non_fuel(self):
        rows = [
            {
                "name": "nonfuel",
                "item_name": "*非油品*玻璃水",
                "spec_model": "2L",
                "unit": "瓶",
                "quantity": 2.0,
                "unit_price": 15.00,
                "amount": 30.00,
                "tax_amount": 3.90,
                "line_total": 33.90,
                "tax_rate_text": "13%",
            },
            {
                "name": "gas",
                "item_name": "*汽油*92号车用汽油",
                "spec_model": "",
                "unit": "升",
                "quantity": 50.0,
                "unit_price": 7.20,
                "amount": 360.00,
                "tax_amount": 46.80,
                "line_total": 406.80,
                "tax_rate_text": "13%",
            },
            {
                "name": "gas_disc",
                "item_name": "*汽油*车用汽油",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -20.00,
                "tax_amount": -2.60,
                "line_total": -22.60,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 2)
        self.assertFalse(consolidated[0]["is_fuel"])
        self.assertEqual(consolidated[0]["source_key"], "nonfuel")
        self.assertTrue(consolidated[1]["is_fuel"])
        self.assertTrue(consolidated[1]["has_discount"])
        self.assertEqual(consolidated[1]["fuel_line"]["fuel_grade"], "92# 汽油")
        self.assertEqual(consolidated[1]["fuel_line"]["amount"], 340.00)
        self.assertEqual(consolidated[1]["fuel_line"]["unit_price"], 6.8)


    def test_e10_ethanol_prefix_and_discount_pairs_consolidate_cleanly(self):
        rows = [
            {
                "name": "e1",
                "item_name": "*乙醇汽油*E10 92#车用乙醇汽油",
                "spec_model": "国ⅥB",
                "unit": "升",
                "quantity": 36.28,
                "unit_price": 7.317715702,
                "amount": 265.49,
                "tax_amount": 34.51,
                "line_total": 300.00,
                "tax_rate_text": "13%",
            },
            {
                "name": "e2",
                "item_name": "*乙醇汽油*E10 92#车用乙醇汽油",
                "spec_model": None,
                "unit": None,
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -12.65,
                "tax_amount": -1.64,
                "line_total": -14.29,
                "tax_rate_text": "13%",
            },
            {
                "name": "e3",
                "item_name": "*柴油*车用柴油",
                "spec_model": "国Ⅵ",
                "unit": "升",
                "quantity": 144.55,
                "unit_price": 6.73435716,
                "amount": 973.45,
                "tax_amount": 126.55,
                "line_total": 1100.00,
                "tax_rate_text": "13%",
            },
            {
                "name": "e4",
                "item_name": "*柴油*车用柴油",
                "spec_model": None,
                "unit": None,
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -46.35,
                "tax_amount": -6.03,
                "line_total": -52.38,
                "tax_rate_text": "13%",
            },
        ]
        consolidated = consolidate_fuel_invoice_items(rows)
        self.assertEqual(len(consolidated), 2)
        self.assertEqual(consolidated[0]["fuel_line"]["fuel_grade"], "92# 汽油")
        self.assertEqual(consolidated[0]["fuel_line"]["quantity"], 36.28)
        self.assertEqual(consolidated[0]["fuel_line"]["amount"], 252.84)
        self.assertEqual(consolidated[0]["fuel_line"]["unit_price"], round(252.84 / 36.28, 6))
        self.assertEqual(consolidated[1]["fuel_line"]["fuel_grade"], "0# 柴油")
        self.assertEqual(consolidated[1]["fuel_line"]["quantity"], 144.55)
        self.assertEqual(consolidated[1]["fuel_line"]["amount"], 927.10)
        self.assertEqual(consolidated[1]["fuel_line"]["unit_price"], round(927.10 / 144.55, 6))
        self.assertEqual(resolve_fuel_grade("*乙醇汽油*92车用乙醇汽油E10ⅥB", ""), "92# 汽油")


class TestTaxInvoiceDiscountConsolidation(unittest.TestCase):
    def test_shanghai_tangshi_full_offset_gift_line_26312000007663649236(self):
        """Real invoice 26312000007663649236: 174kg paid + 176kg 100%-offset free gift = ¥21,750.00."""
        rows = [
            {
                "source_key": "row1",
                "item_name": "*其他化学制品*浸渗剂（含固化剂）95-2000RS",
                "spec_model": "",
                "unit": "公斤",
                "quantity": 174.0,
                "unit_price": 110.619469027,
                "amount": 19247.79,
                "tax_rate_text": "13%",
                "tax_amount": 2502.21,
                "line_total": 21750.00,
            },
            {
                "source_key": "row2",
                "item_name": "*其他化学制品*浸渗剂95-1000AC",
                "spec_model": "16公斤/桶",
                "unit": "公斤",
                "quantity": 176.0,
                "unit_price": 168.0,
                "amount": 29568.00,
                "tax_rate_text": "13%",
                "tax_amount": 3843.84,
                "line_total": 33411.84,
            },
            {
                "source_key": "row3",
                "item_name": "*其他化学制品*浸渗剂95-1000AC",
                "spec_model": "",
                "unit": "",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -29568.00,
                "tax_rate_text": "13%",
                "tax_amount": -3843.84,
                "line_total": -33411.84,
            },
        ]
        entries = consolidate_tax_invoice_items(rows, invoice_payable_total=21750.00)
        self.assertEqual(len(entries), 2)

        paid, gift = entries
        self.assertEqual(paid["display_name"], "浸渗剂（含固化剂）95-2000RS")
        self.assertFalse(paid["is_free_item"])
        self.assertFalse(paid["has_discount"])
        self.assertEqual(paid["quantity"], 174.0)
        self.assertEqual(paid["amount"], 19247.79)
        self.assertEqual(paid["tax_amount"], 2502.21)
        self.assertEqual(paid["line_total"], 21750.00)

        self.assertEqual(gift["display_name"], "浸渗剂95-1000AC")
        self.assertTrue(gift["is_free_item"])
        self.assertTrue(gift["has_discount"])
        self.assertEqual(gift["quantity"], 176.0)
        self.assertEqual(gift["unit_price"], 0.0)
        self.assertEqual(gift["amount"], 0.0)
        self.assertEqual(gift["tax_rate"], 0.0)
        self.assertEqual(gift["tax_amount"], 0.0)
        self.assertEqual(gift["line_total"], 0.0)
        self.assertEqual(gift["remark_hint"], "随单赠品（全额折让）")
        self.assertEqual(gift["source_key"], "row2+row3")

    def test_nearest_preceding_match_and_partial_discount_precision(self):
        """When the same item appears twice, negative discount targets nearest preceding match."""
        rows = [
            {
                "source_key": "r1",
                "item_name": "*纸制品*A4打印纸",
                "unit": "箱",
                "quantity": 2.0,
                "unit_price": 100.0,
                "amount": 200.00,
                "tax_rate": 13.0,
                "tax_amount": 26.00,
                "line_total": 226.00,
            },
            {
                "source_key": "r2",
                "item_name": "*纸制品*A4打印纸",
                "unit": "箱",
                "quantity": 10.0,
                "unit_price": 100.0,
                "amount": 1000.00,
                "tax_rate": 13.0,
                "tax_amount": 130.00,
                "line_total": 1130.00,
            },
            {
                "source_key": "r3",
                "item_name": "*纸制品*A4打印纸",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -50.00,
                "tax_rate": 13.0,
                "tax_amount": -6.50,
                "line_total": -56.50,
            },
        ]
        entries = consolidate_tax_invoice_items(rows, invoice_payable_total=1299.50)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["amount"], 200.00)
        self.assertEqual(entries[1]["amount"], 950.00)
        self.assertEqual(entries[1]["tax_amount"], 123.50)
        self.assertEqual(entries[1]["line_total"], 1073.50)
        self.assertEqual(entries[1]["unit_price"], 95.0)
        self.assertTrue(entries[1]["has_discount"])
        self.assertFalse(entries[1]["is_prorated_discount"])

    def test_cross_item_prorated_discount_conserves_every_cent(self):
        """Cross-item order coupon prorates by same-tax-rate line_total with zero penny drift."""
        rows = [
            {
                "source_key": "p1",
                "item_name": "*办公用品*文件夹",
                "quantity": 3.0,
                "unit_price": 10.0,
                "amount": 30.00,
                "tax_rate": 13.0,
                "tax_amount": 3.90,
                "line_total": 33.90,
            },
            {
                "source_key": "p2",
                "item_name": "*办公用品*订书机",
                "quantity": 1.0,
                "unit_price": 70.0,
                "amount": 70.00,
                "tax_rate": 13.0,
                "tax_amount": 9.10,
                "line_total": 79.10,
            },
            {
                "source_key": "d1",
                "item_name": "*平台优惠*满减折扣",
                "quantity": 0.0,
                "unit_price": 0.0,
                "amount": -10.01,
                "tax_rate": 13.0,
                "tax_amount": -1.30,
                "line_total": -11.31,
            },
        ]
        entries = consolidate_tax_invoice_items(rows, invoice_payable_total=101.69)
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(e["is_prorated_discount"] for e in entries))
        self.assertEqual(round(sum(e["amount"] for e in entries), 2), 89.99)
        self.assertEqual(round(sum(e["tax_amount"] for e in entries), 2), 11.70)
        self.assertEqual(round(sum(e["line_total"] for e in entries), 2), 101.69)

    def test_red_invoice_not_treated_as_discount(self):
        rows = [
            {
                "source_key": "neg",
                "item_name": "*其他化学制品*浸渗剂",
                "quantity": -10.0,
                "unit_price": 100.0,
                "amount": -1000.0,
                "tax_rate": 13.0,
                "tax_amount": -130.0,
                "line_total": -1130.0,
            }
        ]
        entries = consolidate_tax_invoice_items(rows, invoice_payable_total=-1130.0)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["amount"], -1000.0)
        self.assertFalse(entries[0]["is_free_item"])
        self.assertEqual(strip_tax_category_prefix("*非金属矿物制品*石英砂"), "石英砂")


if __name__ == "__main__":
    unittest.main()
