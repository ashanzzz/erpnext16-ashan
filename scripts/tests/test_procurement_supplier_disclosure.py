"""Regression contract for preserving full supplier names in compact picker tables."""

from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "public" / "js" / "procurement_workbench.js"


class TestProcurementSupplierDisclosure(unittest.TestCase):
    def test_all_supplier_table_branches_include_an_escaped_full_value_title(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("const render_supplier_cell = (value, emphasize = false) => {", source)
        helper = source.split("const render_supplier_cell =", 1)[1].split("const build_row_html =", 1)[0]
        self.assertIn("frappe.utils.escape_html(supplier)", helper)
        self.assertIn('title="${safeSupplier}"', helper)
        self.assertEqual(source.count("${render_supplier_cell(r.supplier, true)}"), 13)
        self.assertEqual(source.count("${render_supplier_cell(r.supplier)}"), 6)
        self.assertIn('class="picker-col-supplier" title="${frappe.utils.escape_html(r.supplier || "-")}"', source)
        self.assertNotIn('<td class="picker-col-supplier"><strong>${frappe.utils.escape_html(r.supplier || "-")}</strong></td>', source)
        self.assertNotIn('<td class="picker-col-supplier">${frappe.utils.escape_html(r.supplier || "-")}</td>', source)


if __name__ == "__main__":
    unittest.main()
