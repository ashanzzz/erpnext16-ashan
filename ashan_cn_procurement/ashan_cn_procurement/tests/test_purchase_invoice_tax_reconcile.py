# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Regression tests for Purchase Invoice edit/create tax separation and ledger normalization."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]


class TestPurchaseInvoiceTaxReconcileContract(unittest.TestCase):
    """Static and Node-evaluated contract checks runnable without a Frappe DB."""

    def test_no_falsy_zero_tax_rate_fallback_in_picker_and_siblings(self):
        py_files = [
            APP_ROOT / "services" / "procurement_picker_service.py",
            APP_ROOT / "services" / "monthly_settlement_service.py",
            APP_ROOT / "services" / "wire_transfer_service.py",
        ]
        bad_py: list[str] = []
        pattern = re.compile(r'flt\([^)]*tax_rate[^)]*\bor\s+13')
        for path in py_files:
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    bad_py.append(f"{path.name}:{lineno}: {line.strip()}")
        self.assertEqual(bad_py, [], f"Falsy-zero tax_rate fallback found: {bad_py}")

        wb_js = (APP_ROOT / "public" / "js" / "procurement_workbench.js").read_text(encoding="utf-8")
        self.assertNotRegex(
            wb_js,
            re.compile(r"flt\([^)]*\.tax_rate\)\s*\|\|\s*13"),
            "Found falsy-zero flt(it.tax_rate) || 13 in procurement_workbench.js",
        )

    def test_edit_pi_dialog_exposes_13cols_tax_controls_and_remark_lock(self):
        wb_js = (APP_ROOT / "public" / "js" / "procurement_workbench.js").read_text(encoding="utf-8")
        start = wb_js.index("open_edit_pi_dialog(doc, parent_dialog)")
        end = wb_js.index("async open_create_po_from_mr_dialog(", start)
        block = wb_js[start:end]

        for required in (
            "picker-table-13cols",
            "picker-modal-table-toolbar",
            "modal-input-pi-tax-rate",
            "modal-input-pi-tax-amount",
            "modal-input-pi-total-amount",
            "btn-edit-pi-gross-to-net",
            "field-pi-invoice-type",
            "modal-sum-pi-tax",
            "modal-sum-pi-total",
            "showRecalc: true",
            "reconcile_rows_with_tax_invoice",
        ):
            self.assertIn(required, block, f"open_edit_pi_dialog missing {required}")

        self.assertNotIn("edit_tax_ratio", block)
        self.assertNotIn("description: r.description", wb_js)

    def test_picker_service_updates_pi_taxes_and_exposes_doc_tax_totals(self):
        src = (APP_ROOT / "services" / "procurement_picker_service.py").read_text(encoding="utf-8")
        self.assertIn("def _resolve_tax_fields(", src)
        self.assertIn('pi.set("taxes", [])', src)
        for key in ('"bill_date":', '"posting_date":', '"total":', '"total_taxes_and_charges":'):
            self.assertIn(key, src)

    def test_workbench_js_reconcile_rows_with_tax_invoice_math(self):
        wb_js = (APP_ROOT / "public" / "js" / "procurement_workbench.js").read_text(encoding="utf-8")
        start = wb_js.index("    resolve_tax_rate_pct(raw_rate")
        end = wb_js.index("    open_edit_pi_dialog(", start)
        methods_src = wb_js[start:end]

        script = f"""
const flt = (v, precision) => {{
    const num = Number(v);
    const n = Number.isFinite(num) ? num : 0;
    if (typeof precision === 'number') {{
        const f = Math.pow(10, precision);
        return Math.round((n + Number.EPSILON) * f) / f;
    }}
    return n;
}};
class Helper {{
{methods_src}
}}
const h = new Helper();
const tiPicker = {{
    computeTaxRate: (ti) => {{
        const wo = flt(ti.amount_without_tax);
        const tx = flt(ti.tax_amount);
        return wo > 0 ? flt(Math.round((tx / wo) * 100), 2) : 0;
    }},
}};

// Case 1: FP-00217 exact tax-inclusive -> net + tax = 4620.00
const fpRows = [
    {{ qty: 500, rate: 6.6, amount: 3300, tax_rate: 13, tax_amount: 429, total_amount: 3729 }},
    {{ qty: 100, rate: 6.6, amount: 660, tax_rate: 13, tax_amount: 85.8, total_amount: 745.8 }},
    {{ qty: 100, rate: 6.6, amount: 660, tax_rate: 13, tax_amount: 85.8, total_amount: 745.8 }},
];
h.reconcile_rows_with_tax_invoice(
    fpRows,
    {{ amount_without_tax: 4088.49, tax_amount: 531.51, payable_total: 4620.00 }},
    tiPicker,
    {{ mode: 'tax_invoice' }}
);

// Case 2: 1-cent tail-diff absorption against Tax Invoice
const oddRows = JSON.parse(JSON.stringify(fpRows));
h.reconcile_rows_with_tax_invoice(
    oddRows,
    {{ amount_without_tax: 4088.48, tax_amount: 531.52, payable_total: 4620.00 }},
    tiPicker,
    {{ mode: 'tax_invoice' }}
);

// Case 3: 0% exempt Tax Invoice preserves 0% tax
const zeroRows = [{{ qty: 10, rate: 100, amount: 1000, tax_rate: 0, tax_amount: 0, total_amount: 1000 }}];
h.reconcile_rows_with_tax_invoice(
    zeroRows,
    {{ amount_without_tax: 1000, tax_amount: 0, payable_total: 1000 }},
    tiPicker,
    {{ mode: 'tax_invoice' }}
);

// Case 4: Manual gross_to_net without Tax Invoice
const manualRows = [
    {{ qty: 500, rate: 6.6, amount: 3300, tax_rate: 13, tax_amount: 429, total_amount: 3729 }},
    {{ qty: 100, rate: 6.6, amount: 660, tax_rate: 13, tax_amount: 85.8, total_amount: 745.8 }},
    {{ qty: 100, rate: 6.6, amount: 660, tax_rate: 13, tax_amount: 85.8, total_amount: 745.8 }},
];
h.reconcile_rows_with_tax_invoice(manualRows, null, tiPicker, {{ mode: 'gross_to_net', defaultTaxRate: 13 }});

console.log(JSON.stringify({{ fpRows, oddRows, zeroRows, manualRows }}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        data = json.loads(proc.stdout)

        fp_wo = round(sum(r["amount"] for r in data["fpRows"]), 2)
        fp_tx = round(sum(r["tax_amount"] for r in data["fpRows"]), 2)
        fp_tot = round(sum(r["total_amount"] for r in data["fpRows"]), 2)
        self.assertEqual((fp_wo, fp_tx, fp_tot), (4088.49, 531.51, 4620.00))

        odd_wo = round(sum(r["amount"] for r in data["oddRows"]), 2)
        odd_tx = round(sum(r["tax_amount"] for r in data["oddRows"]), 2)
        odd_tot = round(sum(r["total_amount"] for r in data["oddRows"]), 2)
        self.assertEqual((odd_wo, odd_tx, odd_tot), (4088.48, 531.52, 4620.00))

        self.assertEqual(data["zeroRows"][0]["tax_rate"], 0)
        self.assertEqual(data["zeroRows"][0]["tax_amount"], 0)
        self.assertEqual(data["zeroRows"][0]["total_amount"], 1000)

        man_wo = round(sum(r["amount"] for r in data["manualRows"]), 2)
        man_tx = round(sum(r["tax_amount"] for r in data["manualRows"]), 2)
        man_tot = round(sum(r["total_amount"] for r in data["manualRows"]), 2)
        self.assertEqual((man_wo, man_tx, man_tot), (4088.49, 531.51, 4620.00))


def _frappe_connected() -> bool:
    try:
        import frappe  # type: ignore

        return bool(getattr(frappe, "db", None))
    except Exception:
        return False


class TestPurchaseInvoiceTaxReconcileDB(unittest.TestCase):
    """End-to-end DB transaction rollback tests run inside Frappe container."""

    @unittest.skipUnless(_frappe_connected(), "Requires live Frappe DB session")
    def test_tax_inclusive_pr_pi_reconciliation_and_line_tax_normalize(self):
        import frappe  # type: ignore
        from frappe.utils import flt  # type: ignore

        from ashan_cn_procurement.services import line_tax_normalize, procurement_picker_service

        frappe.db.savepoint("test_pi_tax_reconcile")
        orig_commit = frappe.db.commit
        orig_user = frappe.session.user
        frappe.db.commit = lambda: None
        frappe.set_user("Administrator")
        try:
            pr_name = "RK-00042"
            pi_name = "FP-00217"
            if not frappe.db.exists("Purchase Invoice", pi_name) or not frappe.db.exists("Purchase Receipt", pr_name):
                self.skipTest("Fixture docs RK-00042 / FP-00217 not present in this site")

            pi_doc = frappe.get_doc("Purchase Invoice", pi_name)
            reconciled_items = []
            for row in pi_doc.items:
                gross = flt(flt(row.qty) * 6.6, 2)
                net = flt(gross / 1.13, 2)
                tax = flt(gross - net, 2)
                reconciled_items.append(
                    {
                        "name": row.name,
                        "item_code": row.item_code,
                        "item_name": row.item_name,
                        "spec": row.get("custom_spec_model") or "",
                        "uom": row.uom,
                        "warehouse": row.warehouse,
                        "qty": flt(row.qty, 4),
                        "rate": flt(net / flt(row.qty), 9),
                        "amount": net,
                        "tax_rate": 13.0,
                        "tax_amount": tax,
                        "total_amount": gross,
                        "remarks": row.get("custom_line_remark") or "",
                    }
                )

            res = procurement_picker_service.update_quick_purchase_invoice(
                name=pi_name,
                bill_no=pi_doc.bill_no,
                bill_date=str(pi_doc.bill_date or "") or None,
                posting_date=str(pi_doc.posting_date),
                invoice_type=pi_doc.custom_invoice_type or "专用发票",
                remarks=pi_doc.remarks or "",
                items=reconciled_items,
            )
            self.assertTrue(res.get("success"))

            updated = frappe.get_doc("Purchase Invoice", pi_name)
            self.assertEqual(updated.docstatus, 1)
            self.assertAlmostEqual(flt(updated.total), 4088.49, places=2)
            self.assertAlmostEqual(flt(updated.total_taxes_and_charges), 531.51, places=2)
            self.assertAlmostEqual(flt(updated.grand_total), 4620.00, places=2)
            self.assertEqual(len(updated.taxes), 1)
            self.assertAlmostEqual(flt(updated.taxes[0].tax_amount), 531.51, places=2)
            self.assertAlmostEqual(sum(flt(r.custom_gross_amount) for r in updated.items), 4620.00, places=2)

            pr_state = frappe.db.get_value("Purchase Receipt", pr_name, ["per_billed", "status"], as_dict=True)
            self.assertAlmostEqual(flt(pr_state.per_billed), 100.0, places=2)
            self.assertEqual(pr_state.status, "Completed")

            # Verify ledger normalization on reconciled tax-excluded PI never strips tax from custom_gross_amount
            clean_norm = line_tax_normalize._apply_to_purchase_invoice(pi_name, dry_run=False)
            self.assertEqual(clean_norm.get("status"), "无需变更")
            self.assertEqual(clean_norm.get("rows"), 0)

            # Switching to 0% (maintaining gross unit price matching RK-00042) must preserve 0% and clear stale VAT rows
            zero_items = []
            for row in updated.items:
                gross = flt(flt(row.qty) * 6.6, 2)
                zero_items.append(
                    {
                        "name": row.name,
                        "item_code": row.item_code,
                        "qty": flt(row.qty, 4),
                        "rate": 6.6,
                        "amount": gross,
                        "tax_rate": 0.0,
                        "tax_amount": 0.0,
                        "total_amount": gross,
                        "remarks": row.get("custom_line_remark") or "",
                    }
                )
            procurement_picker_service.update_quick_purchase_invoice(
                name=pi_name,
                bill_no=pi_doc.bill_no,
                posting_date=str(pi_doc.posting_date),
                invoice_type="普通发票",
                items=zero_items,
            )
            zero_pi = frappe.get_doc("Purchase Invoice", pi_name)
            self.assertAlmostEqual(flt(zero_pi.total_taxes_and_charges), 0.0, places=2)
            self.assertEqual(len(zero_pi.taxes), 0)
            self.assertAlmostEqual(flt(zero_pi.grand_total), 4620.00, places=2)
            self.assertTrue(all(flt(r.custom_tax_rate) == 0.0 for r in zero_pi.items))

            # Reset to outer savepoint cleanly and test negative check on unauthorized rate change
            frappe.db.rollback(save_point="test_pi_tax_reconcile")
            frappe.db.savepoint("test_pi_tax_reconcile")
            frappe.db.savepoint("test_neg_rate")
            bad_items = [dict(reconciled_items[0], rate=7.079646018, amount=3539.82, tax_amount=460.18, total_amount=4000.00)] + reconciled_items[1:]
            with self.assertRaises(Exception):
                procurement_picker_service.update_quick_purchase_invoice(
                    name=pi_name,
                    bill_no=pi_doc.bill_no,
                    posting_date=str(pi_doc.posting_date),
                    invoice_type="专用发票",
                    items=bad_items,
                )
            frappe.db.rollback(save_point="test_neg_rate")

            # Test line_tax_normalize safeguard on mismatched FP-00217 state
            norm_res = line_tax_normalize._apply_to_purchase_invoice(pi_name, dry_run=True)
            self.assertEqual(norm_res.get("status"), "税价不符跳过")
        finally:
            frappe.db.commit = orig_commit
            frappe.set_user(orig_user)
            frappe.db.rollback(save_point="test_pi_tax_reconcile")
