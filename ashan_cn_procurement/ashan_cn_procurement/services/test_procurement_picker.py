# Copyright (c) 2026, Ashan CN Procurement
"""Automated regression & end-to-end test suite for Procurement Order Picker (4 execution stages / 6 overview stages, 整算单 & 付款单下级账单穿透)."""

import unittest
import frappe
from frappe.utils import nowdate, flt, random_string

from ashan_cn_procurement.services.procurement_picker_service import (
    get_user_procurement_companies,
    search_picker_items,
    get_material_request_picker_rows,
    get_material_request_doc_rows,
    quick_create_material_request,
    get_pending_material_request_items,
    get_pending_material_request_docs,
    make_purchase_orders_from_mr_items,
    get_pending_purchase_order_items,
    get_pending_purchase_order_docs,
    make_purchase_receipts_from_po_items,
    get_pending_purchase_receipt_items,
    get_pending_purchase_receipt_docs,
    make_purchase_invoices_from_pr_items,
    update_quick_purchase_receipt,
    get_pending_reimbursement_invoice_items,
    get_pending_reimbursement_invoices,
    make_reimbursement_from_invoices,
    get_pending_payment_invoices,
    get_pending_payment_docs,
    get_company_payment_accounts,
    get_supplier_bank_details,
    make_wire_transfer_payment_from_invoices,
    get_payment_entry_sub_invoices,
    get_procurement_picker_overview_kpis,
    get_procurement_workbench_context,
    _allocate_invoice_outstanding,
    SETTLEMENT_METHOD_TO_BIZ_MODE,
)


class TestProcurementPicker(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = frappe.db.get_value("Company", {}, "name") or "天津祺富机械加工有限公司"

    def test_01_user_companies_and_kpis(self):
        """Verify get_user_procurement_companies and 4-step execution / 6-step overview KPIs."""
        user_comps = get_user_procurement_companies()
        self.assertIn("companies", user_comps)
        self.assertTrue(len(user_comps["companies"]) >= 1)

        # Test KPI with "All"
        res_all = get_procurement_picker_overview_kpis("All")
        self.assertIn("kpis", res_all)
        self.assertIn("item_to_mr", res_all["kpis"])
        self.assertIn("mr_to_po", res_all["kpis"])
        self.assertIn("po_to_pr", res_all["kpis"])
        self.assertIn("pr_to_pi", res_all["kpis"])
        self.assertIn("pi_to_rr", res_all["kpis"])
        self.assertIn("pi_to_pay", res_all["kpis"])
        self.assertEqual(res_all["kpis"]["pi_to_rr"]["label"], "待整算")
        self.assertEqual(res_all["kpis"]["pi_to_pay"]["label"], "待付款")

        request_context = get_procurement_workbench_context("request")
        self.assertEqual(request_context["allowed_stages"], ["item_to_mr"])
        request_kpis = get_procurement_picker_overview_kpis("All", "request")
        self.assertEqual(set(request_kpis["kpis"]), {"item_to_mr"})

        execution_context = get_procurement_workbench_context("execution")
        self.assertEqual(
            execution_context["allowed_stages"],
            ["mr_to_po", "pr_to_pi", "pi_to_rr", "pi_to_pay"],
        )
        execution_kpis = get_procurement_picker_overview_kpis("All", "execution")
        self.assertEqual(
            set(execution_kpis["kpis"]),
            {"mr_to_po", "pr_to_pi", "pi_to_rr", "pi_to_pay"},
        )

    def test_02_all_dual_views_smoke(self):
        """Verify query endpoints for all stages in both Detail View and Doc View."""
        for comp_scope in ["All", self.company]:
            # Search helper
            s_res = search_picker_items(query="TEST", company=comp_scope)
            self.assertIn("items", s_res)

            # Stage 1: MR (Detail & Doc)
            mr_items = get_material_request_picker_rows(comp_scope)
            self.assertIn("rows", mr_items)
            mr_docs = get_material_request_doc_rows(comp_scope)
            self.assertIn("rows", mr_docs)

            # Stage 2: PO (Detail & Doc)
            po_items = get_pending_material_request_items(comp_scope)
            self.assertIn("rows", po_items)
            po_docs = get_pending_material_request_docs(comp_scope)
            self.assertIn("rows", po_docs)

            # Stage 3: PR (Detail & Doc)
            pr_items = get_pending_purchase_order_items(comp_scope)
            self.assertIn("rows", pr_items)
            pr_docs = get_pending_purchase_order_docs(comp_scope)
            self.assertIn("rows", pr_docs)

            # Stage 4: PI (Detail & Doc)
            pi_items = get_pending_purchase_receipt_items(comp_scope)
            self.assertIn("rows", pi_items)
            pi_docs = get_pending_purchase_receipt_docs(comp_scope)
            self.assertIn("rows", pi_docs)

            # Stage 5: RR / 整算单 (Detail & Doc)
            rr_items = get_pending_reimbursement_invoice_items(comp_scope)
            self.assertIn("rows", rr_items)
            rr_docs = get_pending_reimbursement_invoices(comp_scope)
            self.assertIn("rows", rr_docs)

            # Stage 6: Pay / 付款单 (Detail & Doc)
            pay_items = get_pending_payment_invoices(comp_scope)
            self.assertIn("rows", pay_items)
            pay_docs = get_pending_payment_docs(comp_scope)
            self.assertIn("rows", pay_docs)

    def test_03_settlement_line_allocation_is_not_duplicated(self):
        """Allocate each invoice balance across source rows exactly once."""
        rows = [
            {"pii_name": "PII-001", "gross_amount": 30.0},
            {"pii_name": "PII-002", "gross_amount": 70.0},
        ]
        allocations = _allocate_invoice_outstanding(rows, 50.0)

        self.assertEqual(allocations, {"PII-001": 15.0, "PII-002": 35.0})
        self.assertEqual(sum(allocations.values()), 50.0)
        self.assertEqual(SETTLEMENT_METHOD_TO_BIZ_MODE["现金"], "现金")
        self.assertEqual(SETTLEMENT_METHOD_TO_BIZ_MODE["现金支付"], "现金")
        self.assertEqual(SETTLEMENT_METHOD_TO_BIZ_MODE["报销"], "报销")
        self.assertEqual(SETTLEMENT_METHOD_TO_BIZ_MODE["电汇"], "电汇申请")
        self.assertEqual(SETTLEMENT_METHOD_TO_BIZ_MODE["电汇支付"], "电汇申请")

    def test_04_quick_create_and_full_lifecycle(self):
        """Test smart Material Request creation, downstream PO/PR/PI flow, 整算单, and 付款单."""
        supplier = frappe.db.get_value("Supplier", {}, "name")
        if not supplier:
            sup_doc = frappe.get_doc({
                "doctype": "Supplier",
                "supplier_name": "测试选单供应商_" + random_string(4),
                "supplier_group": "All Supplier Groups",
            }).insert()
            supplier = sup_doc.name

        warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
        uom = frappe.db.get_value("UOM", {}, "name") or "Nos"
        item_code = frappe.db.get_value("Item", {"is_stock_item": 1, "has_variants": 0}, "name")
        if not item_code:
            item_doc = frappe.get_doc({
                "doctype": "Item",
                "item_code": "TEST-PICKER-ITEM-" + random_string(4),
                "item_name": "测试选单物料",
                "item_group": "All Item Groups",
                "stock_uom": uom,
                "is_stock_item": 1,
            }).insert()
            item_code = item_doc.name

        # --- Step 1: Quick Create Material Request via Dialog RPC (With rate, tax, amount) ---
        mr_res = quick_create_material_request(
            company=self.company,
            department=frappe.db.get_value("Department", {"company": self.company}, "name") or "总经办 - TJ",
            items=[{
                "item_code": item_code,
                "qty": 20.0,
                "rate": 150.0,
                "tax_rate": 13.0,
                "supplier": supplier,
                "warehouse": warehouse,
                "custom_spec_model": "规格M20",
                "custom_line_remark": "全流程自动化测试",
            }],
            purpose="测试选单工作台物料申请",
        )
        self.assertTrue(mr_res["success"])
        mr_name = mr_res.get("name") or mr_res.get("material_request_name")

        # Submit MR
        mr_doc = frappe.get_doc("Material Request", mr_name)
        mr_doc.submit()

        try:
            mri_name = mr_doc.items[0].name

            # --- Step 2: Material Request -> Purchase Order ---
            po_gen = make_purchase_orders_from_mr_items(
                self.company,
                selected_items=[{"mri_name": mri_name, "this_qty": 20.0, "rate": 150.0, "supplier": supplier}],
            )
            self.assertTrue(po_gen["success"])
            po_name = (po_gen.get("purchase_orders") or po_gen.get("orders"))[0]["name"]

            po_doc = frappe.get_doc("Purchase Order", po_name)
            po_doc.submit()
            poi_name = po_doc.items[0].name

            # --- Step 3: Purchase Order -> Purchase Receipt ---
            pr_gen = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": poi_name, "this_qty": 20.0, "accepted_warehouse": warehouse}],
            )
            self.assertTrue(pr_gen["success"])
            pr_name = pr_gen["receipts"][0]["name"]

            pr_doc = frappe.get_doc("Purchase Receipt", pr_name)
            pr_doc.submit()
            pri_name = pr_doc.items[0].name

            # --- Step 4: Purchase Receipt -> Purchase Invoice ---
            pi_gen = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[{"pri_name": pri_name, "this_qty": 20.0}],
                bill_no="TEST-AUTO-INV-004",
                bill_date=nowdate(),
            )
            self.assertTrue(pi_gen["success"])
            pi_name = pi_gen["invoices"][0]["name"]

            pi_doc = frappe.get_doc("Purchase Invoice", pi_name)
            pi_doc.submit()

            self.assertEqual(pr_doc.docstatus, 1)
            self.assertEqual(pi_doc.docstatus, 1)

            # --- Step 5: Purchase Invoice -> 整算单 (Reimbursement Request) ---
            pi_item_pool = get_pending_reimbursement_invoice_items(self.company, {"bill_no": "TEST-AUTO-INV-004"})
            self.assertTrue(len(pi_item_pool["rows"]) > 0)

            rr_gen = make_reimbursement_from_invoices(
                self.company,
                selected_invoices=[pi_name],
                purpose="4区全流程整算单测试",
                settlement_method="电汇支付",
            )
            self.assertTrue(rr_gen["success"])
            rr_name = rr_gen["reimbursement_name"]
            self.assertTrue(bool(rr_name))
            rr_doc = frappe.get_doc("Reimbursement Request", rr_name)
            self.assertEqual(rr_doc.custom_biz_mode, "电汇申请")

            # --- Step 6: Payment accounts & Bank details lookup ---
            accounts = get_company_payment_accounts(self.company)
            self.assertTrue(isinstance(accounts, list))
            bank_info = get_supplier_bank_details(supplier, self.company)
            self.assertTrue(isinstance(bank_info, dict))

        finally:
            frappe.db.rollback()

    def test_04_no_invoice_supplier_pr_pi_and_reimbursement_flows(self):
        """Verify 无票供应商 lock, 1:1 PR->PI same-date auto-generation, and reimbursement no-invoice PI."""
        from ashan_cn_procurement.overrides.purchase_invoice_tax import (
            NO_INVOICE_SUPPLIER,
            ensure_no_invoice_supplier,
        )
        from ashan_cn_procurement.services.reimbursement_picker_service import (
            create_manual_multi_invoice_reimbursement,
        )

        no_inv_sup = ensure_no_invoice_supplier()
        self.assertEqual(no_inv_sup, NO_INVOICE_SUPPLIER)

        item_code = frappe.db.get_value("Item", {"is_stock_item": 1, "disabled": 0}, "name")
        warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
        other_suppliers = frappe.get_all(
            "Supplier",
            filters={"disabled": 0, "name": ["!=", NO_INVOICE_SUPPLIER]},
            pluck="name",
            limit=2,
        )
        self.assertTrue(item_code and warehouse and len(other_suppliers) >= 1)
        sup_a = other_suppliers[0]
        sup_b = other_suppliers[1] if len(other_suppliers) > 1 else sup_a

        try:
            # 1) PO -> PR with no_invoice_supplier=1: PR keeps sup_a, auto-creates 1:1 无票供应商 PI on PR date
            po1 = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": sup_a,
                "transaction_date": "2026-11-10",
                "schedule_date": "2026-11-10",
                "items": [{
                    "item_code": item_code,
                    "qty": 4,
                    "rate": 50,
                    "schedule_date": "2026-11-10",
                    "warehouse": warehouse,
                }],
            })
            po1.insert()
            po1.submit()

            pr_res = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": po1.items[0].name, "this_qty": 4, "rate": 50}],
                warehouse_override=warehouse,
                posting_date="2026-11-12",
                no_invoice_supplier=1,
            )
            self.assertTrue(pr_res["success"])
            pr1_name = pr_res["receipts"][0]["name"]
            self.assertEqual(len(pr_res["generated_invoices"]), 1)
            pi1 = frappe.get_doc("Purchase Invoice", pr_res["generated_invoices"][0])
            pr1 = frappe.get_doc("Purchase Receipt", pr1_name)

            self.assertEqual(pr1.supplier, sup_a)
            self.assertEqual(int(pr1.custom_no_invoice_supplier), 1)
            self.assertEqual(flt(pr1.per_billed, 2), 100.0)
            self.assertEqual(pi1.docstatus, 1)
            self.assertEqual(pi1.supplier, NO_INVOICE_SUPPLIER)
            self.assertEqual(pi1.custom_invoice_type, "无发票")
            self.assertEqual(pi1.bill_no or "", "")
            self.assertEqual(str(pi1.posting_date), "2026-11-12")
            self.assertEqual(str(pi1.bill_date), "2026-11-12")
            self.assertEqual(flt(pi1.total_taxes_and_charges, 2), 0.0)
            self.assertEqual(flt(pi1.grand_total, 2), 200.0)

            # 2) Retroactive check on already-submitted PR via update_quick_purchase_receipt
            pr2 = frappe.get_doc({
                "doctype": "Purchase Receipt",
                "company": self.company,
                "supplier": sup_b,
                "set_posting_time": 1,
                "posting_date": "2026-11-14",
                "items": [{
                    "item_code": item_code,
                    "qty": 3,
                    "rate": 80,
                    "warehouse": warehouse,
                }],
            })
            pr2.insert()
            pr2.submit()
            upd = update_quick_purchase_receipt(name=pr2.name, no_invoice_supplier=1)
            self.assertTrue(upd["success"])
            self.assertEqual(len(upd["generated_invoices"]), 1)
            pi2 = frappe.get_doc("Purchase Invoice", upd["generated_invoices"][0])
            self.assertEqual(pi2.supplier, NO_INVOICE_SUPPLIER)
            self.assertEqual(pi2.custom_invoice_type, "无发票")
            self.assertEqual(str(pi2.posting_date), "2026-11-14")
            self.assertEqual(flt(pi2.grand_total, 2), 240.0)
            # Idempotent re-save does not duplicate PI
            upd_again = update_quick_purchase_receipt(name=pr2.name, no_invoice_supplier=1)
            self.assertEqual(len(upd_again["generated_invoices"]), 1)

            # 3) Batch pr_to_pi with invoice_type=无发票 enforces 1:1 split per PR (never merges)
            pr3 = frappe.get_doc({
                "doctype": "Purchase Receipt",
                "company": self.company,
                "supplier": sup_a,
                "set_posting_time": 1,
                "posting_date": "2026-11-15",
                "items": [{"item_code": item_code, "qty": 2, "rate": 30, "warehouse": warehouse}],
            })
            pr3.insert()
            pr3.submit()
            pr4 = frappe.get_doc({
                "doctype": "Purchase Receipt",
                "company": self.company,
                "supplier": sup_b,
                "set_posting_time": 1,
                "posting_date": "2026-11-16",
                "items": [{"item_code": item_code, "qty": 2, "rate": 40, "warehouse": warehouse}],
            })
            pr4.insert()
            pr4.submit()
            batch_pi = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[{"pr_name": pr3.name}, {"pr_name": pr4.name}],
                invoice_type="无发票",
                no_invoice_supplier=1,
            )
            self.assertEqual(batch_pi["created_count"], 2)
            dates_by_pi = {row["pr_name"]: row["posting_date"] for row in batch_pi["invoices"]}
            self.assertEqual(dates_by_pi[pr3.name], "2026-11-15")
            self.assertEqual(dates_by_pi[pr4.name], "2026-11-16")

            # 4) Reimbursement in no_invoice mode forces 无票供应商 + 无发票 PI + 0% tax
            rr_res = create_manual_multi_invoice_reimbursement(
                company=self.company,
                posting_date="2026-11-18",
                title="无票报销锁定测试",
                expense_mode="现金",
                auto_receive_stock=1,
                auto_issue_stock=0,
                is_draft=0,
                invoices=[{
                    "invoice_type": "无发票",
                    "supplier": sup_a,
                    "invoice_no": "SHOULD-BE-CLEARED",
                    "invoice_date": "2026-11-17",
                    "items": [{
                        "item_name": item_code,
                        "qty": 1,
                        "rate": 100,
                        "tax_rate": 13,
                        "remarks": "无票采购测试",
                    }],
                }],
            )
            self.assertTrue(rr_res["success"])
            reim_pi = frappe.get_doc("Purchase Invoice", rr_res["created_pi_names"][0])
            self.assertEqual(reim_pi.supplier, NO_INVOICE_SUPPLIER)
            self.assertEqual(reim_pi.custom_invoice_type, "无发票")
            self.assertEqual(reim_pi.bill_no or "", "")
            self.assertEqual(str(reim_pi.posting_date), "2026-11-17")
            self.assertEqual(flt(reim_pi.total_taxes_and_charges, 2), 0.0)
            self.assertEqual(flt(reim_pi.grand_total, 2), 100.0)
        finally:
            frappe.db.rollback()

    def test_05_unreceived_po_invoicing_and_mixed_pr_flows(self):
        """Verify unreceived PO invoicing, free-item exclusion, mixed PR+PO PI, and FIFO PR reconciliation."""
        from ashan_cn_procurement.overrides.purchase_invoice_tax import NO_INVOICE_SUPPLIER
        from ashan_cn_procurement.services.procurement_picker_service import (
            get_pending_purchase_receipt_docs,
            get_pending_purchase_receipt_items,
            make_purchase_invoices_from_pr_items,
            make_purchase_receipts_from_po_items,
        )

        item_codes = frappe.get_all(
            "Item",
            filters={"is_stock_item": 1, "disabled": 0},
            pluck="name",
            limit=2,
        )
        warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
        sup = frappe.db.get_value(
            "Supplier",
            {"disabled": 0, "name": ["!=", NO_INVOICE_SUPPLIER]},
            "name",
        )
        self.assertTrue(len(item_codes) >= 1 and warehouse and sup)
        item_a = item_codes[0]
        item_free = item_codes[1] if len(item_codes) > 1 else item_codes[0]

        try:
            # 1) Unreceived PO with regular row + free item row
            po1 = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": sup,
                "transaction_date": "2026-11-18",
                "schedule_date": "2026-11-18",
                "items": [
                    {
                        "item_code": item_a,
                        "qty": 10,
                        "rate": 100,
                        "schedule_date": "2026-11-18",
                        "warehouse": warehouse,
                    },
                    {
                        "item_code": item_free,
                        "qty": 2,
                        "rate": 0,
                        "is_free_item": 1,
                        "schedule_date": "2026-11-18",
                        "warehouse": warehouse,
                    },
                ],
            })
            po1.insert()
            po1.submit()
            poi_main = po1.items[0]
            poi_free = po1.items[1]

            docs_all = get_pending_purchase_receipt_docs(
                self.company, {"po_names": [po1.name], "source_type": "po"}
            )["rows"]
            self.assertEqual(len(docs_all), 1)
            self.assertEqual(docs_all[0]["source_doctype"], "Purchase Order")
            self.assertEqual(flt(docs_all[0]["pending_qty"], 2), 10.0)
            self.assertEqual(docs_all[0]["unbilled_item_count"], 1)

            self.assertEqual(
                len(get_pending_purchase_receipt_docs(self.company, {"po_names": [po1.name], "source_type": "pr"})["rows"]),
                0,
            )

            items_po = get_pending_purchase_receipt_items(
                self.company, {"po_names": [po1.name], "source_type": "po"}
            )["rows"]
            self.assertEqual([r["poi_name"] for r in items_po], [poi_main.name])

            # Free PO item must be blocked from invoicing
            with self.assertRaises(frappe.ValidationError):
                make_purchase_invoices_from_pr_items(
                    self.company,
                    selected_items=[{
                        "source_doctype": "Purchase Order",
                        "poi_name": poi_free.name,
                        "po_name": po1.name,
                        "qty": 2,
                        "this_qty": 2,
                        "rate": 10,
                        "tax_rate": 13,
                    }],
                    bill_no="FP-FREE-BLOCK",
                    bill_date="2026-11-18",
                    invoice_type="专用发票",
                )

            # 2) Partial PR (4 pcs) -> PO remaining unreceived unbilled qty drops to 6 (no overlap!)
            pr1_res = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": poi_main.name, "this_qty": 4, "rate": 100}],
                warehouse_override=warehouse,
                posting_date="2026-11-19",
            )
            pr1_name = pr1_res["receipts"][0]["name"]
            pr1 = frappe.get_doc("Purchase Receipt", pr1_name)
            pri_main = pr1.items[0]

            mixed_rows = get_pending_purchase_receipt_items(
                self.company,
                {"pr_names": [pr1.name], "po_names": [po1.name], "source_type": "all"},
            )["rows"]
            pr_rows = [r for r in mixed_rows if r.get("pri_name") == pri_main.name]
            po_rows = [r for r in mixed_rows if r.get("poi_name") == poi_main.name]
            self.assertEqual(len(pr_rows), 1)
            self.assertEqual(len(po_rows), 1)
            self.assertEqual(flt(pr_rows[0]["pending_qty"], 2), 4.0)
            self.assertEqual(flt(po_rows[0]["pending_qty"], 2), 6.0)

            # 3) Mixed single Purchase Invoice covering PR1 (4 pcs) + unreceived PO1 (6 pcs)
            mix_res = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[
                    {
                        "source_doctype": "Purchase Receipt",
                        "pri_name": pri_main.name,
                        "pr_name": pr1.name,
                        "qty": 4,
                        "this_qty": 4,
                        "rate": 100,
                        "tax_rate": 13,
                    },
                    {
                        "source_doctype": "Purchase Order",
                        "poi_name": poi_main.name,
                        "po_name": po1.name,
                        "qty": 6,
                        "this_qty": 6,
                        "rate": 100,
                        "tax_rate": 13,
                    },
                ],
                bill_no="FP-MIX-20261119",
                bill_date="2026-11-19",
                invoice_type="专用发票",
            )
            self.assertTrue(mix_res["success"])
            self.assertEqual(len(mix_res["invoices"]), 1)
            pi_mix = frappe.get_doc("Purchase Invoice", mix_res["invoices"][0]["name"])
            self.assertEqual(pi_mix.docstatus, 1)
            self.assertEqual(pi_mix.update_stock, 0)
            self.assertEqual(len(pi_mix.items), 2)
            self.assertEqual(pi_mix.items[0].pr_detail, pri_main.name)
            self.assertFalse(pi_mix.items[1].pr_detail)
            self.assertEqual(pi_mix.items[1].po_detail, poi_main.name)

            po1.reload()
            pr1.reload()
            self.assertEqual(flt(po1.per_billed, 2), 100.0)
            self.assertEqual(flt(pr1.per_billed, 2), 100.0)

            # 4) Receive remaining 6 pcs AFTER PO was already billed -> PR2 auto-reconciles billed_amt
            pr2_res = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": poi_main.name, "this_qty": 6, "rate": 100}],
                warehouse_override=warehouse,
                posting_date="2026-11-20",
            )
            pr2 = frappe.get_doc("Purchase Receipt", pr2_res["receipts"][0]["name"])
            self.assertEqual(flt(pr2.items[0].billed_amt, 2), 600.0)
            self.assertEqual(flt(pr2.per_billed, 2), 100.0)

            # 5) Tax-inclusive PO (113 gross, 0 tax) billed with split 100 + 13 PI before PR -> PR billed_amt == 113
            po_incl = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": sup,
                "transaction_date": "2026-11-21",
                "schedule_date": "2026-11-21",
                "items": [{
                    "item_code": item_a,
                    "qty": 1,
                    "rate": 113,
                    "schedule_date": "2026-11-21",
                    "warehouse": warehouse,
                }],
            })
            po_incl.insert()
            po_incl.submit()

            pi_split_res = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[{
                    "source_doctype": "Purchase Order",
                    "poi_name": po_incl.items[0].name,
                    "po_name": po_incl.name,
                    "qty": 1,
                    "this_qty": 1,
                    "rate": 100,
                    "tax_rate": 13,
                }],
                bill_no="FP-SPLIT-20261121",
                bill_date="2026-11-21",
                invoice_type="专用发票",
            )
            pi_split = frappe.get_doc("Purchase Invoice", pi_split_res["invoices"][0]["name"])
            self.assertEqual(flt(pi_split.items[0].custom_gross_amount, 2), 113.0)

            pr_incl_res = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": po_incl.items[0].name, "this_qty": 1, "rate": 113}],
                warehouse_override=warehouse,
                posting_date="2026-11-22",
            )
            pr_incl = frappe.get_doc("Purchase Receipt", pr_incl_res["receipts"][0]["name"])
            self.assertEqual(flt(pr_incl.items[0].billed_amt, 2), 113.0)
            self.assertEqual(flt(pr_incl.per_billed, 2), 100.0)
        finally:
            frappe.db.rollback()

    def test_06_zero_rate_po_backfill_and_no_invoice_po_rules(self):
        """Verify 0-rate PO backfill from PI, 无票供应商 PO exclusion/auto-PR-PI, and penetrated 无发票 PO."""
        from ashan_cn_procurement.overrides.purchase_invoice_tax import (
            NO_INVOICE_SUPPLIER,
            ensure_no_invoice_supplier,
        )
        from ashan_cn_procurement.services.procurement_flow_overview_service import (
            get_procurement_flow_node_records,
        )
        from ashan_cn_procurement.services.procurement_picker_service import (
            get_pending_purchase_receipt_docs,
            get_pending_purchase_receipt_items,
            get_procurement_picker_overview_kpis,
            make_purchase_invoices_from_pr_items,
            make_purchase_receipts_from_po_items,
        )

        ensure_no_invoice_supplier()
        item_code = frappe.db.get_value("Item", {"is_stock_item": 1, "disabled": 0}, "name")
        warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
        sup = frappe.db.get_value(
            "Supplier",
            {"disabled": 0, "name": ["!=", NO_INVOICE_SUPPLIER]},
            "name",
        )
        self.assertTrue(item_code and warehouse and sup)

        try:
            # 1) Zero-rate non-free PO is billable in pr_to_pi and backfills PO price on PI submit
            kpi_before = get_procurement_picker_overview_kpis(self.company)["kpis"]["pr_to_pi"]["count"]
            po_zero = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": sup,
                "transaction_date": "2026-11-23",
                "schedule_date": "2026-11-23",
                "items": [{
                    "item_code": item_code,
                    "qty": 5,
                    "rate": 0,
                    "is_free_item": 0,
                    "schedule_date": "2026-11-23",
                    "warehouse": warehouse,
                }],
            })
            po_zero.insert()
            po_zero.submit()

            kpi_after = get_procurement_picker_overview_kpis(self.company)["kpis"]["pr_to_pi"]["count"]
            self.assertGreaterEqual(kpi_after, kpi_before + 1)

            zero_rows = get_pending_purchase_receipt_items(
                self.company, {"po_names": [po_zero.name], "source_type": "po"}
            )["rows"]
            self.assertEqual(len(zero_rows), 1)
            self.assertEqual(flt(zero_rows[0]["pending_qty"], 2), 5.0)
            self.assertEqual(flt(zero_rows[0]["rate"], 2), 0.0)

            pi_zero_res = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[{
                    "source_doctype": "Purchase Order",
                    "poi_name": po_zero.items[0].name,
                    "po_name": po_zero.name,
                    "qty": 5,
                    "this_qty": 5,
                    "rate": 25.0,
                    "tax_rate": 13.0,
                }],
                bill_no="FP-ZERO-PO-01",
                bill_date="2026-11-23",
                invoice_type="专用发票",
            )
            pi_zero_name = pi_zero_res["invoices"][0]["name"]
            po_zero.reload()
            self.assertEqual(flt(po_zero.items[0].rate, 2), 25.0)
            self.assertEqual(flt(po_zero.items[0].amount, 2), 125.0)
            self.assertEqual(flt(po_zero.per_billed, 2), 100.0)
            po_comments = frappe.get_all(
                "Comment",
                filters={"reference_doctype": "Purchase Order", "reference_name": po_zero.name},
                pluck="content",
            )
            self.assertTrue(any(pi_zero_name in (c or "") for c in po_comments))

            # 2) 无票供应商 PO is excluded from unreceived pr_to_pi queue, auto-bills on PR submit
            po_no_inv = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": NO_INVOICE_SUPPLIER,
                "transaction_date": "2026-11-24",
                "schedule_date": "2026-11-24",
                "items": [{
                    "item_code": item_code,
                    "qty": 2,
                    "rate": 60,
                    "schedule_date": "2026-11-24",
                    "warehouse": warehouse,
                }],
            })
            po_no_inv.insert()
            po_no_inv.submit()

            self.assertEqual(
                len(get_pending_purchase_receipt_docs(self.company, {"po_names": [po_no_inv.name], "source_type": "all"})["rows"]),
                0,
            )

            pr_auto = make_purchase_receipts_from_po_items(
                self.company,
                selected_items=[{"poi_name": po_no_inv.items[0].name, "this_qty": 2, "rate": 60}],
                warehouse_override=warehouse,
                posting_date="2026-11-24",
                no_invoice_supplier=0,
            )
            self.assertEqual(len(pr_auto.get("generated_invoices") or []), 1)
            auto_pi = frappe.get_doc("Purchase Invoice", pr_auto["generated_invoices"][0])
            self.assertEqual(auto_pi.supplier, NO_INVOICE_SUPPLIER)
            self.assertEqual(flt(auto_pi.total_taxes_and_charges, 2), 0.0)

            # 3) Normal PO penetrated into pr_to_pi with invoice_type="无发票" + flow overview status
            po_pen = frappe.get_doc({
                "doctype": "Purchase Order",
                "company": self.company,
                "supplier": sup,
                "transaction_date": "2026-11-25",
                "schedule_date": "2026-11-25",
                "items": [{
                    "item_code": item_code,
                    "qty": 2,
                    "rate": 80,
                    "schedule_date": "2026-11-25",
                    "warehouse": warehouse,
                }],
            })
            po_pen.insert()
            po_pen.submit()

            pi_pen_res = make_purchase_invoices_from_pr_items(
                self.company,
                selected_items=[{
                    "source_doctype": "Purchase Order",
                    "poi_name": po_pen.items[0].name,
                    "po_name": po_pen.name,
                    "qty": 2,
                    "this_qty": 2,
                    "rate": 80,
                }],
                bill_date="2026-11-25",
                invoice_type="无发票",
                no_invoice_supplier=1,
            )
            pi_pen = frappe.get_doc("Purchase Invoice", pi_pen_res["invoices"][0]["name"])
            self.assertEqual(pi_pen.supplier, NO_INVOICE_SUPPLIER)
            self.assertEqual(pi_pen.custom_invoice_type, "无发票")
            self.assertEqual(pi_pen.bill_no or "", "")
            self.assertEqual(flt(pi_pen.total_taxes_and_charges, 2), 0.0)
            self.assertEqual(flt(pi_pen.grand_total, 2), 160.0)

            node_res = get_procurement_flow_node_records("po", company=self.company, scope="company")
            po_rows = [r for r in (node_res.get("rows") or []) if r.get("docname") == po_pen.name]
            self.assertEqual(len(po_rows), 1)
            self.assertEqual(po_rows[0].get("status_label"), "已开票 · 待入库")
        finally:
            frappe.db.rollback()


def run_tests():
    suite = unittest.TestLoader().loadTestsFromTestCase(TestProcurementPicker)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    import sys
    success = run_tests()
    sys.exit(0 if success else 1)
