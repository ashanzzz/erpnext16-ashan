"""Integration and unit tests for idempotent Reimbursement Request payment synchronization."""

from __future__ import annotations

import json
import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from ashan_cn_procurement.reimbursement.api import quick_pay_submit
from ashan_cn_procurement.reimbursement.service import recompute_reimbursement_payment_status
from ashan_cn_procurement.services.reimbursement_picker_service import (
    create_manual_multi_invoice_reimbursement,
    create_reimbursement_payment_entry,
    quick_create_reimbursement_supplier,
)


def _pick_company_and_accounts():
    company = "天津吉众科技有限公司" if frappe.db.exists("Company", "天津吉众科技有限公司") else frappe.get_all("Company", pluck="name", order_by="name asc")[0]
    cash_acc = frappe.db.get_value(
        "Account",
        {"company": company, "account_type": ["in", ["Cash", "Bank"]], "is_group": 0, "disabled": 0},
        "name",
        order_by="account_type desc, name asc",
    )
    exp_acc = frappe.db.get_value(
        "Account",
        {"company": company, "root_type": "Expense", "is_group": 0, "disabled": 0},
        "name",
        order_by="name asc",
    )
    return company, cash_acc, exp_acc


def run_live_e2e_sync_tests() -> dict:
    """Run end-to-end payment sync tests in a savepoint-rolled-back transaction."""
    frappe.set_user("Administrator")
    company, cash_acc, exp_acc = _pick_company_and_accounts()
    assert company and cash_acc and exp_acc, "Company, cash/bank account, and expense account are required"

    sp_name = "test_reimbursement_payment_sync_sp"
    frappe.db.savepoint(sp_name)
    try:
        quick_create_reimbursement_supplier("测试同步供应商1")
        quick_create_reimbursement_supplier("测试同步供应商2")
        # 1. Direct Payment Entry on PI with mismatched reference_no (BX-2026-00072 pattern)
        r1 = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date="2026-10-31",
            title="测试报销同步-直接核销发票",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=json.dumps([{
                "invoice_type": "普通发票",
                "supplier": "测试同步供应商1",
                "invoice_no": "TEST-SYNC-INV-001",
                "items": [{
                    "item_code": "员工餐费",
                    "item_name": "员工餐费",
                    "qty": 1,
                    "rate": 360,
                    "amount": 360,
                    "tax_rate": 0,
                    "tax_amount": 0,
                    "line_total": 360,
                    "remarks": "同步测试",
                }],
            }]),
        )
        rr1 = r1["rr_name"]
        pi1_name = frappe.db.get_value("Reimbursement Invoice Item", {"parent": rr1}, "source_pi")
        pi1 = frappe.get_doc("Purchase Invoice", pi1_name)

        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

        pe1 = get_payment_entry("Purchase Invoice", pi1.name, party_amount=360.0)
        pe1.posting_date = "2026-10-12"
        pe1.paid_from = cash_acc
        pe1.reference_no = "BX-V15-MISMATCH-999"
        pe1.reference_date = "2026-10-30"
        pe1.insert()
        pe1.submit()

        rr1_state = frappe.db.get_value(
            "Reimbursement Request",
            rr1,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert abs(flt(rr1_state.paid_amount) - 360.0) < 0.01, f"Expected paid 360, got {rr1_state}"
        assert flt(rr1_state.outstanding_amount) < 0.01, f"Expected outstanding 0, got {rr1_state}"
        assert rr1_state.payment_status == "已付款", f"Expected 已付款, got {rr1_state}"

        # Cancel PE1 -> must automatically revert RR1 back to 未付款
        pe1.cancel()
        rr1_after_cancel = frappe.db.get_value(
            "Reimbursement Request",
            rr1,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert flt(rr1_after_cancel.paid_amount) < 0.01, f"Expected paid 0 after cancel, got {rr1_after_cancel}"
        assert abs(flt(rr1_after_cancel.outstanding_amount) - 360.0) < 0.01, f"Expected outstanding 360 after cancel, got {rr1_after_cancel}"
        assert rr1_after_cancel.payment_status == "未付款", f"Expected 未付款 after cancel, got {rr1_after_cancel}"

        # 2. quick_pay_submit -> must write Chinese '已付款' and NOT double-count with hook
        qp_res = quick_pay_submit(doc_name=rr1, paid_from_account=cash_acc)
        assert qp_res.get("status") == "success", f"quick_pay_submit failed: {qp_res}"
        rr1_after_qp = frappe.db.get_value(
            "Reimbursement Request",
            rr1,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert abs(flt(rr1_after_qp.paid_amount) - 360.0) < 0.01, f"quick_pay_submit double-counted: {rr1_after_qp}"
        assert rr1_after_qp.payment_status == "已付款", f"quick_pay_submit status must be Chinese 已付款, got {rr1_after_qp}"

        # 3. create_reimbursement_payment_entry partial + full payment -> no double-counting
        r2 = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date="2026-10-31",
            title="测试报销同步-分期付款",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=json.dumps([{
                "invoice_type": "普通发票",
                "supplier": "测试同步供应商2",
                "invoice_no": "TEST-SYNC-INV-002",
                "items": [{
                    "item_code": "员工餐费",
                    "item_name": "员工餐费",
                    "qty": 1,
                    "rate": 500,
                    "amount": 500,
                    "tax_rate": 0,
                    "tax_amount": 0,
                    "line_total": 500,
                    "remarks": "分期测试",
                }],
            }]),
        )
        rr2 = r2["rr_name"]
        create_reimbursement_payment_entry(rr_name=rr2, paid_amount=200.0, paid_from_account=cash_acc)
        rr2_partial = frappe.db.get_value(
            "Reimbursement Request",
            rr2,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert abs(flt(rr2_partial.paid_amount) - 200.0) < 0.01, f"Expected partial 200, got {rr2_partial}"
        assert abs(flt(rr2_partial.outstanding_amount) - 300.0) < 0.01, f"Expected out 300, got {rr2_partial}"
        assert rr2_partial.payment_status == "部分付款", f"Expected 部分付款, got {rr2_partial}"

        # Re-running recompute is strictly idempotent
        recompute_reimbursement_payment_status([rr2])
        rr2_idempotent = frappe.db.get_value(
            "Reimbursement Request",
            rr2,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert rr2_idempotent == rr2_partial, f"Recompute not idempotent: {rr2_idempotent} != {rr2_partial}"

        # 4. Journal Entry submit & cancel sync
        r3 = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date="2026-10-31",
            title="测试报销同步-日记账",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=json.dumps([{
                "invoice_type": "无发票",
                "supplier": "测试同步供应商3",
                "invoice_no": "0",
                "items": [{
                    "item_code": "员工餐费",
                    "item_name": "员工餐费",
                    "qty": 1,
                    "rate": 150,
                    "amount": 150,
                    "tax_rate": 0,
                    "tax_amount": 0,
                    "line_total": 150,
                    "remarks": "日记账测试",
                }],
            }]),
        )
        rr3 = r3["rr_name"]
        je = frappe.new_doc("Journal Entry")
        je.voucher_type = "Journal Entry"
        je.company = company
        je.posting_date = "2026-10-31"
        je.cheque_no = rr3
        je.cheque_date = "2026-10-31"
        je.user_remark = f"测试日记账结算 {rr3}"
        je.append("accounts", {"account": exp_acc, "debit_in_account_currency": 150.0, "credit_in_account_currency": 0.0})
        je.append("accounts", {"account": cash_acc, "debit_in_account_currency": 0.0, "credit_in_account_currency": 150.0})
        je.insert()
        je.submit()

        rr3_paid = frappe.db.get_value(
            "Reimbursement Request",
            rr3,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert abs(flt(rr3_paid.paid_amount) - 150.0) < 0.01 and rr3_paid.payment_status == "已付款", rr3_paid

        je.cancel()
        rr3_cancelled = frappe.db.get_value(
            "Reimbursement Request",
            rr3,
            ["paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        assert flt(rr3_cancelled.paid_amount) < 0.01 and rr3_cancelled.payment_status == "未付款", rr3_cancelled

        return {"passed": True, "tested_cases": 4}
    finally:
        frappe.db.rollback(save_point=sp_name)


def run_expense_mode_and_payee_tests() -> dict:
    """Verify 报销/现金/电汇 mode isolation, saved payee directory, filters, and print voucher context."""
    from ashan_cn_procurement.print_engine.schema_renderer import get_factory_reimbursement_schema
    from ashan_cn_procurement.services.print_template_service import _build_reimbursement_context_from_detail
    from ashan_cn_procurement.services.reimbursement_picker_service import (
        _assemble_reimbursement_detail_dict,
        delete_reimbursement_payee,
        get_reimbursement_payees,
        get_reimbursement_picker_doc_summary_rows,
        get_reimbursement_picker_rows,
        quick_create_reimbursement_payee,
    )

    frappe.set_user("Administrator")
    company, cash_acc, _ = _pick_company_and_accounts()
    bank_acc = frappe.db.get_value(
        "Account",
        {"company": company, "account_type": "Bank", "is_group": 0, "disabled": 0},
        "name",
        order_by="name asc",
    ) or cash_acc

    sp_name = "test_rr_expense_mode_payee_sp"
    frappe.db.savepoint(sp_name)
    try:
        payee_res = quick_create_reimbursement_payee("  测试报销人甲  ")
        assert payee_res["success"] and payee_res["payee_name"] == "测试报销人甲"
        payees = get_reimbursement_payees(txt="测试报销人甲")
        assert any(p["payee_name"] == "测试报销人甲" for p in payees)

        dup_blocked = False
        try:
            quick_create_reimbursement_payee("测试报销人甲")
        except Exception:
            dup_blocked = True
        assert dup_blocked, "Duplicate payee must be rejected"

        missing_payee_blocked = False
        try:
            create_manual_multi_invoice_reimbursement(
                company=company,
                posting_date="2026-10-31",
                title="缺少报销人拦截测试",
                expense_mode="报销",
                reimbursement_payee="",
                auto_receive_stock=0,
                is_draft=0,
                invoices=json.dumps([{
                    "invoice_type": "无发票",
                    "supplier": "无票供应商",
                    "items": [{"item_code": "员工餐费", "item_name": "员工餐费", "qty": 1, "rate": 50, "amount": 50, "remarks": "拦截"}],
                }]),
            )
        except Exception:
            missing_payee_blocked = True
        assert missing_payee_blocked, "Submitted 报销 without saved payee must fail"

        unsaved_payee_blocked = False
        try:
            create_manual_multi_invoice_reimbursement(
                company=company,
                posting_date="2026-10-31",
                title="未保存报销人拦截测试",
                expense_mode="报销",
                reimbursement_payee="路人乙_未保存",
                auto_receive_stock=0,
                is_draft=0,
                invoices=json.dumps([{
                    "invoice_type": "无发票",
                    "supplier": "无票供应商",
                    "items": [{"item_code": "员工餐费", "item_name": "员工餐费", "qty": 1, "rate": 50, "amount": 50, "remarks": "拦截"}],
                }]),
            )
        except Exception:
            unsaved_payee_blocked = True
        assert unsaved_payee_blocked, "Submitted 报销 with unsaved payee must fail"

        r_reim = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date="2026-10-31",
            title="测试个人垫付报销",
            expense_mode="报销",
            reimbursement_payee="测试报销人甲",
            auto_receive_stock=0,
            is_draft=0,
            invoices=json.dumps([{
                "invoice_type": "无发票",
                "supplier": "无票供应商",
                "items": [{"item_code": "员工餐费", "item_name": "员工餐费", "qty": 1, "rate": 120, "amount": 120, "remarks": "报销餐费"}],
            }]),
        )
        rr_reim = r_reim["rr_name"]
        assert frappe.db.get_value("Reimbursement Request", rr_reim, "reimbursement_payee") == "测试报销人甲"

        # Pay via Bank -> print voucher MUST still classify as 报销 (never flip to 电汇!)
        if bank_acc:
            create_reimbursement_payment_entry(rr_name=rr_reim, paid_amount=120.0, paid_from_account=bank_acc)

        r_cash = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date="2026-10-31",
            title="测试公司现金直付",
            expense_mode="现金",
            reimbursement_payee="测试报销人甲",
            auto_receive_stock=0,
            is_draft=0,
            invoices=json.dumps([{
                "invoice_type": "无发票",
                "supplier": "无票供应商",
                "items": [{"item_code": "员工餐费", "item_name": "员工餐费", "qty": 1, "rate": 80, "amount": 80, "remarks": "现金直付"}],
            }]),
        )
        rr_cash = r_cash["rr_name"]
        assert (frappe.db.get_value("Reimbursement Request", rr_cash, "reimbursement_payee") or "") == "", "Direct cash must clear payee"

        # Deleting payee from directory keeps historical RR snapshot intact
        delete_reimbursement_payee("测试报销人甲")
        assert frappe.db.get_value("Reimbursement Request", rr_reim, "reimbursement_payee") == "测试报销人甲"

        # Query filters work by expense_mode and payee name
        doc_rows_reim = get_reimbursement_picker_doc_summary_rows(
            company=company,
            filters={"match_status": "all", "expense_mode": "报销", "owner": "测试报销人甲"},
        )["rows"]
        assert any(row["rr_name"] == rr_reim and row["reimbursement_payee"] == "测试报销人甲" for row in doc_rows_reim)
        assert not any(row["rr_name"] == rr_cash for row in doc_rows_reim)

        item_rows_cash = get_reimbursement_picker_rows(
            company=company,
            filters={"match_status": "all", "expense_mode": "现金"},
        )["rows"]
        assert any(row["rr_name"] == rr_cash and (row["reimbursement_payee"] or "") == "" for row in item_rows_cash)

        # Print context & factory Excel schema assertions
        reim_detail = _assemble_reimbursement_detail_dict(frappe.get_doc("Reimbursement Request", rr_reim))
        reim_ctx, _, _ = _build_reimbursement_context_from_detail(reim_detail)
        assert "姓名：测试报销人甲" in reim_ctx["发议者"], reim_ctx["发议者"]
        assert reim_ctx["报销人"] == "测试报销人甲"
        assert "☑\uFE0E 报销" in reim_ctx["支给区分"] and "□ 现金" in reim_ctx["支给区分"] and "□ 电汇" in reim_ctx["支给区分"], reim_ctx["支给区分"]

        cash_detail = _assemble_reimbursement_detail_dict(frappe.get_doc("Reimbursement Request", rr_cash))
        cash_ctx, _, _ = _build_reimbursement_context_from_detail(cash_detail)
        assert "经办：" in cash_ctx["发议者"], cash_ctx["发议者"]
        assert cash_ctx["报销人"] == "-"
        assert "□ 报销" in cash_ctx["支给区分"] and "☑\uFE0E 现金" in cash_ctx["支给区分"] and "□ 电汇" in cash_ctx["支给区分"], cash_ctx["支给区分"]

        factory_schema = get_factory_reimbursement_schema()
        cell_texts = {(c.get("r"), c.get("c")): (c.get("text") or "").strip() for c in factory_schema.get("cells") or []}
        assert cell_texts.get((3, 0)) == "报 销 人", f"Row 4 header must be '报 销 人', got {cell_texts.get((3, 0))}"
        assert cell_texts.get((21, 2)) == "报销人", f"Row 22 signature must stay '报销人', got {cell_texts.get((21, 2))}"

        return {"passed": True, "tested_cases": 8}
    finally:
        frappe.db.rollback(save_point=sp_name)


class TestReimbursementPaymentSync(FrappeTestCase):
    """FrappeTestCase wrapper for live E2E sync verification."""

    def test_e2e_sync_cases(self):
        result = run_live_e2e_sync_tests()
        self.assertTrue(result["passed"])

    def test_expense_mode_and_payee_cases(self):
        result = run_expense_mode_and_payee_tests()
        self.assertTrue(result["passed"])
