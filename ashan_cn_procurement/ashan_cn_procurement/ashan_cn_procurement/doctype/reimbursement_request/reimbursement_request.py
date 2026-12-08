# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from ashan_cn_procurement.reimbursement.service import (
    get_rr_expense_mode_profile,
    recompute_reimbursement_payment_status,
    release_all_reservations,
    release_removed_reservations,
    reserve_request_sources,
    validate_reimbursement_request_quotas,
)


from ashan_cn_procurement.services.authorization_service import can_manage_bill_folding
from ashan_cn_procurement.services.line_remark_guard import enforce_reimbursement_source_pi_remarks


class ReimbursementRequest(Document):
    def validate(self):
        self._sanitize_expense_mode_and_payee()
        self._update_totals()
        if self.docstatus == 1:
            if not self.get("invoice_items"):
                frappe.throw(frappe._("提交报销单时必须包含至少一条有效的报销明细！"))
            self._validate_bill_folding()
        enforce_reimbursement_source_pi_remarks(self)
        validate_reimbursement_request_quotas(self)
        if not self.is_new():
            release_removed_reservations(self)

    def on_update_after_submit(self):
        self._validate_bill_folding()

    def _validate_bill_folding(self):
        """Enforce manager permission when bill folding is enabled/changed."""
        fold_changed = self.is_new() or self.has_value_changed("custom_collapse_in_bill")
        if not fold_changed:
            return
        if not can_manage_bill_folding():
            frappe.throw(frappe._("权限不足：仅管理员或财务管理员可设置账单折叠。"), frappe.PermissionError)

    def _sanitize_expense_mode_and_payee(self):
        """Enforce boundary purity: direct Cash/Wire expenditures never carry a reimbursement payee."""
        if not hasattr(self, "reimbursement_payee") and not self.meta.has_field("reimbursement_payee"):
            return
        profile = get_rr_expense_mode_profile(
            getattr(self, "custom_biz_mode", None),
            getattr(self, "title", None),
        )
        if not profile["requires_payee"]:
            self.reimbursement_payee = ""
        else:
            self.reimbursement_payee = " ".join(str(getattr(self, "reimbursement_payee", "") or "").split()).strip()

    def on_trash(self):
        release_all_reservations(self)

    def after_insert(self):
        reserve_request_sources(self)

    def on_update(self):
        reserve_request_sources(self)

    def on_submit(self):
        for res in frappe.get_all(
            "Reimbursement Source Reservation",
            filters={"reimbursement_request": self.name, "status": "Draft"},
        ):
            frappe.db.set_value("Reimbursement Source Reservation", res.name, "status", "Submitted")
        if any(getattr(row, "source_pi", None) for row in (self.get("invoice_items") or [])):
            recompute_reimbursement_payment_status([self.name])

    def on_cancel(self):
        release_all_reservations(self)

    def _update_totals(self):
        total = sum(frappe.utils.flt(row.amount) for row in (self.get("invoice_items") or []))
        self.total_amount = total
        if not getattr(self, "paid_amount", None):
            self.paid_amount = 0
        self.outstanding_amount = max(0, total - frappe.utils.flt(self.paid_amount))
        if not self.payment_status:
            self.payment_status = "未付款"

