# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint
from ashan_cn_procurement.services.authorization_service import (
    assert_company_access,
    assert_page_access,
    can_manage_bill_folding,
)
from ashan_cn_procurement.services.permission_query_service import assert_doctype_permission
from ashan_cn_procurement.services.billing_recurring_service import (
    build_company_account_ledgers,
    create_billing_income_voucher,
    create_billing_transfer_voucher,
    create_quick_billing_voucher,
    normalize_period_month,
    normalize_period_range,
)


def _normalize_period(period_month):
    return normalize_period_month(period_month)


@frappe.whitelist(methods=["POST"])
def get_jizhong_billing_data(period_month=None, end_month=None):
    """
    获取天津吉众科技有限公司全量动态现金/银行账户账单与五金明细数据。
    1. 动态扫描公司下所有启用中的现金/银行叶子科目，随新增、重命名、合并或停用实时同步；
    2. 全部账户 100% 严格按会计总账分录汇算期初、流入、支出与期末结余；
    3. 穿透关联报销整算单与采购发票，支持部分付款比例（如 50%款）及整算单折叠；
    4. 吉众专属：未折叠现金有票五金供应商分录归入「五金」页签，并在原现金账户按月合并为「五金一批」。
    """
    assert_page_access("jizhong-billing-workbench", "read")
    assert_doctype_permission("Purchase Invoice", "read")
    company = "天津吉众科技有限公司"
    assert_company_access(company)
    start_p, end_p, start_date, end_date, is_range, period_label = normalize_period_range(period_month, end_month)

    ledger_data = build_company_account_ledgers(
        company=company,
        start_p=start_p,
        end_p=end_p,
        start_date=start_date,
        end_date=end_date,
        enable_hardware_summary=True,
    )
    accounts = ledger_data["accounts"]

    is_locked = 0
    if not is_range:
        closing_name = f"INV-CLOSE-{company}-{start_p}"
        if frappe.db.exists("Monthly Invoice Closing", closing_name):
            st = frappe.db.get_value("Monthly Invoice Closing", closing_name, "status")
            if st == "已核定":
                is_locked = 1

    return {
        "company": company,
        "period_month": period_label,
        "start_month": start_p,
        "end_month": end_p,
        "is_range": is_range,
        "is_locked": is_locked,
        "can_toggle_bill_folding": can_manage_bill_folding(),
        "accounts": accounts,
        "expense_accounts": ledger_data["expense_accounts"],
        "income_contra_accounts": ledger_data.get("income_contra_accounts") or [],
        "hardware_rows": ledger_data["hardware_rows"],
        "excluded_unlinked_expenses": ledger_data.get("excluded_unlinked_expenses") or [],
        "excluded_unlinked_count": ledger_data.get("excluded_unlinked_count") or 0,
        "excluded_unlinked_amount": ledger_data.get("excluded_unlinked_amount") or 0.0,
        "summary": {
            "account_count": len(accounts),
            "total_rows": sum(a["row_count"] for a in accounts),
            "total_income": sum(a["total_income"] for a in accounts),
            "total_expense": sum(a["total_expense"] for a in accounts),
            "opening_balance": sum(a["opening_balance"] for a in accounts),
            "closing_balance": sum(a["closing_balance"] for a in accounts),
            "hardware_count": ledger_data["hardware_count"],
            "hardware_total": ledger_data["hardware_total"],
        },
    }


@frappe.whitelist(methods=["POST"])
def create_quick_jizhong_expense(
    posting_date=None,
    item_name=None,
    amount=None,
    account_category="无票支出",
    invoice_no=None,
    remarks=None,
    specification=None,
    paid_from_account=None,
    expense_account=None,
    entry_mode="expense",
    paid_to_account=None,
    contra_account=None,
    party=None,
):
    """吉众账单录单通道：支持普通快捷支出、账户内部互转与外部收入过账。"""
    assert_page_access("jizhong-billing-workbench", "write")
    company_name = "天津吉众科技有限公司"
    assert_company_access(company_name)
    mode = str(entry_mode or "expense").strip()
    if mode == "internal_transfer":
        return create_billing_transfer_voucher(
            company=company_name,
            posting_date=posting_date,
            paid_from_account=paid_from_account,
            paid_to_account=paid_to_account,
            item_name=item_name,
            amount=amount,
            remarks=remarks,
        )
    if mode == "external_income":
        return create_billing_income_voucher(
            company=company_name,
            posting_date=posting_date,
            paid_to_account=paid_to_account,
            contra_account=contra_account,
            item_name=item_name,
            amount=amount,
            party=party,
            remarks=remarks,
        )
    assert_doctype_permission("Purchase Invoice", "write")
    if not item_name or not str(item_name).strip():
        frappe.throw(_("请填写支出项目名称！"))
    return create_quick_billing_voucher(
        company=company_name,
        posting_date=posting_date,
        item_name=str(item_name).strip(),
        amount=amount,
        paid_from_account=paid_from_account,
        expense_account=expense_account,
        account_category=account_category,
        category=None,
        invoice_no=invoice_no,
        remarks=remarks,
        specification=specification,
    )


@frappe.whitelist(methods=["POST"])
def toggle_jizhong_billing_lock(period_month=None, lock=1):
    """月度账单核定锁定与反审核解锁状态机。"""
    assert_page_access("jizhong-billing-workbench", "lock")
    assert_doctype_permission("Purchase Invoice", "write")
    if "~" in str(period_month or ""):
        frappe.throw(_("跨月区间汇总模式不支持直接封账，请切换回单月后再核定封账。"))
    company = "天津吉众科技有限公司"
    assert_company_access(company)
    period = _normalize_period(period_month)
    closing_name = f"INV-CLOSE-{company}-{period}"
    is_lock = 1 if cint(lock) else 0

    if frappe.db.exists("Monthly Invoice Closing", closing_name):
        doc = frappe.get_doc("Monthly Invoice Closing", closing_name)
    else:
        doc = frappe.new_doc("Monthly Invoice Closing")
        doc.company = company
        doc.period = period

    doc.status = "已核定" if is_lock else "已解锁"
    doc.set("is_locked", is_lock)
    doc.save()

    return {
        "status": "ok",
        "is_locked": is_lock,
        "message": f"吉众账期【{period}】已成功{'核定封账 🔒' if is_lock else '反审核解锁 🟡'}",
    }
